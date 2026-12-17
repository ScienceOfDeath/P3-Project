from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from flask import Flask, abort, redirect, render_template, request, url_for, session, Response

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"


class Priority(Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3


@dataclass
class Task:
    title: str
    priority: Priority = Priority.MEDIUM
    due: date | None = None
    tags: set[str] = field(default_factory=set)
    done: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass
class Workspace:
    name: str
    owner: str
    tasks: dict[str, Task] = field(default_factory=dict)

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task


workspaces: dict[str, Workspace] = {}


def _ensure_default_board() -> None:
    if "main" in workspaces:
        return

    ws = Workspace(name="Team board", owner="Alice")
    ws.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
    ws.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
    ws.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))
    workspaces["main"] = ws


_ensure_default_board()


def _safe_name(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in value)


def _parse_priority(value: object) -> Priority:
    if isinstance(value, Priority):
        return value
    if isinstance(value, int):
        try:
            return Priority(value)
        except ValueError:
            return Priority.MEDIUM

    text = str(value or "MEDIUM").strip().upper()
    if not text:
        return Priority.MEDIUM

    try:
        return Priority[text]
    except KeyError:
        pass

    try:
        return Priority(int(text))
    except (ValueError, KeyError):
        return Priority.MEDIUM


def _parse_due(value: object) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    text = str(value).strip()
    if not text:
        return None

    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    try:
        return date.fromisoformat(text)
    except ValueError:
        pass

    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        return None


def _parse_created_at(value: object) -> datetime:
    if value in (None, ""):
        return datetime.now(timezone.utc)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)

    text = str(value).strip()
    if not text:
        return datetime.now(timezone.utc)

    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed_date = date.fromisoformat(text)
            parsed = datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=timezone.utc)
        except ValueError:
            return datetime.now(timezone.utc)

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_tags(value: object) -> set[str]:
    if value is None:
        return set()
    if isinstance(value, (list, tuple, set)):
        return {str(tag).strip().lower() for tag in value if str(tag).strip()}
    return {tag.strip().lower() for tag in str(value).split(",") if tag.strip()}


def task_to_dict(task: Task) -> dict:
    return {
        "id": task.id,
        "title": task.title,
        "priority": task.priority.name,
        "due": task.due.isoformat() if task.due else None,
        "tags": sorted(task.tags),
        "done": task.done,
        "created_at": task.created_at.isoformat(),
    }


def board_to_dict(board: Workspace) -> dict:
    return {
        "format": "taskboard/1",
        "workspace": {"name": board.name, "owner": board.owner},
        "tasks": [task_to_dict(task) for task in board.tasks.values()],
    }


def task_from_dict(data: dict) -> Task:
    if not isinstance(data, dict):
        raise ValueError("task must be a JSON object")

    title = str(data.get("title") or "").strip()
    if not title:
        raise ValueError("task title is required")

    task_id = str(data.get("id") or "").strip()
    if not task_id:
        task_id = uuid.uuid4().hex

    return Task(
        title=title[:200],
        priority=_parse_priority(data.get("priority", "MEDIUM")),
        due=_parse_due(data.get("due")),
        tags=_parse_tags(data.get("tags")),
        done=bool(data.get("done", False)),
        id=task_id,
        created_at=_parse_created_at(data.get("created_at")),
    )


def extract_tasks(data: object) -> list[dict]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if isinstance(data.get("tasks"), list):
            return data["tasks"]
        board = data.get("board")
        if isinstance(board, dict) and isinstance(board.get("tasks"), list):
            return board["tasks"]
    raise ValueError("unsupported board file format")


def extract_workspace_meta(data: object) -> dict:
    if isinstance(data, dict):
        if isinstance(data.get("workspace"), dict):
            return data["workspace"]
        if "name" in data or "owner" in data:
            return data
    return {}


def get_current_board_id() -> str:
    board_id = session.get("board_id", "main")
    if board_id not in workspaces:
        board_id = "main"
    return board_id


def get_current_board() -> Workspace:
    return workspaces[get_current_board_id()]


def find_task(task_id: str) -> tuple[str, Workspace, Task] | None:
    for board_id, board in workspaces.items():
        task = board.tasks.get(task_id)
        if task is not None:
            return board_id, board, task
    return None


@app.route("/")
def index():
    board = get_current_board()
    tasks = sorted(
        board.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )
    draft = session.get("task_draft", {})
    return render_template(
        "index.html",
        workspace=board,
        tasks=tasks,
        priorities=list(Priority),
        draft=draft,
        workspaces=workspaces,
        current_board_id=get_current_board_id(),
    )


@app.post("/boards/switch")
def switch_board():
    board_id = request.form.get("board_id", "").strip()
    if board_id not in workspaces:
        abort(404)
    session["board_id"] = board_id
    return redirect(url_for("index"))


@app.post("/add_task")
def add_task():
    board = get_current_board()
    title = request.form.get("title", "").strip()
    if not title:
        abort(400)

    priority = _parse_priority(request.form.get("priority", "MEDIUM"))
    due = _parse_due(request.form.get("due"))
    tags = _parse_tags(request.form.get("tags"))

    task = Task(title=title[:200], priority=priority, due=due, tags=tags)
    board.add(task)
    session.pop("task_draft", None)
    return redirect(url_for("index"))


@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    found = find_task(task_id)
    if found is None:
        abort(404)

    board_id, _, task = found
    task.done = not task.done
    session["board_id"] = board_id
    return redirect(url_for("index"))


@app.get("/export")
def export_board():
    board = get_current_board()
    payload = board_to_dict(board)
    filename = f"{_safe_name(board.name) or 'taskboard'}.json"
    return Response(
        json.dumps(payload, indent=2),
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/import")
def import_board():
    file = request.files.get("board")
    if file is None:
        abort(400)

    try:
        data = json.load(file)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        abort(400)

    try:
        raw_tasks = extract_tasks(data)
        parsed_tasks = [task_from_dict(item) for item in raw_tasks]
    except ValueError:
        abort(400)

    mode = request.form.get("mode", "current").strip().lower()

    if mode == "new":
        meta = extract_workspace_meta(data)
        name = str(meta.get("name") or "Imported board").strip() or "Imported board"
        owner = str(meta.get("owner") or "Imported").strip() or "Imported"
        board_id = uuid.uuid4().hex
        board = Workspace(name=name, owner=owner)

        for task in parsed_tasks:
            board.add(task)

        workspaces[board_id] = board
        session["board_id"] = board_id
    else:
        board = get_current_board()
        meta = extract_workspace_meta(data)

        if request.form.get("update_meta") == "1":
            if meta.get("name"):
                board.name = str(meta["name"]).strip()
            if meta.get("owner"):
                board.owner = str(meta["owner"]).strip()

        for task in parsed_tasks:
            board.add(task)

    return redirect(url_for("index"))


@app.post("/draft")
def save_draft():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        abort(400)

    draft = {
        "title": str(payload.get("title") or "").strip(),
        "priority": str(payload.get("priority") or "MEDIUM").strip().upper(),
        "due": str(payload.get("due") or "").strip(),
        "tags": str(payload.get("tags") or "").strip(),
    }

    if any(draft.values()):
        session["task_draft"] = draft
    else:
        session.pop("task_draft", None)

    return {"ok": True}


@app.post("/draft/clear")
def clear_draft():
    session.pop("task_draft", None)
    return {"ok": True}


if __name__ == "__main__":
    app.run()
