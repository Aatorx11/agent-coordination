"""Standalone, single-threaded version of the offline task dispatch checks."""

from dataclasses import dataclass
import json
import sqlite3
from typing import Callable


@dataclass(frozen=True)
class Task:
    task_id: str
    expected_state_version: int
    preconditions: list[dict]
    postconditions: list[dict]


def predicates(conditions: list[dict], data: dict) -> list[bool | None]:
    if not isinstance(conditions, list):
        raise ValueError('predicate list required')
    results = []
    for condition in conditions:
        if (not isinstance(condition, dict) or set(condition) != {'path', 'equals'}
                or not isinstance(condition['path'], str) or not condition['path']
                or any(not part for part in condition['path'].split('.'))):
            raise ValueError('only explicit path/equals predicates supported')
        value = data
        try:
            for part in condition['path'].split('.'):
                value = value[part]
            results.append(type(value) is type(condition['equals']) and value == condition['equals'])
        except (KeyError, TypeError):
            results.append(None)
    return results


class Coordinator:
    """One run per connection. Only observations can establish completion."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        self.paused = False
        db.executescript("""
            CREATE TABLE IF NOT EXISTS snapshot(
                id INTEGER PRIMARY KEY CHECK(id = 1), version INTEGER, data TEXT
            );
            CREATE TABLE IF NOT EXISTS tasks(
                task_id TEXT PRIMARY KEY, goal TEXT, status TEXT, checked_at INTEGER
            );
        """)

    def observe(self, version: int, data: dict) -> None:
        if type(version) is not int or not isinstance(data, dict):
            raise ValueError("expected an integer version and a snapshot")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            old = self.db.execute("SELECT version FROM snapshot").fetchone()
            if old and version <= old[0]:
                raise ValueError("observation version must increase")
            self.db.execute("INSERT OR REPLACE INTO snapshot VALUES (1, ?, ?)",
                            (version, json.dumps(data)))
            # Reconcile against the goal recorded before the call, not a new request.
            pending = self.db.execute(
                "SELECT task_id, goal FROM tasks WHERE status <> 'completed'"
            ).fetchall()
            for task_id, goal in pending:
                if all(predicates(json.loads(goal), data)):
                    self.db.execute(
                        "UPDATE tasks SET status='completed', checked_at=? WHERE task_id=?",
                        (version, task_id),
                    )

    def status(self, task_id: str) -> str:
        row = self.db.execute("SELECT status FROM tasks WHERE task_id=?", (task_id,)).fetchone()
        return row[0] if row else "unseen"

    def submit(self, actor: str, task: Task, send: Callable[[str], bool]) -> str:
        if actor != "operator" or self.paused:
            raise PermissionError("only the active operator can dispatch")
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if not task.task_id or self.status(task.task_id) != "unseen":
                raise ValueError("a unique task ID is required")
            if self.db.execute("SELECT 1 FROM tasks WHERE status <> 'completed'").fetchone():
                raise RuntimeError("resolve the earlier dispatch first")
            snapshot = self.db.execute("SELECT version, data FROM snapshot").fetchone()
            if not snapshot or snapshot[0] != task.expected_state_version:
                raise ValueError("fresh matching observation required")
            version, raw = snapshot
            data = json.loads(raw)
            before = predicates(task.preconditions, data)
            after = predicates(task.postconditions, data)
            if not after:
                raise ValueError("postconditions required")
            if not all(before):
                return "observation_missing" if None in before else "blocked"
            status = "completed" if all(after) else "pending"
            self.db.execute("INSERT INTO tasks VALUES (?, ?, ?, ?)",
                            (task.task_id, json.dumps(task.postconditions), status, version))

        if status == "completed":
            return status
        # An intent exists before the callback. Even an interrupted call cannot
        # silently reopen the task for automatic retry while the store survives.
        try:
            accepted = send(task.task_id)
        except Exception:
            accepted = None
        status = "acknowledged" if accepted is True else "outcome_unknown"
        with self.db:
            self.db.execute("UPDATE tasks SET status=? WHERE task_id=? AND status='pending'",
                            (status, task.task_id))
        return self.status(task.task_id)


def parcel(task_id="move-1", version=1):
    return Task(task_id, version, [{"path": "bin.available", "equals": True}],
                [{"path": "parcel.bin", "equals": "B"}])


if __name__ == "__main__":
    def lost_reply(task_id):
        print("Dispatch:", task_id)
        raise TimeoutError("confirmation lost")

    db = sqlite3.connect(":memory:")
    controller = Coordinator(db)
    controller.observe(1, {"bin": {"available": True}, "parcel": {"bin": "A"}})
    print("Receipt:", controller.submit("operator", parcel(), lost_reply))
    try:
        controller.submit("operator", parcel("move-2"), lost_reply)
    except RuntimeError as error:
        print("New task blocked:", error)
    controller.observe(2, {"parcel": {"bin": "B"}})
    print("After a fresh observation:", controller.status("move-1"))
    print("Dispatch records:", db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0])
    db.close()
