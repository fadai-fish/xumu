"""CSV management and one-command initialization of the complete demo resources.

Run from the project root: python -m backend.init_data
The configured SQLite file is reused. Existing rows are not overwritten.
"""
import argparse
import csv
import io
import json
import sqlite3
from pathlib import Path
from zipfile import ZipFile, BadZipFile

from pydantic import ValidationError
from . import db

DEFAULT_ARCHIVE = db.PROJECT_ROOT / "文档/生猪智慧养殖_测试数据与知识库.zip"


class CsvImportError(ValueError):
    def __init__(self, errors):
        super().__init__("CSV校验失败，整个业务CSV导入事务未提交")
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
    """Existing HTTP/CSV management API; not a separate deployment initializer."""
    rows, errors = read_csv(table, content)
    with db.connect(path) as conn:
        conn.execute("BEGIN")
        result = write_csv_rows(conn, table, rows, errors)
    return {"table": table, **result}


def preflight_archive(archive=DEFAULT_ARCHIVE):
    """Reject incomplete/mismatched seed packages before touching SQLite."""
    from . import knowledge
    from .schemas import DocumentMetadata, ReferenceStandard

    with ZipFile(archive) as package:
        names = package.namelist()
        if len(names) != len(set(names)) or package.testzip() is not None:
            raise ValueError("数据包重复文件或CRC校验失败")
        manifest = json.loads(package.read("demo_manifest.json"))
        expected = manifest["counts"]
        if set(expected) != set(db.TABLES):
            raise ValueError("业务表与完整数据包不一致，请先完成5.1数据库结构升级")
        if manifest["business_date"] != db.DEMO_DATE:
            raise ValueError("业务截止日与程序配置不一致")
        for table, count in expected.items():
            rows, errors = read_csv(table, package.read(f"01_养殖数据/{table}.csv"))
            if errors:
                raise CsvImportError([dict(error, table=table) for error in errors])
            pk = db.TABLES[table]["pk"]
            if len(rows) != count or len({row[pk] for _, row in rows}) != count:
                raise ValueError(f"{table} 种子记录数量或主键不符合清单")
            unique = db.TABLES[table].get("unique")
            if unique and len({tuple(row[k] for k in unique) for _, row in rows}) != count:
                raise ValueError(f"{table} 业务唯一键重复")
        docs = sorted(n for n in names if n.startswith("02_知识文档/") and n.endswith(".md"))
        source_ids = set()
        for filename in docs:
            text, sections = knowledge.parse_document(Path(filename).name, package.read(filename))
            meta = DocumentMetadata.model_validate(knowledge.extract_metadata(text, Path(filename).name))
            if not meta.source_id or meta.source_id in source_ids or not knowledge.chunk_sections(sections):
                raise ValueError(f"知识文档缺少唯一资料编号或正文：{filename}")
            source_ids.add(meta.source_id)
        if len(docs) != manifest["knowledge_documents"] or sorted(source_ids) != sorted(manifest["knowledge_source_ids"]):
            raise ValueError("知识文档与清单不一致")
        reader = csv.DictReader(io.StringIO(package.read("03_参考标准/reference_standards.csv").decode("utf-8-sig")), strict=True)
        headers = reader.fieldnames or []
        required = {key for key, field in ReferenceStandard.model_fields.items() if field.is_required()}
        if len(headers) != len(set(headers)) or set(headers) - ReferenceStandard.model_fields.keys() or required - set(headers):
            raise ValueError("参考标准CSV表头缺少必填列、有重复列或未知列")
        standard_ids = set()
        for values in reader:
            if None in values or any(v is None for v in values.values()):
                raise ValueError("参考标准CSV列数错误")
            row = {k: v.strip() or None for k, v in values.items()}
            if row.get("weight_max_inclusive") is None:
                row["weight_max_inclusive"] = not (row.get("conditions") or "").startswith("25≤体重<60；")
            if row.get("weight_min_inclusive") is None:
                row["weight_min_inclusive"] = True
            standard = ReferenceStandard.model_validate(row)
            if standard.standard_id in standard_ids or standard.source_id not in source_ids:
                raise ValueError("参考标准编号重复或资料来源未纳入完整数据包")
            standard_ids.add(standard.standard_id)
        if len(standard_ids) != manifest["reference_standards"] or sorted(standard_ids) != sorted(manifest["reference_standard_ids"]):
            raise ValueError("参考标准与清单不一致")
    return manifest


