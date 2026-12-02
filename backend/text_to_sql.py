"""SQLite business schema and bounded, authorized read-only queries for the existing Agent."""
import json
import math
import re
import sqlite3
import time
from pathlib import Path

import yaml

from . import db

SEMANTIC_FILE = Path(__file__).with_name("semantic_schema.yaml")
BUSINESS_TABLES = frozenset(db.TABLES)
MAX_SQL_BYTES = 20000
MAX_ROWS = 100
MAX_COLUMNS = 32
MAX_VALUE_BYTES = 32768
MAX_RESULT_BYTES = 65536
MAX_SECONDS = 2.0
MAX_VM_STEPS = 1000000
SAFE_FUNCTIONS = frozenset("""abs round min max sum avg count total group_concat coalesce ifnull nullif iif
lower upper trim ltrim rtrim length substr substring instr replace
 date time datetime julianday unixepoch strftime timediff
 row_number rank dense_rank percent_rank cume_dist ntile lag lead first_value last_value nth_value
 ceil ceiling floor sqrt power mod""".split())


def _connect(path=None):
    # path is supplied by the server, never part of the model's parameter schema.
    database = db.database_path(path)
    if not database.is_file():
        raise ValueError("业务数据库不存在，请先执行统一初始化")
    conn = sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=1, cached_statements=0)
    try:
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA trusted_schema=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-2048")
        if hasattr(conn, "enable_load_extension"):
            conn.enable_load_extension(False)
        if hasattr(sqlite3, "SQLITE_DBCONFIG_DQS_DML"):
            conn.setconfig(sqlite3.SQLITE_DBCONFIG_DQS_DML, False)
        return conn
    except Exception:
        conn.close()
        raise


def get_database_schema(path=None):
    """Combine real SQLite metadata with checked human business meanings, not a second DDL."""
    with SEMANTIC_FILE.open(encoding="utf-8") as source:
        semantic = yaml.safe_load(source)
    if not isinstance(semantic, dict) or set(semantic.get("tables", {})) != BUSINESS_TABLES:
        raise ValueError("业务语义配置与八张业务表不一致")
    tables = []
    conn = _connect(path)
    try:
        for name in db.TABLES:
            actual = conn.execute("SELECT type FROM sqlite_schema WHERE name=?", (name,)).fetchone()
            if not actual or actual[0] != "table":
                raise ValueError(f"真实业务表不存在或不是数据表：{name}")
            fields = conn.execute(f'PRAGMA table_info("{name}")').fetchall()
            meanings = semantic["tables"][name]
            if {row[1] for row in fields} != set(meanings["fields"]):
                raise ValueError(f"业务语义字段与实际SQLite不一致：{name}；请同步语义定义")
            columns = [{"name": r[1], "type": r[2], "not_null": bool(r[3]), "default": r[4],
                        "primary_key_position": r[5], **meanings["fields"][r[1]]} for r in fields]
            if any(not col.get("meaning") or "unit" not in col or not col.get("aliases") for col in columns):
                raise ValueError(f"字段语义缺少含义、单位或别名：{name}")
            foreign_keys = [{"column": r[3], "references_table": r[2], "references_column": r[4]}
                            for r in conn.execute(f'PRAGMA foreign_key_list("{name}")')]
            unique_keys = []
            for index in conn.execute(f'PRAGMA index_list("{name}")'):
                if index[2]:
                    # SQLite-owned identifiers are escaped, never read from YAML/user input.
                    quoted = index[1].replace('"', '""')
                    unique_keys.append([r[2] for r in conn.execute(f'PRAGMA index_info("{quoted}")')])
            tables.append({"name": name, **{k: v for k, v in meanings.items() if k != "fields"},
                           "columns": columns, "foreign_keys": foreign_keys, "unique_keys": unique_keys})
    finally:
        conn.close()
    required = {"name", "aliases", "unit", "sources", "calculation", "applicability", "completeness"}
    for metric in semantic["metrics"]:
        if not required <= metric.keys():
            raise ValueError("指标语义定义不完整")
        for source in metric["sources"]:
            table, column = source.split(".")
            if table not in BUSINESS_TABLES or column not in semantic["tables"][table]["fields"]:
                raise ValueError(f"指标来源与真实Schema不一致：{source}")
    return {"dialect": "SQLite", "business_date": db.DEMO_DATE, "timezone": "Asia/Shanghai",
            "tables": tables, "metrics": semantic["metrics"], "rules": semantic["rules"],
            "query_limits": {"max_rows": MAX_ROWS, "max_columns": MAX_COLUMNS, "max_sql_bytes": MAX_SQL_BYTES,
                             "max_result_bytes": MAX_RESULT_BYTES, "seconds": MAX_SECONDS,
                             "functions": sorted(SAFE_FUNCTIONS), "recursive_cte": False}}


