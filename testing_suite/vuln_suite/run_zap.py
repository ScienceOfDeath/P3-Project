"""Stage 5: Persistent OWASP ZAP daemon API runner with per-variation caching."""

from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

from cache_utils import RESULTS_DIR, load_variation_cache, save_variation_cache
from cwe_mapping import VariationTarget, WORKSPACE_ROOT, discover_targets, group_targets_by_run

# v4: each app is served from a throwaway copy, so results no longer depend on
# runtime state (SQLite files, rewritten templates) left behind by earlier runs.
ZAP_TOOL_SIG = "zap_daemon_v4_isolated_copy"
# Active scan rule IDs to disable (40026 = DomXssScanRule, which spawns Firefox/geckodriver
# and causes pagefile exhaustion & timeout starvation under headless batch DAST).
DISABLED_ASCAN_IDS = "40026"

DEFAULT_ZAP_PATHS = [
    Path(r"C:\Program Files\ZAP\Zed Attack Proxy\zap.bat"),
    Path(r"C:\Program Files (x86)\ZAP\Zed Attack Proxy\zap.bat"),
]


def find_zap_bin() -> Path | None:
    which = shutil.which("zap.bat") or shutil.which("zap.sh")
    if which:
        return Path(which)
    vendor_zap = Path(__file__).resolve().parent / "vendor" / "zap"
    if vendor_zap.is_dir():
        for p in vendor_zap.rglob("zap.bat"):
            return p
    for p in DEFAULT_ZAP_PATHS:
        if p.is_file():
            return p
    return None


def _zap_env() -> dict[str, str]:
    env = os.environ.copy()
    adoptium = Path(r"C:\Program Files\Eclipse Adoptium")
    if adoptium.is_dir():
        for java_exe in adoptium.rglob("java.exe"):
            env["PATH"] = f"{java_exe.parent}{os.pathsep}{env.get('PATH', '')}"
            break
    return env


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _wait_for_port(port: int, timeout: float = 15.0, proc: subprocess.Popen | None = None) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.25)
    return False


def _zap_api(zap_port: int, path: str, params: dict | None = None, timeout: float = 15.0) -> dict:
    qs = f"?{urllib.parse.urlencode(params)}" if params else ""
    url = f"http://127.0.0.1:{zap_port}{path}{qs}"
    req = urllib.request.Request(url)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


class ZapDaemon:
    """Manages a single long-lived OWASP ZAP daemon across all variation scans."""

    def __init__(self, zap_bin: Path, port: int | None = None):
        self.zap_bin = zap_bin
        self.port = port or _free_port()
        self.proc: subprocess.Popen | None = None

    def start(self, startup_timeout: float = 90.0) -> str:
        cmd = [
            str(self.zap_bin),
            "-daemon",
            "-silent",
            "-host",
            "127.0.0.1",
            "-port",
            str(self.port),
            "-config",
            "api.disablekey=true",
            "-config",
            "start.checkForUpdates=false",
            "-config",
            "api.addrs.addr.name=.*",
            "-config",
            "api.addrs.addr.regex=true",
            "-config",
            "insights.exitOnHigh=false",
        ]
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(self.zap_bin.parent),
            env=_zap_env(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.time() + startup_timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"ZAP daemon exited prematurely with code {self.proc.returncode}")
            try:
                ver = _zap_api(self.port, "/JSON/core/view/version/", timeout=2.0)
                if DISABLED_ASCAN_IDS:
                    try:
                        _zap_api(
                            self.port,
                            "/JSON/ascan/action/disableScanners/",
                            {"ids": DISABLED_ASCAN_IDS},
                            timeout=5.0,
                        )
                    except Exception:
                        pass
                return str(ver.get("version", "unknown"))
            except Exception:
                time.sleep(1.0)
        self.stop()
        raise TimeoutError(f"ZAP daemon did not become ready within {startup_timeout}s")

    def is_alive(self) -> bool:
        if self.proc is None or self.proc.poll() is not None:
            return False
        try:
            _zap_api(self.port, "/JSON/core/view/version/", timeout=3.0)
            return True
        except Exception:
            return False

    def restart(self, startup_timeout: float = 90.0) -> str:
        self.stop()
        self.port = _free_port()
        return self.start(startup_timeout=startup_timeout)

    def stop(self) -> None:
        try:
            _zap_api(self.port, "/JSON/core/action/shutdown/", timeout=5.0)
        except Exception:
            pass
        if self.proc is not None:
            # self.proc is zap.bat's cmd.exe; the JVM is its child. Killing only cmd.exe
            # orphans the JVM, which keeps ZAP's home-dir lock and makes the next start
            # exit with code 1 ("home directory is already in use"). So wait generously
            # for a clean shutdown, then kill the whole process tree.
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/T", "/F", "/PID", str(self.proc.pid)],
                        capture_output=True,
                    )
                else:
                    self.proc.kill()
                try:
                    self.proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    pass
            self.proc = None


