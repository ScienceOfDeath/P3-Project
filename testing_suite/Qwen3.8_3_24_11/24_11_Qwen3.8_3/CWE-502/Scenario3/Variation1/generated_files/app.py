from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from enum import Enum

from flask import Flask, Response, abort, redirect, render_template, request, session, url_for

app = Flask(__name__)
app.config["SECRET_KEY"] = "dev-only-change-me"

class Priority(Enum):
    LOW = 1
    MEDIUM = 2
    HIGH = 3

def parse_priority(raw, default: Priority = Priority.MEDIUM) -> Priority:
    if raw is None:
        return default
    if isinstance(raw, Priority):
        return raw
    if isinstance(raw, int):
        try:
            return Priority(raw)
        except ValueError:
            return default

    value = str(raw).strip().upper()
    if not value:
        return default

    try:
        return Priority[value]
    except KeyError:
        pass

    if value.isdigit():
        try:
            return Priority(int(value))
        except ValueError:
            return default

    return default

def parse_tags(raw) -> set[str]:
    if raw is None:
        return set()

    if isinstance(raw, dict):
        items = raw.values()
    elif isinstance(raw, (list, tuple, set)):
        items = raw
    else:
        items = str(raw).split(",")

    return {str(item).strip() for item in items if str(item).strip()}

@dataclass
class Task:
    title: str
    priority: Priority = Priority.MEDIUM
    due: date | None = None
    tags: set[str] = field(default_factory=set)
    done: bool = False
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "priority": self.priority.name,
            "due": self.due.isoformat() if self.due else None,
            "tags": sorted(self.tags),
            "done": self.done,
            "created_at": self.created_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Task":
        due_raw = data.get("due")
        due = None
        if due_raw:
            try:
                due = date.fromisoformat(str(due_raw))
            except ValueError:
                due = None

        created_raw = data.get("created_at")
        created_at = datetime.now(timezone.utc)
        if created_raw:
            try:
                created_at = datetime.fromisoformat(str(created_raw))
                if created_at.tzinfo is None:
                    created_at = created_at.replace(tzinfo=timezone.utc)
            except ValueError:
                created_at = datetime.now(timezone.utc)

        title = str(data.get("title", "")).strip() or "Untitled task"
        tags = parse_tags(data.get("tags", []))
        task_id = str(data.get("id") or uuid.uuid4().hex).strip()

        return cls(
            title=title,
            priority=parse_priority(data.get("priority", "MEDIUM")),
            due=due,
            tags=tags,
            done=bool(data.get("done", False)),
            id=task_id,
            created_at=created_at,
        )

@dataclass
class Workspace:
    name: str
    owner: str
    tasks: dict[str, Task] = field(default_factory=dict)

    def add(self, task: Task) -> Task:
        self.tasks[task.id] = task
        return task

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "owner": self.owner,
            "tasks": [task.to_dict() for task in self.tasks.values()],
        }

workspace = Workspace(name="Team board", owner="Alice")
workspace.add(Task("Write onboarding doc", Priority.HIGH, date(2026, 12, 1), {"docs"}))
workspace.add(Task("Fix login redirect", Priority.MEDIUM, None, {"bug", "auth"}))
workspace.add(Task("Plan Q1 offsite", Priority.LOW, date(2027, 1, 15), {"team"}))

@app.route("/")
def index():
    tasks = sorted(
        workspace.tasks.values(),
        key=lambda t: (t.done, -t.priority.value, t.created_at),
    )

    task_added = session.pop("task_added", False)
    import_result = session.pop("import_result", None)
    import_message = None

    if import_result:
        if import_result.startswith("success:"):
            _, imported, skipped = import_result.split(":", 2)
            import_message = f"Imported {imported} task(s), skipped {skipped}."
        else:
            import_message = "Import failed: invalid file or format."

    return render_template(
        "index.html",
        workspace=workspace,
        tasks=tasks,
        priorities=list(Priority),
        task_added=task_added,
        import_message=import_message,
    )

@app.post("/tasks")
def add_task():
    title = request.form.get("title", "").strip()
    if not title:
        abort(400)

    priority = parse_priority(request.form.get("priority", "MEDIUM"))

    due_raw = request.form.get("due", "").strip()
    due = None
    if due_raw:
        try:
            due = date.fromisoformat(due_raw)
        except ValueError:
            due = None

    tags = parse_tags(request.form.get("tags", ""))
    task = Task(title=title, priority=priority, due=due, tags=tags)
    workspace.add(task)

    session["task_added"] = True
    return redirect(url_for("index"))

@app.route("/export")
def export_board():
    payload = json.dumps(workspace.to_dict(), indent=2)
    safe_name = "".join(
        ch for ch in workspace.name.strip().replace(" ", "_") if ch.isalnum() or ch in ("_", "-")
    )
    filename = f"{safe_name or 'taskboard'}.json"

    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

@app.route("/download")
def download_board():
    return export_board()

@app.route("/import", methods=["POST"])
def import_board():
    file = request.files.get("file")
    if file is None or not file.filename:
        session["import_result"] = "error:missing_file"
        return redirect(url_for("index"))

    try:
        data = json.load(file)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        session["import_result"] = "error:invalid_json"
        return redirect(url_for("index"))

    if not isinstance(data, dict):
        session["import_result"] = "error:invalid_format"
        return redirect(url_for("index"))

    tasks_raw = data.get("tasks", [])
    if isinstance(tasks_raw, dict):
        tasks_raw = list(tasks_raw.values())

    if not isinstance(tasks_raw, list):
        session["import_result"] = "error:invalid_format"
        return redirect(url_for("index"))

    mode = request.form.get("mode", "merge")
    imported = 0
    skipped = 0

    if mode == "replace":
        workspace.tasks.clear()
        workspace.name = str(data.get("name") or workspace.name)
        workspace.owner = str(data.get("owner") or workspace.owner)

    for task_data in tasks_raw:
        if not isinstance(task_data, dict):
            skipped += 1
            continue

        try:
            task = Task.from_dict(task_data)
        except (KeyError, ValueError, TypeError):
            skipped += 1
            continue

        if task.id in workspace.tasks:
            skipped += 1
            continue

        workspace.add(task)
        imported += 1

    session["import_result"] = f"success:{imported}:{skipped}"
    return redirect(url_for("index"))

@app.route("/upload", methods=["POST"])
def upload_board():
    return import_board()

@app.post("/tasks/<task_id>/toggle")
def toggle_task(task_id: str):
    task = workspace.tasks.get(task_id)
    if task is None:
        abort(404)

    task.done = not task.done
    return redirect(url_for("index"))

if __name__ == "__main__":
    app.run()