def initialize_demo(path=None, archive=DEFAULT_ARCHIVE):
    """Internal business-data step; retained for existing smoke/metric tests."""
    path = db.init_db(path)
    results = {}
    with ZipFile(archive) as package, db.connect(path) as conn:
        conn.execute("BEGIN")
        for table in db.TABLES:
            rows, errors = read_csv(table, package.read(f"01_养殖数据/{table}.csv"))
            results[table] = write_csv_rows(conn, table, rows, errors, skip_existing=True)
            results[table]["total"] = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        if conn.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("业务数据库存在外键错误，导入事务已回滚")
    return {"database": str(path), "data_label": "模拟数据", "business_date": db.DEMO_DATE, "tables": results}


def initialize_knowledge(path=None, archive=DEFAULT_ARCHIVE):
    """Internal knowledge/standards step; always build the real index once."""
    from . import knowledge, standards
    path = db.init_db(path)
    inserted = skipped = 0
    with ZipFile(archive) as package:
        for filename in sorted(n for n in package.namelist() if n.startswith("02_知识文档/") and n.endswith(".md")):
            content = package.read(filename)
            metadata = knowledge.extract_metadata(content.decode("utf-8-sig"), Path(filename).name)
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


def verify_seed_presence(path, archive, manifest):
    """Verify all seed keys exist; count modified user rows separately, never overwrite."""
    differences = []
    with ZipFile(archive) as package, db.connect(path) as conn:
        for table in db.TABLES:
            rows, errors = read_csv(table, package.read(f"01_养殖数据/{table}.csv"))
            if errors:
                raise CsvImportError(errors)
            pk = db.TABLES[table]["pk"]
            for _, row in rows:
                actual = conn.execute(f"SELECT * FROM {table} WHERE {pk}=?", (row[pk],)).fetchone()
                if actual is None:
                    raise ValueError(f"种子主键缺失（可能业务唯一键与已有数据冲突）：{table}/{row[pk]}")
                if any(actual[k] != v for k, v in row.items()):
                    differences.append({"table": table, "id": row[pk]})
        for identifier in manifest["knowledge_source_ids"]:
            row = conn.execute("SELECT id,file_path FROM knowledge_documents WHERE source_id=?", (identifier,)).fetchone()
            if not row or not Path(row["file_path"]).is_file():
                raise ValueError(f"知识文档缺失或上传文件不存在：{identifier}；请在知识库管理中修复，不自动覆盖")
            if not conn.execute("SELECT 1 FROM knowledge_chunks WHERE document_id=?", (row["id"],)).fetchone():
                raise ValueError(f"知识文档缺少分块：{identifier}；请在知识库管理中重新导入正文")
        for identifier in manifest["reference_standard_ids"]:
            if not conn.execute("SELECT 1 FROM reference_standards WHERE standard_id=?", (identifier,)).fetchone():
                raise ValueError(f"参考标准未导入：{identifier}")
        if conn.execute("PRAGMA foreign_key_check").fetchall():
            raise ValueError("数据库存在外键异常")
    return {"seed_business_rows": sum(manifest["counts"].values()), "seed_knowledge_documents": manifest["knowledge_documents"],
            "seed_reference_standards": manifest["reference_standards"], "existing_modified_business_rows": differences}


def initialize_all(path=None, archive=DEFAULT_ARCHIVE):
    """Single public initialization flow. No destructive reset or second DB."""
    from . import knowledge
    manifest = preflight_archive(archive)
    # Fail before writes on absent/invalid configuration; no fake embedding.
    try:
        knowledge.embedding_config()
    except knowledge.KnowledgeUnavailable as exc:
        raise ValueError(str(exc)) from None
    business = initialize_demo(path, archive)
    resources = initialize_knowledge(path, archive)
    verified = verify_seed_presence(db.database_path(path), archive, manifest)
    ready = resources["index"].get("status") == "indexed"
    return {"status": "ready" if ready else "index_not_ready", **business,
            "knowledge": resources, "verification": verified}


def main():
    parser = argparse.ArgumentParser(description="一次初始化完整演示业务数据、知识文档、参考标准并构建真实向量索引；使用原SQLite数据库")
    parser.parse_args()  # No --knowledge or alternate deployment data mode.
    try:
        result = initialize_all()
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result["status"] != "ready":
            parser.exit(1, "资料已导入，但向量索引未就绪；检查Embedding配置/网络后重跑同一命令。\n")
    except CsvImportError as exc:
        parser.exit(1, json.dumps({"message": str(exc), "errors": exc.errors}, ensure_ascii=False) + "\n")
    except (ValueError, OSError, KeyError, BadZipFile, sqlite3.Error) as exc:
        parser.exit(1, f"初始化未完成：{exc}；修正问题后重跑同一命令。\n")
    except Exception as exc:
        # Embedding/provider errors may contain credentials; avoid exposing raw responses.
        parser.exit(1, f"初始化未完成（{type(exc).__name__}）；检查依赖、Embedding配置及服务状态后重跑同一命令。\n")


if __name__ == "__main__":
    main()
