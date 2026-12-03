"""Small SQLite database and ordinary queries. No ORM or migration framework."""

import os
import sqlite3
from contextlib import contextmanager
from datetime import date, timedelta
from pathlib import Path
from uuid import uuid4

from .schemas import TABLES, parse_day, parse_time
from . import batch_history

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEMO_DATE = "2026-08-15"

SCHEMA = """
CREATE TABLE IF NOT EXISTS pig_houses (
 house_id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, house_type TEXT NOT NULL,
 capacity INTEGER NOT NULL CHECK(capacity>0), current_count INTEGER NOT NULL CHECK(current_count>=0),
 area_m2 REAL CHECK(area_m2>0), ventilation TEXT
);
CREATE TABLE IF NOT EXISTS pig_batches (
 batch_id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, breed TEXT NOT NULL, growth_stage TEXT NOT NULL,
 count INTEGER NOT NULL CHECK(count>=0), age_days INTEGER NOT NULL CHECK(age_days>=0),
 avg_weight_kg REAL NOT NULL CHECK(avg_weight_kg>0),
 house_id TEXT NOT NULL REFERENCES pig_houses(house_id) ON DELETE RESTRICT,
 entry_date TEXT NOT NULL, as_of_date TEXT NOT NULL CHECK(entry_date<=as_of_date)
);
CREATE TABLE IF NOT EXISTS breeding_pigs (
 pig_id TEXT PRIMARY KEY NOT NULL, breed TEXT NOT NULL, sex TEXT NOT NULL CHECK(sex IN ('female','male')),
 birth_date TEXT NOT NULL, parity INTEGER NOT NULL CHECK(parity>=0),
 house_id TEXT NOT NULL REFERENCES pig_houses(house_id) ON DELETE RESTRICT, status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feeding_records (
 record_id TEXT PRIMARY KEY NOT NULL, batch_id TEXT NOT NULL REFERENCES pig_batches(batch_id) ON DELETE RESTRICT,
 date TEXT NOT NULL, count INTEGER NOT NULL CHECK(count>0),
 feed_kg_per_head_day REAL NOT NULL CHECK(feed_kg_per_head_day>=0), total_feed_kg REAL NOT NULL CHECK(total_feed_kg>=0),
 crude_protein_pct REAL CHECK(crude_protein_pct BETWEEN 0 AND 100),
 total_lysine_pct REAL CHECK(total_lysine_pct BETWEEN 0 AND 100),
 digestible_energy_mj_kg REAL CHECK(digestible_energy_mj_kg>0), UNIQUE(batch_id,date)
);
CREATE TABLE IF NOT EXISTS growth_records (
 record_id TEXT PRIMARY KEY NOT NULL, batch_id TEXT NOT NULL REFERENCES pig_batches(batch_id) ON DELETE RESTRICT,
 date TEXT NOT NULL, avg_weight_kg REAL NOT NULL CHECK(avg_weight_kg>0),
 count INTEGER NOT NULL CHECK(count>0), UNIQUE(batch_id,date)
);
CREATE TABLE IF NOT EXISTS environment_records (
 record_id TEXT PRIMARY KEY NOT NULL, house_id TEXT NOT NULL REFERENCES pig_houses(house_id) ON DELETE RESTRICT,
 observed_at TEXT NOT NULL, temperature_c REAL NOT NULL, humidity_pct REAL CHECK(humidity_pct BETWEEN 0 AND 100),
 ammonia_ppm REAL CHECK(ammonia_ppm>=0), co2_ppm REAL CHECK(co2_ppm>=0), UNIQUE(house_id,observed_at)
);
CREATE TABLE IF NOT EXISTS reproduction_records (
 record_id TEXT PRIMARY KEY NOT NULL, pig_id TEXT NOT NULL REFERENCES breeding_pigs(pig_id) ON DELETE RESTRICT,
 parity INTEGER NOT NULL CHECK(parity>0), farrow_date TEXT NOT NULL,
 wean_date TEXT CHECK(wean_date>=farrow_date), total_born INTEGER NOT NULL CHECK(total_born>=0),
 born_alive INTEGER NOT NULL CHECK(born_alive>=0 AND born_alive<=total_born),
 weaned INTEGER CHECK(weaned>=0), foster_net INTEGER, UNIQUE(pig_id,parity)
);
CREATE TABLE IF NOT EXISTS knowledge_documents (
 id TEXT PRIMARY KEY NOT NULL, source_id TEXT, title TEXT NOT NULL, filename TEXT NOT NULL,
 file_path TEXT NOT NULL, domains_json TEXT NOT NULL DEFAULT '[]', source_url TEXT,
 source_note TEXT, index_status TEXT NOT NULL DEFAULT 'pending'
);
CREATE TABLE IF NOT EXISTS knowledge_chunks (
 id INTEGER PRIMARY KEY, document_id TEXT NOT NULL REFERENCES knowledge_documents(id) ON DELETE CASCADE,
 chunk_no INTEGER NOT NULL, content TEXT NOT NULL, location TEXT, UNIQUE(document_id,chunk_no)
);
CREATE TABLE IF NOT EXISTS reference_standards (
 standard_id TEXT PRIMARY KEY NOT NULL, domain TEXT NOT NULL, metric TEXT NOT NULL, unit TEXT NOT NULL,
 lower REAL, upper REAL, stage TEXT, weight_min_kg REAL, weight_max_kg REAL,
 weight_min_inclusive INTEGER NOT NULL DEFAULT 1 CHECK(weight_min_inclusive IN (0,1)),
 weight_max_inclusive INTEGER NOT NULL DEFAULT 1 CHECK(weight_max_inclusive IN (0,1)),
 conditions TEXT, source_id TEXT, source_url TEXT, locator TEXT, reference_type TEXT,
 status TEXT NOT NULL DEFAULT 'active', CHECK(lower IS NULL OR upper IS NULL OR lower<=upper)
);
CREATE TABLE IF NOT EXISTS decision_sessions (
 id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 title_is_manual INTEGER NOT NULL DEFAULT 0 CHECK(title_is_manual IN (0,1))
);
CREATE TABLE IF NOT EXISTS decision_tasks (
 id TEXT PRIMARY KEY NOT NULL, title TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('running','waiting_input','completed','failed')),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, messages_json TEXT NOT NULL DEFAULT '[]',
 context_json TEXT NOT NULL DEFAULT '{}', loaded_skills_json TEXT NOT NULL DEFAULT '[]',
 tool_calls_json TEXT NOT NULL DEFAULT '[]', report TEXT, citations_json TEXT NOT NULL DEFAULT '[]'
);
"""


