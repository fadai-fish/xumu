"""One-request CSV imports and non-destructive initialization from the original ZIP."""

import argparse
import csv
import io
import json
import sqlite3
from zipfile import ZipFile

from pydantic import ValidationError

from . import db

DEFAULT_ARCHIVE = db.PROJECT_ROOT / "文档/生猪智慧养殖_测试数据与知识库.zip"


class CsvImportError(ValueError):
    def __init__(self, errors):
        super().__init__("CSV校验失败，整个文件未写入")
        self.errors = errors


def csv_template(table):
    output = io.StringIO(newline="")
    csv.writer(output).writerow(db.table_info(table)["model"].model_fields)
    return "\ufeff" + output.getvalue()


def read_csv(table, content):
    model = db.table_info(table)["model"]
    errors, rows = [], []
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise CsvImportError([{"row": 1, "message": "文件必须使用UTF-8编码（可带BOM）"}]) from None
    reader = csv.DictReader(io.StringIO(text, newline=""), strict=True)
    try:
        headers = reader.fieldnames or []
        required = {name for name, field in model.model_fields.items() if field.is_required()}
        if len(headers) != len(set(headers)) or set(headers) - model.model_fields.keys() or required - set(headers):
            raise CsvImportError([{"row": 1, "message": "表头缺少必填列、有未知列或重复列，请使用该类型CSV模板"}])
        while True:
            line = reader.line_num + 1
            try:
                row = next(reader)
            except StopIteration:
                break
            if None in row or any(value is None for value in row.values()):
                errors.append({"row": line, "message": "列数与表头不一致"})
                continue
            row = {key: value.strip() if value.strip() else None for key, value in row.items()}
            try:
                rows.append((line, db.validate_row(table, row)))
            except ValidationError as exc:
                for error in exc.errors(include_url=False, include_context=False):
                    errors.append({"row": line, "field": ".".join(map(str, error["loc"])), "message": error["msg"]})
    except csv.Error as exc:
        errors.append({"row": reader.line_num, "message": f"CSV格式错误：{exc}"})
    return rows, errors


def write_csv_rows(conn, table, rows, errors, skip_existing=False):
    inserted = skipped = 0
    for line, row in rows:
        try:
            if db.existing_row(conn, table, row):
                if skip_existing:
                    skipped += 1
                    continue
                raise ValueError("主键或业务唯一键重复，未覆盖已有数据")
            db.check_parent(conn, table, row)
            db.insert_row(conn, table, row)
            inserted += 1
        except (ValueError, sqlite3.IntegrityError) as exc:
            errors.append({"row": line, "message": str(exc)})
    if errors:
        raise CsvImportError(sorted(errors, key=lambda item: item["row"]))
    return {"inserted": inserted, "skipped": skipped}


def import_csv(table, content, path=None):
    rows, errors = read_csv(table, content)
    with db.connect(path) as conn:
        conn.execute("BEGIN")
        result = write_csv_rows(conn, table, rows, errors)
    return {"table": table, **result}


def initialize_demo(path=None, archive=DEFAULT_ARCHIVE):
    path = db.init_db(path)
    results = {}
    with ZipFile(archive) as package, db.connect(path) as conn:
        conn.execute("BEGIN")
        # The explicit whitelist/order excludes knowledge resources and negative samples.
        for table in db.TABLES:
            rows, errors = read_csv(table, package.read(f"01_养殖数据/{table}.csv"))
            results[table] = write_csv_rows(conn, table, rows, errors, skip_existing=True)
            results[table]["total"] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    return {"database": str(path), "data_label": "模拟数据", "business_date": db.DEMO_DATE, "tables": results}


def initialize_knowledge(path=None, archive=DEFAULT_ARCHIVE):
    from . import knowledge, standards

    path = db.init_db(path)
    inserted = skipped = 0
    with ZipFile(archive) as package:
        for filename in sorted(n for n in package.namelist() if n.startswith("02_知识文档/") and n.endswith(".md")):
            content = package.read(filename)
            metadata = knowledge.extract_metadata(content.decode("utf-8-sig"), filename)
            identifier = metadata["source_id"]
            with db.connect(path) as conn:
                exists = conn.execute("SELECT 1 FROM knowledge_documents WHERE id=? OR source_id=?", (identifier, identifier)).fetchone()
            if exists:
                skipped += 1
                continue
            knowledge.add_document(filename, content, path=path, rebuild=False, document_id=identifier)
            inserted += 1
        reference_result = standards.import_standards(package.read("03_参考标准/reference_standards.csv"), path, skip_existing=True)
    return {"documents": {"inserted": inserted, "skipped": skipped, "total": len(knowledge.list_documents(path=path))},
            "standards": reference_result | {"total": len(standards.list_standards(path=path))},
            "index": knowledge.rebuild_index(path)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="从原测试ZIP初始化模拟养殖数据；已存在的记录跳过，不清空或覆盖")
    parser.add_argument("--db", help="SQLite路径，默认runtime/app.sqlite3；也可使用XUMU_DB_PATH")
    parser.add_argument("--archive", default=str(DEFAULT_ARCHIVE), help="原测试数据ZIP路径")
    parser.add_argument("--knowledge", action="store_true", help="只初始化8份知识文档与6条参考标准；配置有效时构建真实向量索引")
    args = parser.parse_args()
    try:
        initializer = initialize_knowledge if args.knowledge else initialize_demo
        print(json.dumps(initializer(args.db, args.archive), ensure_ascii=False, indent=2))
    except CsvImportError as exc:
        parser.exit(1, json.dumps({"message": str(exc), "errors": exc.errors}, ensure_ascii=False) + "\n")