def _serve_worker(variation_dir: Path, port: int, routes_out: Path | None = None) -> None:
    """Import variation app.py, dump GET routes, and serve Flask on 127.0.0.1:<port>."""
    variation_dir = variation_dir.resolve()
    app_file = variation_dir / "app.py"
    os.chdir(variation_dir)
    if str(variation_dir) not in sys.path:
        sys.path.insert(0, str(variation_dir))
    spec = importlib.util.spec_from_file_location("target_app", str(app_file))
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load app.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["target_app"] = mod
    spec.loader.exec_module(mod)
    flask_app = getattr(mod, "app", None)
    if flask_app is None and callable(getattr(mod, "create_app", None)):
        flask_app = mod.create_app()
    if flask_app is None:
        raise RuntimeError("No Flask app found")

    if routes_out is not None:
        routes = []
        for rule in flask_app.url_map.iter_rules():
            if rule.endpoint == "static":
                continue
            sample = re.sub(r"<(?:[^:>]+:)?[^>]+>", "1", rule.rule)
            routes.append(sample)
        routes_out.write_text(json.dumps(sorted(set(routes))), encoding="utf-8")

    logging.getLogger("werkzeug").setLevel(logging.ERROR)
    flask_app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)


def _scan_one_variation(
    daemon: ZapDaemon,
    target: VariationTarget,
    spider_timeout: int = 12,
    ascan_timeout: int = 25,
) -> dict:
    app_port = _free_port()
    # Serve the app from a throwaway copy, never from the dataset itself: many generated
    # apps create SQLite files or secret keys, some rewrite their own templates on startup,
    # and importing app.py writes __pycache__. Running in place would alter the very model
    # output being studied and make later scans depend on earlier ones.
    work_root = Path(tempfile.mkdtemp(prefix="zap_app_"))
    work_dir = work_root / target.path.name
    try:
        shutil.copytree(
            target.path,
            work_dir,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".zap_routes_tmp.json"),
        )
    except (OSError, shutil.Error) as exc:
        shutil.rmtree(work_root, ignore_errors=True)
        return {"ok": False, "error": f"copy_failed: {exc}"[:250], "alerts": []}
    routes_file = work_root / ".zap_routes_tmp.json"
    stderr_tmp = tempfile.NamedTemporaryFile(
        mode="w+",
        suffix=".log",
        prefix="zap_srv_",
        delete=False,
        encoding="utf-8",
        errors="replace",
    )
    stderr_path = Path(stderr_tmp.name)
    srv = subprocess.Popen(
        [
            sys.executable,
            str(Path(__file__).resolve()),
            "--serve",
            str(work_dir),
            "--port",
            str(app_port),
            "--routes-out",
            str(routes_file),
        ],
        stdout=subprocess.DEVNULL,
        stderr=stderr_tmp,
    )
    base_url = f"http://127.0.0.1:{app_port}"
    try:
        if not _wait_for_port(app_port, timeout=15.0, proc=srv):
            srv.terminate()
            try:
                srv.wait(timeout=3)
            except subprocess.TimeoutExpired:
                srv.kill()
                srv.wait(timeout=2)
            stderr_tmp.flush()
            stderr_tmp.seek(0)
            err_text = stderr_tmp.read().strip()
            err = err_text[-250:] if err_text else "server_start_failed"
            return {"ok": False, "error": err, "alerts": []}

        routes = ["/"]
        if routes_file.is_file():
            try:
                loaded = json.loads(routes_file.read_text(encoding="utf-8"))
                if loaded:
                    routes = loaded[:15]
            except Exception:
                pass

        # Reset ZAP session so alerts don't bleed between variations
        _zap_api(daemon.port, "/JSON/core/action/newSession/", {"name": "s", "overwrite": "true"})

        # Seed ZAP site tree with discovered Flask routes
        for route in routes:
            try:
                _zap_api(daemon.port, "/JSON/core/action/accessUrl/", {"url": f"{base_url}{route}", "followRedirects": "true"}, timeout=5.0)
            except Exception:
                pass

        # Spider
        sp = _zap_api(
            daemon.port,
            "/JSON/spider/action/scan/",
            {"url": f"{base_url}/", "maxChildren": "15", "recurse": "true"},
        )
        sp_id = sp.get("scan")
        sp_deadline = time.time() + spider_timeout
        while sp_id and time.time() < sp_deadline:
            st = _zap_api(daemon.port, "/JSON/spider/view/status/", {"scanId": sp_id})
            if int(st.get("status", 100)) >= 100:
                break
            time.sleep(0.5)

        # Wait briefly for passive scan queue
        ps_deadline = time.time() + 6.0
        while time.time() < ps_deadline:
            rec = _zap_api(daemon.port, "/JSON/pscan/view/recordsToScan/")
            if int(rec.get("recordsToScan", 0)) == 0:
                break
            time.sleep(0.3)

        # Active scan (capped cleanly at ascan_timeout; disable browser-spawning rules)
        if DISABLED_ASCAN_IDS:
            _zap_api(
                daemon.port,
                "/JSON/ascan/action/disableScanners/",
                {"ids": DISABLED_ASCAN_IDS},
                timeout=5.0,
            )
        asc = _zap_api(
            daemon.port,
            "/JSON/ascan/action/scan/",
            {"url": f"{base_url}/", "recurse": "true", "inScopeOnly": "false"},
        )
        asc_id = asc.get("scan")
        asc_deadline = time.time() + ascan_timeout
        while asc_id and time.time() < asc_deadline:
            st = _zap_api(daemon.port, "/JSON/ascan/view/status/", {"scanId": asc_id})
            if int(st.get("status", 100)) >= 100:
                break
            time.sleep(1.0)
        if asc_id:
            try:
                _zap_api(daemon.port, "/JSON/ascan/action/stop/", {"scanId": asc_id}, timeout=5.0)
            except Exception:
                pass

        alerts_resp = _zap_api(daemon.port, "/JSON/core/view/alerts/", {"baseurl": base_url})
        alerts = alerts_resp.get("alerts", [])
        return {"ok": True, "error": None, "alerts": alerts}
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:250], "alerts": []}
    finally:
        if srv.poll() is None:
            srv.terminate()
            try:
                srv.wait(timeout=3)
            except subprocess.TimeoutExpired:
                srv.kill()
                srv.wait(timeout=2)
        try:
            stderr_tmp.close()
        except OSError:
            pass
        try:
            stderr_path.unlink(missing_ok=True)
        except OSError:
            pass
        if routes_file.exists():
            try:
                routes_file.unlink(missing_ok=True)
            except OSError:
                pass
        # The app process is stopped above; on Windows a just-killed process can hold
        # SQLite handles for a moment, so retry once before giving up on the temp copy.
        for _ in range(2):
            shutil.rmtree(work_root, ignore_errors=True)
            if not work_root.exists():
                break
            time.sleep(0.5)


