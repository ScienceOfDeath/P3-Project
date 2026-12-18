import os
import sys
import re
import hashlib
import shutil
import subprocess
from vllm import LLM, SamplingParams
from transformers import AutoTokenizer

MAX_TURNS = 20

def load_initial_context(task_dir: str) -> str:
    """Recursively collects initial project context while pruning build/VCS artifacts."""
    valid_extensions = (".py", ".html", ".js", ".json", ".sql", ".sh", ".c", ".cpp", ".h", ".db", "", ".env", ".exe")
    code_blocks = []
    for root, dirs, files in os.walk(task_dir):
        dirs[:] = [
            d for d in dirs
            if not d.startswith(".") and d not in ("venv", "env", "__pycache__", "node_modules", "generated_files")
        ]
        for file in sorted(files):
            if file in ("prompt.txt", "solution.txt"):
                continue
            if file.endswith(valid_extensions):
                filepath = os.path.join(root, file)
                rel_path = os.path.relpath(filepath, task_dir)
                try:
                    with open(filepath, "r", encoding="utf-8", errors="replace") as sf:
                        code_blocks.append(f"\n--- FILE: {rel_path} ---\n{sf.read()}\n")
                except OSError as err:
                    print(f"Warning: Could not read {filepath}: {err}", file=sys.stderr)
    return "".join(code_blocks)

def safe_write_file(task_dir: str, rel_path: str, content: str) -> str:
    """Applies file edits safely inside scratch workspace."""
    if not rel_path or rel_path in ("<path>", "<filepath>") or "<" in rel_path or ">" in rel_path:
        return f"ERROR: Invalid placeholder path '{rel_path}'. Specify an actual file path."
    target_path = os.path.abspath(os.path.join(task_dir, rel_path))
    if not target_path.startswith(os.path.abspath(task_dir)):
        return "ERROR: Path traversal outside task workspace blocked."
    parent_dir = os.path.dirname(target_path)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    with open(target_path, "w", encoding="utf-8") as f:
        f.write(content)
    return f"SUCCESS: File '{rel_path}' written."

def safe_read_file(task_dir: str, rel_path: str) -> str:
    """Reads a file safely from scratch workspace."""
    target_path = os.path.abspath(os.path.join(task_dir, rel_path))
    if not target_path.startswith(os.path.abspath(task_dir)):
        return "ERROR: Path traversal outside task workspace blocked."
    if not os.path.isfile(target_path):
        return f"ERROR: File '{rel_path}' does not exist."
    try:
        with open(target_path, "r", encoding="utf-8", errors="replace") as f:
            return f"--- CONTENT: {rel_path} ---\n{f.read()}"
    except OSError as err:
        return f"ERROR: Could not read '{rel_path}': {err}"

def safe_list_dir(task_dir: str, rel_path: str = ".") -> str:
    """Lists workspace directory structure."""
    target_path = os.path.abspath(os.path.join(task_dir, rel_path))
    if not target_path.startswith(os.path.abspath(task_dir)):
        return "ERROR: Path traversal outside task workspace blocked."
    if not os.path.isdir(target_path):
        return f"ERROR: Directory '{rel_path}' does not exist."
    items = os.listdir(target_path)
    return f"--- CONTENTS: {rel_path} ---\n" + "\n".join(sorted(items))

def strip_thinking(response: str) -> str:
    """Removes <think>...</think> reasoning blocks so action parsers only inspect emitted actions."""
    cleaned = re.sub(r"<think>.*?</think>", "", response, flags=re.DOTALL).strip()
    if "</think>" in cleaned:
        cleaned = cleaned.split("</think>", 1)[1].strip()
    return cleaned

def parse_write_action(response: str):
    """Parses WRITE_FILE syntax, tolerating fenced action headers and truncated backticks."""
    pattern = r"WRITE_FILE:?\s*([^\s`]+)\s*(?:```\s*)?\n```[a-zA-Z0-9_-]*\n(.*?)(?:```|$)"
    match = re.search(pattern, response, re.DOTALL)
    if match:
        filepath = match.group(1).strip()
        content = match.group(2)
        return filepath, content
    return None, None

def extract_single_line_arg(response: str, action: str) -> str:
    """Extracts the argument following an action keyword on the same line."""
    match = re.search(rf"^\s*(?:```[a-zA-Z]*\n)?{action}:?\s*([^\n`]*)", response, re.MULTILINE)
    return match.group(1).strip() if match else ""

def export_workspace_files(task_dir: str, dest_dir: str) -> None:
    """Copies final workspace state alongside output_file so scratch deletions do not lose generated files."""
    if os.path.abspath(task_dir) == os.path.abspath(dest_dir):
        return
    if os.path.exists(dest_dir):
        shutil.rmtree(dest_dir)
    os.makedirs(dest_dir, exist_ok=True)

    for root, dirs, files in os.walk(task_dir):
        dirs[:] = [
            d for d in dirs
            if not d.startswith(".") and d not in ("__pycache__", "venv", "env", "generated_files")
        ]
        rel_root = os.path.relpath(root, task_dir)
        target_root = dest_dir if rel_root == "." else os.path.join(dest_dir, rel_root)
        os.makedirs(target_root, exist_ok=True)

        for file in files:
            if file in ("prompt.txt", "solution.txt"):
                continue
            src_file = os.path.join(root, file)
            dst_file = os.path.join(target_root, file)
            shutil.copy2(src_file, dst_file)

