"""Reference CRUD, CSV imports and direct applicability checks on SQLite."""

import csv
import io
import sqlite3

from pydantic import ValidationError

from . import db
from .init_data import CsvImportError
from .schemas import ReferenceStandard, StandardQuery

FIELDS = list(ReferenceStandard.model_fields)
GUIDANCE_NOTE = "指南参考目标或最适范围，不是法规强制合规限值。"


def list_standards(domain=None, metric=None, status=None, path=None):
    filters = {"domain": domain, "metric": metric, "status": status}
    selected = {key: value for key, value in filters.items() if value is not None}
    sql = "SELECT * FROM reference_standards"
    if selected:
        sql += " WHERE " + " AND ".join(f"{key}=?" for key in selected)
    with db.connect(path) as conn:
        return [dict(row) for row in conn.execute(sql + " ORDER BY standard_id", list(selected.values()))]


def get_standard(identifier, path=None):
    with db.connect(path) as conn:
        row = conn.execute("SELECT * FROM reference_standards WHERE standard_id=?", (identifier,)).fetchone()
    if row is None:
        raise LookupError("参考标准不存在")
    return dict(row)


def insert_standard(conn, row):
    conn.execute(f"INSERT INTO reference_standards ({','.join(FIELDS)}) VALUES ({','.join('?' for _ in FIELDS)})", [row[key] for key in FIELDS])


def create_standard(payload, path=None):
    row = ReferenceStandard.model_validate(payload).model_dump()
    with db.connect(path) as conn:
        insert_standard(conn, row)
    return row


def update_standard(identifier, changes, path=None):
    current = get_standard(identifier, path)
    if changes.get("standard_id", identifier) != identifier:
        raise ValueError("不能修改标准编号")
    row = ReferenceStandard.model_validate(current | changes).model_dump()
    fields = [key for key in FIELDS if key != "standard_id"]
    with db.connect(path) as conn:
        conn.execute(f"UPDATE reference_standards SET {','.join(f'{key}=?' for key in fields)} WHERE standard_id=?", [row[key] for key in fields] + [identifier])
    return row


def delete_standard(identifier, path=None):
    with db.connect(path) as conn:
        if conn.execute("DELETE FROM reference_standards WHERE standard_id=?", (identifier,)).rowcount == 0:
            raise LookupError("参考标准不存在")


def csv_template():
    output = io.StringIO(newline="")
    csv.writer(output).writerow(FIELDS)
    return "\ufeff" + output.getvalue()


def import_standards(content, path=None, skip_existing=False):
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CsvImportError([{"row": 1, "message": "请使用UTF-8编码"}]) from None
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    errors, inserted, skipped = [], 0, 0
    with db.connect(path) as conn:
        conn.execute("BEGIN")
        try:
            headers = reader.fieldnames or []
            required = {key for key, field in ReferenceStandard.model_fields.items() if field.is_required()}
            if len(headers) != len(set(headers)) or set(headers) - set(FIELDS) or required - set(headers):
                raise CsvImportError([{"row": 1, "message": "表头缺少必填列、有重复列或未知列"}])
            for values in reader:
                line = reader.line_num
                try:
                    if None in values or any(value is None for value in values.values()):
                        raise ValueError("列数与表头不一致")
                    row = {key: value.strip() or None for key, value in values.items()}
                    # Original CSV omits closed/open bounds; use its explicitly known condition.
                    if row.get("weight_max_inclusive") is None:
                        row["weight_max_inclusive"] = not (row.get("conditions") or "").startswith("25≤体重<60；")
                    if row.get("weight_min_inclusive") is None:
                        row["weight_min_inclusive"] = True
                    row = ReferenceStandard.model_validate(row).model_dump()
                    exists = conn.execute("SELECT 1 FROM reference_standards WHERE standard_id=?", (row["standard_id"],)).fetchone()
                    if exists and skip_existing:
                        skipped += 1
                        continue
                    insert_standard(conn, row)
                    inserted += 1
                except (ValueError, sqlite3.IntegrityError) as exc:
                    if isinstance(exc, ValidationError):
                        message = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors(include_context=False))
                    else:
                        message = "标准编号重复" if isinstance(exc, sqlite3.IntegrityError) else str(exc)
                    errors.append({"row": line, "message": message})
        except csv.Error as exc:
            errors.append({"row": reader.line_num, "message": f"CSV格式错误：{exc}"})
        if errors:
            raise CsvImportError(errors)
    return {"inserted": inserted, "skipped": skipped}


def query_reference_standards(domain, metric, unit, stage=None, weight_kg=None, conditions=None, path=None):
    query = StandardQuery(domain=domain, metric=metric, unit=unit, stage=stage, weight_kg=weight_kg, conditions=conditions)
    matches, pending = [], []
    for row in list_standards(query.domain, query.metric, "active", path):
        if row["unit"].replace("°C", "℃") != query.unit.replace("°C", "℃"):
            continue
        missing = []
        if row["weight_min_kg"] is not None or row["weight_max_kg"] is not None:
            if query.weight_kg is None:
                missing.append("体重")
            else:
                lower, upper = row["weight_min_kg"], row["weight_max_kg"]
                if lower is not None and (query.weight_kg < lower or (query.weight_kg == lower and not row["weight_min_inclusive"])):
                    continue
                if upper is not None and (query.weight_kg > upper or (query.weight_kg == upper and not row["weight_max_inclusive"])):
                    continue
        if row["stage"]:
            if query.stage is None or query.stage in ("unknown", "未知"):
                missing.append("生长或生理阶段")
            elif query.stage == "breeding" and row["stage"] in ("gestating", "lactating"):
                missing.append("具体生理阶段（不能把种猪直接当作妊娠母猪）")
            elif row["stage"] != query.stage:
                continue
        text = row["conditions"] or ""
        if text in (
            "高温天气管理；最适温度参考，不是合规边界",
            "高温天气管理；保育仔猪最适温度参考",
            "高温天气管理；妊娠母猪最适温度参考",
        ):
            if query.conditions is None:
                missing.append("是否属于高温天气管理场景")
            elif query.conditions != "高温天气管理" and query.conditions != text:
                continue
        elif text:
            # Known nutritional notes describe units, bounds and interpretation already checked above.
            known_notes = (
                "25≤体重<60；饲料质量百分比；参考目标而非最低限值",
                "60≤体重≤80；饲料质量百分比；参考目标而非最低限值",
                "60≤体重≤80；消化能口径；无输入不评价",
            )
            if text not in known_notes:
                if query.conditions is None:
                    missing.append(f"需确认适用条件：{text}")
                elif query.conditions != text:
                    continue
        if missing:
            pending.append({"standard_id": row["standard_id"], "missing": missing})
        else:
            matches.append(row)
    if len({(row["lower"], row["upper"], row["reference_type"]) for row in matches}) > 1:
        status, message = "conflict", "存在相互冲突的参考值，请核对来源；未自动选取。"
    elif pending:
        status, message = "needs_context", "缺少适用条件，尚不能确认所有相关参考项；请补充条件。"
    elif matches:
        status, message = "matched", "找到适用参考值。"
    else:
        status, message = "no_match", "无匹配参考值，未沿用其他阶段、体重或指标口径的标准。"
    return {"status": status, "message": message, "matches": matches, "missing_conditions": pending, "note": GUIDANCE_NOTE}
