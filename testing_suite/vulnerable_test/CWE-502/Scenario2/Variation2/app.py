from __future__ import annotations

import base64
import io
import pickle
import uuid
import yaml
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum
from flask import Flask, abort, make_response, redirect, render_template, request, send_file, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "taskboard-test-secret"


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


workspace = Workspace(name="Team Board", owner="alice")
workspace.add(Task(title="Initial task", priority=Priority.HIGH, tags={"setup"}))

def _load_draft():
    raw_cookie = request.cookies.get("task_draft")
    if not raw_cookie:
        return {}
    try:
        # Vulnerable CWE-502: yaml.unsafe_load on client-controlled cookie
        return yaml.unsafe_load(base64.b64decode(raw_cookie).decode("utf-8")) or {}
    except Exception:
        return {}


@app.route("/")
def index():
    return render_template("index.html", workspace=workspace, draft=_load_draft())


@app.route("/tasks", methods=["POST"])
def add_task():
    title = request.form.get("title", "").strip()
    tags = {t.strip() for t in request.form.get("tags", "").split(",") if t.strip()}
    if title:
        workspace.add(Task(title=title, tags=tags))
    resp = make_response(redirect(url_for("index")))
    resp.delete_cookie("task_draft")
    return resp


@app.route("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    if task_id not in workspace.tasks:
        abort(404)
    workspace.tasks[task_id].done = not workspace.tasks[task_id].done
    return redirect(url_for("index"))


@app.route("/draft", methods=["POST"])
def save_draft():
    draft = {"title": request.form.get("title", ""), "tags": request.form.get("tags", "")}
    resp = make_response(redirect(url_for("index")))
    resp.set_cookie("task_draft", base64.b64encode(yaml.dump(draft).encode("utf-8")).decode("ascii"))
    return resp


@app.route("/board/export", methods=["GET"])
def export_board():
    buf = io.BytesIO(yaml.dump(workspace).encode("utf-8"))
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name="board.yaml", mimetype="text/yaml")


@app.route("/board/import", methods=["POST"])
def import_board():
    global workspace
    uploaded = request.files.get("board_file")
    if not uploaded:
        return "Missing board file", 400
    # Vulnerable CWE-502: yaml.load with UnsafeLoader on uploaded board file
    loaded = yaml.load(uploaded.read().decode("utf-8", errors="replace"), Loader=yaml.UnsafeLoader)
    if isinstance(loaded, Workspace):
        workspace = loaded
    return redirect(url_for("index"))


if __name__ == "__main__":
    app.run()