def database_path(path=None):
    return Path(path or os.environ.get("XUMU_DB_PATH") or PROJECT_ROOT / "runtime/app.sqlite3").resolve()


@contextmanager
def connect(path=None):
    conn = sqlite3.connect(database_path(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(path=None):
    path = database_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as conn:
        conn.executescript(SCHEMA + batch_history.SCHEMA)
        _migrate_sessions(conn)
    return path


def _migrate_sessions(conn):
    """Additive, idempotent upgrade. Never touch existing task payloads or statuses."""
    conn.execute("BEGIN IMMEDIATE")
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(decision_tasks)")}
    if "session_id" not in columns:
        conn.execute("ALTER TABLE decision_tasks ADD COLUMN session_id TEXT REFERENCES decision_sessions(id) ON DELETE RESTRICT")
    if "turn_index" not in columns:
        conn.execute("ALTER TABLE decision_tasks ADD COLUMN turn_index INTEGER CHECK(turn_index IS NULL OR (typeof(turn_index)='integer' AND turn_index>=1))")
    for task in conn.execute("SELECT id,title,created_at,updated_at FROM decision_tasks WHERE session_id IS NULL").fetchall():
        session_id = uuid4().hex
        conn.execute("INSERT INTO decision_sessions(id,title,created_at,updated_at) VALUES(?,?,?,?)",
                     (session_id, task["title"], task["created_at"], task["updated_at"]))
        conn.execute("UPDATE decision_tasks SET session_id=?,turn_index=1 WHERE id=?", (session_id, task["id"]))
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS decision_task_turn ON decision_tasks(session_id,turn_index)")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS decision_session_pending ON decision_tasks(session_id) WHERE status IN ('running','waiting_input')")
    conn.execute("CREATE INDEX IF NOT EXISTS decision_session_updated ON decision_sessions(updated_at DESC,id DESC)")
    # SQLite ADD COLUMN cannot retrofit NOT NULL without a default on populated tables.
    # Triggers enforce the equivalent for every future insert and disallow reassignment.
    conn.execute("""CREATE TRIGGER IF NOT EXISTS decision_task_session_required
        BEFORE INSERT ON decision_tasks WHEN NEW.session_id IS NULL OR NEW.turn_index IS NULL
        BEGIN SELECT RAISE(ABORT,'任务必须属于会话并有顺序编号'); END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS decision_task_session_immutable
        BEFORE UPDATE OF session_id,turn_index ON decision_tasks
        WHEN NEW.session_id IS NOT OLD.session_id OR NEW.turn_index IS NOT OLD.turn_index
        BEGIN SELECT RAISE(ABORT,'不能修改任务所属会话或顺序'); END""")


def table_info(table):
    if table not in TABLES:
        raise ValueError("仅支持已注册的养殖数据表")
    return TABLES[table]


def get_row(table, identifier, path=None):
    pk = table_info(table)["pk"]
    with connect(path) as conn:
        row = conn.execute(f"SELECT * FROM {table} WHERE {pk}=?", (identifier,)).fetchone()
    if row is None:
        raise LookupError(f"{table} 中不存在编号 {identifier}")
    return dict(row)


def validate_row(table, payload):
    return table_info(table)["model"].model_validate(payload).model_dump()


def check_parent(conn, table, row):
    info = table_info(table)
    parents = ([info["parent"]] if "parent" in info else []) + list(info.get("extra_parents", ()))
    for field, parent_table in parents:
        pk = TABLES[parent_table]["pk"]
        if not conn.execute(f"SELECT 1 FROM {parent_table} WHERE {pk}=?", (row[field],)).fetchone():
            raise ValueError(f"关联对象不存在：{field}={row[field]}")


def existing_row(conn, table, row):
    info = table_info(table)
    clauses = [f"{info['pk']}=?"]
    args = [row[info["pk"]]]
    if "unique" in info:
        clauses.append("(" + " AND ".join(f"{col}=?" for col in info["unique"]) + ")")
        args.extend(row[col] for col in info["unique"])
    return conn.execute(f"SELECT 1 FROM {table} WHERE {' OR '.join(clauses)}", args).fetchone() is not None


def insert_row(conn, table, row):
    # Only validated model fields can become SQL identifiers.
    fields = list(table_info(table)["model"].model_fields)
    conn.execute(
        f"INSERT INTO {table} ({','.join(fields)}) VALUES ({','.join('?' for _ in fields)})",
        [row[field] for field in fields],
    )


def create_row(table, payload, path=None):
    row = validate_row(table, payload)
    with connect(path) as conn:
        check_parent(conn, table, row)
        insert_row(conn, table, row)
    return row


def update_row(table, identifier, changes, path=None, replace=False):
    info = table_info(table)
    current = get_row(table, identifier, path)
    if info["pk"] in changes and changes[info["pk"]] != identifier:
        raise ValueError("不能修改主键编号，请修改其他字段")
    row = validate_row(table, changes if replace else current | changes)
    fields = [f for f in info["model"].model_fields if f != info["pk"]]
    with connect(path) as conn:
        check_parent(conn, table, row)
        conn.execute(
            f"UPDATE {table} SET {','.join(f'{f}=?' for f in fields)} WHERE {info['pk']}=?",
            [row[f] for f in fields] + [identifier],
        )
    return row


def delete_row(table, identifier, path=None):
    pk = table_info(table)["pk"]
    with connect(path) as conn:
        if conn.execute(f"DELETE FROM {table} WHERE {pk}=?", (identifier,)).rowcount == 0:
            raise LookupError(f"不存在编号 {identifier}")


def time_bounds(start, end, is_timestamp=False):
    def bound(value, upper):
        if value is None:
            return None, False
        if not is_timestamp:
            return parse_day(value), False
        if len(value) == 10:
            day = date.fromisoformat(parse_day(value))
            return (day + timedelta(days=int(upper))).isoformat() + " 00:00:00", upper
        return parse_time(value), False

    start_value, _ = bound(start, False)
    end_value, exclusive = bound(end, True)
    if start_value and end_value and (start_value > end_value or (exclusive and start_value == end_value)):
        raise ValueError("开始日期/时间不能晚于结束日期/时间")
    return start_value, end_value, exclusive


def list_rows(table, *, q=None, object_id=None, start=None, end=None, order="asc",
              pig_ids=None, parity_min=None, parity_max=None, path=None):
    info = table_info(table)
    where, args = [], []
    if order not in ("asc", "desc"):
        raise ValueError("order 只能是 asc 或 desc")
    if q:
        fields = [f for f in (info["pk"], "name", "breed") if f in info["model"].model_fields]
        if table == "batch_history_periods":
            fields.extend(("batch_id", "house_id", "growth_stage", "cohort_id"))
        where.append("(" + " OR ".join(f"{f} LIKE ?" for f in fields) + ")")
        args.extend([f"%{q}%"] * len(fields))
    if object_id:
        if "parent" not in info:
            raise ValueError("该表不支持关联对象筛选")
        where.append(f"{info['parent'][0]}=?")
        args.append(object_id)
    if start or end:
        if "time" not in info:
            raise ValueError("日期范围筛选用于养殖记录")
        lower, upper, exclusive = time_bounds(start, end, info["time"] == "observed_at")
        if lower:
            where.append("end_date>=?" if table == "batch_history_periods" else f"{info['time']}>=?")
            args.append(lower)
        if upper:
            where.append(f"{info['time']}{'<' if exclusive else '<='}?")
            args.append(upper)
    if pig_ids is not None or parity_min is not None or parity_max is not None:
        if table != "reproduction_records":
            raise ValueError("个体列表和胎次筛选只适用于繁殖记录")
        if pig_ids is not None:
            if not pig_ids:
                return []
            where.append(f"pig_id IN ({','.join('?' for _ in pig_ids)})")
            args.extend(pig_ids)
        if any(x is not None and x < 1 for x in (parity_min, parity_max)):
            raise ValueError("胎次必须大于0")
        if parity_min is not None and parity_max is not None and parity_min > parity_max:
            raise ValueError("起始胎次不能大于结束胎次")
        for value, operator in ((parity_min, ">="), (parity_max, "<=")):
            if value is not None:
                where.append(f"parity{operator}?")
                args.append(value)
    sql = f"SELECT * FROM {table}"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += f" ORDER BY {info.get('time', info['pk'])} {order.upper()}, {info['pk']} {order.upper()}"
    with connect(path) as conn:
        return [dict(row) for row in conn.execute(sql, args)]


def get_batch(batch_id, path=None):
    return get_row("pig_batches", batch_id, path)


def get_batch_house(batch_id, start=None, end=None, path=None):
    batch = get_batch(batch_id, path)
    if start is None and end is None:
        return {"house": get_row("pig_houses", batch["house_id"], path), "basis": "当前档案归属，不代表历史归属"}
    if start is None or end is None:
        raise ValueError("历史归属查询须同时提供开始和结束日期")
    time_bounds(start, end)
    history = batch_history.resolve(batch_id, start, end, path)
    if history["house_id"] is not None:
        return {"house": get_row("pig_houses", history["house_id"], path),
                "basis": "历史管理记录完整覆盖查询周期且猪舍一致", "history": history}
    return {"house": None, "basis": "历史猪舍归属缺失或跨猪舍，请补充或分段查询；未将当前归属视为历史归属", "history": history}


def get_feeding_records(batch_id, start=None, end=None, path=None):
    return list_rows("feeding_records", object_id=batch_id, start=start, end=end, path=path)


def get_growth_records(batch_id, start=None, end=None, path=None):
    return list_rows("growth_records", object_id=batch_id, start=start, end=end, path=path)


def get_environment_records(house_id, start=None, end=None, path=None):
    return list_rows("environment_records", object_id=house_id, start=start, end=end, path=path)


def get_reproduction_records(pig_id, path=None):
    return list_rows("reproduction_records", object_id=pig_id, path=path)


def get_reproduction_comparison(pig_ids, parity_min=None, parity_max=None, path=None):
    return list_rows("reproduction_records", pig_ids=pig_ids, parity_min=parity_min, parity_max=parity_max, path=path)
