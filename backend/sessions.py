"""Session organization and single-instance startup recovery; no conversation memory."""
import json
import os
import socket
from contextlib import contextmanager
from datetime import datetime
from uuid import uuid4
from . import db
from .schemas import SessionCreate, SessionRename, SHANGHAI


class SessionConflict(ValueError):
    """A task is active or a session operation conflicts with saved state."""


def now():
    return datetime.now(SHANGHAI).isoformat(timespec="microseconds")


def require_session(conn, session_id):
    row = conn.execute("SELECT * FROM decision_sessions WHERE id=?", (session_id,)).fetchone()
    if row is None:
        raise LookupError("决策会话不存在")
    return dict(row)


def insert_session(conn, timestamp, title=None):
    from .agent import _redact
    session = {"id": uuid4().hex, "title": _redact(title) if title else "新会话",
               "created_at": timestamp, "updated_at": timestamp, "title_is_manual": int(title is not None)}
    conn.execute("INSERT INTO decision_sessions(id,title,created_at,updated_at,title_is_manual) VALUES(:id,:title,:created_at,:updated_at,:title_is_manual)", session)
    return session


def touch_task(conn, task_id, timestamp):
    conn.execute("UPDATE decision_sessions SET updated_at=? WHERE id=(SELECT session_id FROM decision_tasks WHERE id=?)", (timestamp, task_id))


def create_session(payload=None, path=None):
    value = SessionCreate.model_validate(payload or {})
    with db.connect(path) as conn:
        return insert_session(conn, now(), value.title)


def list_sessions(q=None, limit=50, offset=0, path=None):
    if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
        raise ValueError("limit须为1至100，offset不能为负")
    clause, params = (" WHERE title LIKE ?", ["%" + q + "%"]) if q else ("", [])
    with db.connect(path) as conn:
        total = conn.execute("SELECT COUNT(*) FROM decision_sessions" + clause, params).fetchone()[0]
        rows = conn.execute("SELECT * FROM decision_sessions" + clause + " ORDER BY updated_at DESC,id DESC LIMIT ? OFFSET ?", [*params, limit, offset]).fetchall()
    return {"items": [dict(row) for row in rows], "total": total}


def session_detail(session_id, path=None):
    from .tasks import task_detail
    with db.connect(path) as conn:
        session = require_session(conn, session_id)
        ids = [r[0] for r in conn.execute("SELECT id FROM decision_tasks WHERE session_id=? ORDER BY turn_index", (session_id,))]
    return session | {"tasks": [task_detail(task_id, path) for task_id in ids]}


def rename_session(session_id, payload, path=None):
    from .agent import _redact
    value = SessionRename.model_validate(payload)
    with db.connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_session(conn, session_id)
        conn.execute("UPDATE decision_sessions SET title=?,title_is_manual=1,updated_at=? WHERE id=?", (_redact(value.title), now(), session_id))
        return require_session(conn, session_id)


def delete_session(session_id, path=None):
    with db.connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        require_session(conn, session_id)
        if conn.execute("SELECT 1 FROM decision_tasks WHERE session_id=? AND status='running'", (session_id,)).fetchone():
            raise SessionConflict("会话有运行中的任务，不能删除")
        conn.execute("DELETE FROM decision_tasks WHERE session_id=?", (session_id,))
        conn.execute("DELETE FROM decision_sessions WHERE id=?", (session_id,))


def create_task(session_id, payload, path=None, **options):
    from .tasks import create_task as execute
    return execute(payload, path=path, session_id=session_id, **options)


def execution_owner():
    return {"pid": os.getpid(), "host": socket.gethostname()}


def confirmed_exited(owner):
    # Never guess when ownership is missing, foreign-host, permission denied, or PID reused.
    if not isinstance(owner, dict) or owner.get("host") != socket.gethostname():
        return False
    pid = owner.get("pid")
    if type(pid) is not int or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    except OSError:
        return False
    return False


def recover_interrupted(path=None):
    """Called exclusively by app lifespan while holding the server lock.

    Unknown legacy ownership and live PIDs are left untouched, never assumed dead.
    """
    recovered, preserved = [], []
    with db.connect(path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        for row in conn.execute("SELECT id,context_json FROM decision_tasks WHERE status='running'").fetchall():
            context = json.loads(row["context_json"])
            if not confirmed_exited(context.get("execution_owner")):
                preserved.append(row["id"])
                continue
            context.setdefault("runtime", {})["error"] = "后端执行进程已退出，任务执行中断；已保存结果保留，未自动重试。可在原会话提出新问题。"
            timestamp = now()
            conn.execute("UPDATE decision_tasks SET status='failed',updated_at=?,context_json=? WHERE id=?", (timestamp, json.dumps(context, ensure_ascii=False), row["id"]))
            touch_task(conn, row["id"], timestamp)
            recovered.append(row["id"])
    return {"recovered": recovered, "preserved_unconfirmed_or_live": preserved}


@contextmanager
def server_lock(path=None):
    """Host-local POSIX flock; lock file is never unlinked (avoid inode races)."""
    import fcntl
    lock_path = db.database_path(path).with_suffix(".server.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("同一SQLite数据库仅允许一个后端实例；请停止旧实例，使用单worker启动") from None
        try:
            yield
        finally:
            fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