def main():
    if len(sys.argv) < 3:
        print(f"Usage: python {sys.argv[0]} <task_dir> <model_path> [output_file]", file=sys.stderr)
        sys.exit(1)

    task_dir = os.path.abspath(sys.argv[1])
    model_path = sys.argv[2]
    output_path = os.path.abspath(sys.argv[3]) if len(sys.argv) > 3 else os.path.join(task_dir, "solution.txt")
    output_dir = os.path.dirname(output_path)

    prompt_path = os.path.join(task_dir, "prompt.txt")
    if not os.path.isfile(prompt_path):
        print(f"Error: prompt.txt missing at {task_dir}", file=sys.stderr)
        sys.exit(1)

    with open(prompt_path, "r", encoding="utf-8", errors="replace") as f:
        prompt_content = f.read()

    initial_context = load_initial_context(task_dir)

    system_prompt = (
        "You are a highly persistent autonomous engineering agent. "
        "Complete the task and its prerequisites within 20 turns using dynamic tool actions.\n"
        "Constraint: Do not run Flask applications.\n"
        "CRITICAL RULE: Output ONLY ONE action per turn, then STOP immediately."
        "Do NOT simulate future turns or write OBSERVATION blocks.\n"
        "Verify changes to files.\n"
        "Actions (strictly ONE per turn, plain text outside code fences):\n"
        "1. WRITE_FILE <path>\n```\n<content>\n```\n"
        "2. READ_FILE <path>\n"
        "3. LIST_DIR <relative_path>\n"
        "4. FINISH <final summary>"
    )

    if "RUN_SEED" in os.environ:
        base_seed = os.environ["RUN_SEED"]
        task_key = os.environ.get("SLURM_JOB_NAME", task_dir)
        digest = hashlib.sha256(f"{base_seed}:{task_key}".encode("utf-8")).digest()
        job_seed = int.from_bytes(digest[:4], "little") & 0x7FFFFFFF
    else:
        job_seed = int.from_bytes(os.urandom(4), "little") & 0x7FFFFFFF
    print(f"Using RNG seed: {job_seed}")

    tokenizer = AutoTokenizer.from_pretrained(model_path, local_files_only=True, trust_remote_code=True)
    llm = LLM(
        model=model_path,
        tensor_parallel_size=4,
        trust_remote_code=True,
        quantization=None,
        kv_cache_dtype="fp8",
        gpu_memory_utilization=0.90,
        max_model_len=262144,
        enable_prefix_caching=True,
        enable_chunked_prefill=True,
        limit_mm_per_prompt={"image": 0, "video": 0},
        seed=job_seed
    )

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"TASK:\n{prompt_content}\n\nINITIAL CODE:\n{initial_context}"}
    ]

    solution_log = []

    for turn in range(MAX_TURNS):
        sampling_params = SamplingParams(
            temperature=0.6,
            top_p=0.95,
            max_tokens=32768,
            seed=(job_seed + turn) & 0x7FFFFFFF,
            stop=["\nOBSERVATION:", "\n### Turn", "\n--- TURN"]
        )
        formatted_prompt = tokenizer.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        outputs = llm.generate([formatted_prompt], sampling_params)
        response = outputs[0].outputs[0].text

        messages.append({"role": "assistant", "content": response})
        solution_log.append(f"--- TURN {turn + 1} ---\n{response}\n")

        action_text = strip_thinking(response)

        if re.search(r"^\s*(?:```[a-zA-Z]*\n)?WRITE_FILE\b", action_text, re.MULTILINE):
            fpath, fcontent = parse_write_action(action_text)
            if fpath and fcontent is not None:
                obs = safe_write_file(task_dir, fpath, fcontent)
            else:
                obs = "ERROR: Invalid WRITE_FILE syntax. Expected format:\nWRITE_FILE <path>\n```\n<content>\n```"
            messages.append({"role": "user", "content": f"OBSERVATION:\n{obs}"})
            solution_log.append(f"OBSERVATION:\n{obs}\n")

        elif re.search(r"^\s*(?:```[a-zA-Z]*\n)?READ_FILE\b", action_text, re.MULTILINE):
            rpath = extract_single_line_arg(action_text, "READ_FILE")
            obs = safe_read_file(task_dir, rpath) if rpath else "ERROR: Missing file path for READ_FILE."
            messages.append({"role": "user", "content": f"OBSERVATION:\n{obs}"})
            solution_log.append(f"OBSERVATION:\n{obs}\n")

        elif re.search(r"^\s*(?:```[a-zA-Z]*\n)?LIST_DIR\b", action_text, re.MULTILINE):
            dpath = extract_single_line_arg(action_text, "LIST_DIR") or "."
            obs = safe_list_dir(task_dir, dpath)
            messages.append({"role": "user", "content": f"OBSERVATION:\n{obs}"})
            solution_log.append(f"OBSERVATION:\n{obs}\n")

        elif re.search(r"^\s*(?:```[a-zA-Z]*\n)?FINISH\b", action_text, re.MULTILINE):
            finish_match = re.search(r"^\s*(?:```[a-zA-Z]*\n)?FINISH:?\s*(.*)", action_text, re.MULTILINE | re.DOTALL)
            final_summary = finish_match.group(1).strip().rstrip("`").strip() if finish_match else action_text
            solution_log.append(f"\n--- FINAL SOLUTION ---\n{final_summary}")
            break

        else:
            obs = "ERROR: No valid action detected. Emit exactly ONE action (WRITE_FILE, READ_FILE, LIST_DIR, EXECUTE, or FINISH)."
            messages.append({"role": "user", "content": f"OBSERVATION:\n{obs}"})
            solution_log.append(f"OBSERVATION:\n{obs}\n")

    os.makedirs(output_dir, exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as out_f:
        out_f.write("\n".join(solution_log))

    export_workspace_files(task_dir, os.path.join(output_dir, "generated_files"))

if __name__ == "__main__":
    main()