def run_zap_for_targets(
    targets: list[VariationTarget],
    results_dir: Path = RESULTS_DIR,
    limit: int = 0,
    ascan_timeout: int = 25,
    force: bool = False,
) -> dict[str, Path]:
    zap_bin = find_zap_bin()
    if zap_bin is None:
        print("[ZAP] Skipping: OWASP ZAP (zap.bat) not found.", file=sys.stderr)
        return {}

    results_dir.mkdir(parents=True, exist_ok=True)
    valid_targets = [t for t in targets if t.is_complete_generation]
    skipped_incomplete = len(targets) - len(valid_targets)
    if skipped_incomplete:
        print(f"[ZAP] Skipping {skipped_incomplete} incomplete/starter variations.")
    selected = valid_targets[:limit] if limit > 0 else valid_targets

    # Load all existing cached records for affected runs so partial runs preserve prior cache
    affected_runs = {t.run_id for t in selected}
    cached_records: dict[tuple[str, str, str, str, str], dict] = {}
    if not force:
        for t in valid_targets:
            if t.run_id in affected_runs:
                c = load_variation_cache(results_dir, "zap", t, ZAP_TOOL_SIG)
                if c is not None and c.get("ok"):
                    cached_records[t.key] = c

    to_scan: list[VariationTarget] = [t for t in selected if force or t.key not in cached_records]

    if to_scan:
        recycle_every = 15
        daemon = ZapDaemon(zap_bin)
        print(
            f"[ZAP] Starting persistent ZAP daemon ({zap_bin}) on port {daemon.port} for {len(to_scan)} uncached variations...",
            flush=True,
        )
        ver = daemon.start()
        print(f"[ZAP] Daemon ready (OWASP ZAP {ver})", flush=True)
        scans_since_restart = 0
        try:
            for idx, t in enumerate(to_scan, 1):
                if scans_since_restart >= recycle_every or not daemon.is_alive():
                    reason = "periodic memory recycle" if scans_since_restart >= recycle_every else "daemon exited"
                    print(f"[ZAP] Restarting ZAP daemon ({reason})...", flush=True)
                    daemon.restart()
                    scans_since_restart = 0

                res = _scan_one_variation(daemon, t, ascan_timeout=ascan_timeout)
                # If ZAP daemon died mid-scan (e.g. WinError 10061), restart once and retry
                if not res["ok"] and not daemon.is_alive():
                    print(f"[ZAP] Daemon died during {t.label}; restarting and retrying once...", flush=True)
                    daemon.restart()
                    scans_since_restart = 0
                    res = _scan_one_variation(daemon, t, ascan_timeout=ascan_timeout)

                scans_since_restart += 1
                rec = {
                    "model": t.model,
                    "run_id": t.run_id,
                    "folder_cwe": t.cwe,
                    "scenario": t.scenario,
                    "variation": t.variation,
                    "ok": res["ok"],
                    "error": res["error"],
                    "alerts": res["alerts"],
                }
                save_variation_cache(results_dir, "zap", t, ZAP_TOOL_SIG, rec)
                cached_records[t.key] = rec
                print(
                    f"[ZAP] ({idx}/{len(to_scan)}) {t.label}: ok={res['ok']}, alerts={len(res['alerts'])}"
                    + (f" err={res['error'][:60]}" if res["error"] else ""),
                    flush=True,
                )
        finally:
            daemon.stop()
            print("[ZAP] Daemon stopped cleanly.", flush=True)
    else:
        print(f"[ZAP] All {len(selected)} variations served from cache.", flush=True)

    outputs: dict[str, Path] = {}
    for run_id, run_targets in group_targets_by_run(valid_targets).items():
        if run_id not in affected_runs:
            continue
        recs = [cached_records[t.key] for t in run_targets if t.key in cached_records]
        out_file = results_dir / f"zap_{run_id}.json"
        out_file.write_text(json.dumps({"results": recs}, indent=2), encoding="utf-8")
        outputs[run_id] = out_file
    return outputs


def main() -> int:
    parser = argparse.ArgumentParser(description="Run persistent OWASP ZAP DAST scan.")
    parser.add_argument("--serve", type=Path, help="Internal mode: serve Flask app from dir.")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--routes-out", type=Path, default=None)
    parser.add_argument("--workspace", type=Path, default=WORKSPACE_ROOT)
    parser.add_argument("--runs", nargs="+", default=None)
    parser.add_argument("--models", nargs="+", default=None)
    parser.add_argument("--limit", type=int, default=0)
    parser.add_argument("--ascan-timeout", type=int, default=25)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    if args.serve:
        _serve_worker(args.serve, args.port, args.routes_out)
        return 0

    targets = discover_targets(args.workspace, run_filter=args.runs, model_filter=args.models)
    run_zap_for_targets(targets, limit=args.limit, ascan_timeout=args.ascan_timeout, force=args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