def execute_readonly_sql(sql, path=None):
    """Execute a single SELECT/CTE, with database authorization independent of text checks.

    Returns positional rows: duplicate column names never overwrite a value.
    Errors are raised so the existing Agent records a failed tool call.
    """
    if not isinstance(sql, str) or not sql.strip() or "\x00" in sql:
        raise ValueError("SQL必须为非空查询文本，不能包含NUL")
    if len(sql.encode("utf-8")) > MAX_SQL_BYTES:
        raise ValueError(f"SQL超过{MAX_SQL_BYTES}字节，请缩小查询")
    # This only excludes non-query wrappers such as EXPLAIN. Authorizer below
    # is the actual permission boundary, including everything inside a WITH.
    leading = re.sub(r"\A(?:\s+|--[^\n]*(?:\n|$)|/\*[\s\S]*?\*/)*", "", sql)
    if not re.match(r"(?i)(select|with)\b", leading):
        raise ValueError("仅允许单条SELECT或只读WITH查询，不允许PRAGMA、EXPLAIN或写操作")
    started = time.monotonic()
    steps = 0
    denied = None
    interrupted = False

    def authorize(action, arg1, arg2, database, origin):
        nonlocal denied
        if action == sqlite3.SQLITE_SELECT:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_READ and (database == "main" or database is None and arg2 == "") and arg1 in BUSINESS_TABLES:
            return sqlite3.SQLITE_OK
        if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in SAFE_FUNCTIONS:
            return sqlite3.SQLITE_OK
        denied = (f"只允许访问八张业务表：{arg1}" if action == sqlite3.SQLITE_READ else
                  f"SQL函数未开放：{arg2}" if action == sqlite3.SQLITE_FUNCTION else
                  "递归CTE未开放，请使用有界的普通CTE或窗口函数" if action == sqlite3.SQLITE_RECURSIVE else
                  "只允许查询；写入、结构修改、事务控制及数据库管理操作均禁止")
        return sqlite3.SQLITE_DENY

    def progress():
        nonlocal steps, interrupted
        steps += 1000
        interrupted = steps > MAX_VM_STEPS or time.monotonic() - started > MAX_SECONDS
        return int(interrupted)

    conn = _connect(path)
    try:
        for category, limit in ((sqlite3.SQLITE_LIMIT_LENGTH, MAX_VALUE_BYTES),
                                (sqlite3.SQLITE_LIMIT_SQL_LENGTH, MAX_SQL_BYTES),
                                (sqlite3.SQLITE_LIMIT_COLUMN, MAX_COLUMNS),
                                (sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 100),
                                (sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 20),
                                (sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 0),
                                (sqlite3.SQLITE_LIMIT_ATTACHED, 0),
                                (sqlite3.SQLITE_LIMIT_VDBE_OP, 100000)):
            conn.setlimit(category, limit)
        conn.set_authorizer(authorize)
        conn.set_progress_handler(progress, 1000)
        cursor = conn.execute(sql)  # sqlite3 rejects multiple statements; never executescript.
        if cursor.description is None:
            raise ValueError("SQL没有查询结果列")
        columns = [col[0] for col in cursor.description]
        result = {"sql": sql, "columns": columns, "rows": [], "row_count": 0,
                  "truncated": False, "truncation_reason": None, "elapsed_ms": 0}
        # Budget includes SQL, column labels and envelope, not just cell payloads.
        size = len(json.dumps(result, ensure_ascii=False).encode("utf-8")) + 128
        if size > MAX_RESULT_BYTES:
            raise ValueError("SQL与结果列名超过返回大小限制，请简化查询")
        while True:
            row = cursor.fetchone()
            if row is None:
                break
            if time.monotonic() - started > MAX_SECONDS:
                raise ValueError("SQL超过执行时间限制，请缩小范围或先聚合再关联")
            if len(result["rows"]) >= MAX_ROWS:
                result.update(truncated=True, truncation_reason="row_limit")
                break
            if any(isinstance(v, bytes) or isinstance(v, float) and not math.isfinite(v) for v in row):
                raise ValueError("查询产生BLOB或非有限数值，请转换为有限的业务标量")
            row_size = len(json.dumps(row, ensure_ascii=False, allow_nan=False).encode("utf-8")) + 2
            if size + row_size > MAX_RESULT_BYTES:
                result.update(truncated=True, truncation_reason="result_size_limit")
                break
            result["rows"].append(list(row))
            size += row_size
        result.update(row_count=len(result["rows"]), elapsed_ms=round((time.monotonic() - started) * 1000, 2))
        return result
    except sqlite3.Error as exc:
        if denied:
            raise ValueError(denied) from None
        if interrupted:
            raise ValueError("SQL超过执行时间或计算步数限制，请缩小范围、避免笛卡尔积或先聚合再关联") from None
        raise ValueError(f"SQLite查询失败：{exc}；请依据Schema修正，避免超长字段或过多结果列") from None
    except MemoryError:
        raise ValueError("SQL编译资源超限，请简化表达式和子查询") from None
    finally:
        conn.close()
