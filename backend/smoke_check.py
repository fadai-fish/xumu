"""Small manual smoke check using a temporary database and a real HTTP server.

From the project root: python -m backend.smoke_check
Only the standard library and the application's installed dependencies are used.
"""

import csv
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zipfile import ZipFile

from . import db
from .init_data import DEFAULT_ARCHIVE, initialize_demo


def main():
    with ZipFile(DEFAULT_ARCHIVE) as package:
        expected = json.loads(package.read("demo_manifest.json"))["counts"]
    with tempfile.TemporaryDirectory(prefix="xumu-smoke-") as temporary:
        path = Path(temporary) / "test.sqlite3"
        initialized = initialize_demo(path)
        assert {t: v["total"] for t, v in initialized["tables"].items()} == expected
        db.update_row("pig_houses", "A01", {"name": "用户修改的名称"}, path)
        repeated = initialize_demo(path)
        assert all(v["inserted"] == 0 for v in repeated["tables"].values())
        assert db.get_row("pig_houses", "A01", path)["name"] == "用户修改的名称"
        with db.connect(path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0] == 13
            for table in ("knowledge_documents", "knowledge_chunks", "reference_standards", "decision_tasks", "decision_sessions"):
                assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        assert db.get_batch_house("PG-001", "2026-08-09", "2026-08-15", path)["house"]["house_id"] == "A01"
        assert db.get_batch_house("PG-002", "2026-08-09", "2026-08-15", path)["house"] is None
        assert len(db.get_feeding_records("PG-001", "2026-08-09", "2026-08-15", path)) == 7
        assert len(db.get_growth_records("PG-001", "2026-08-01", "2026-08-15", path)) == 15
        assert len(db.get_environment_records("A01", "2026-08-09", "2026-08-15", path)) == 14
        assert len(db.get_reproduction_comparison(["S001", "S002", "S003"], 2, 4, path)) == 9
        print("PASS: 13 tables, unified seed records, repeat initialization preserves user edits, related queries")

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        base = f"http://127.0.0.1:{port}"

        def request(route, method="GET", payload=None, body=None, content_type="application/json"):
            if payload is not None:
                body = json.dumps(payload).encode()
            req = Request(base + route, data=body, method=method, headers={"Content-Type": content_type})
            try:
                response = urlopen(req, timeout=5)
            except HTTPError as exc:
                response = exc
            with response:
                raw = response.read()
                return response.status, json.loads(raw) if "application/json" in response.headers.get("Content-Type", "") else raw

        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(port), "--log-level", "error"],
            cwd=db.PROJECT_ROOT, env=os.environ | {"XUMU_DB_PATH": str(path), "PYTHONDONTWRITEBYTECODE": "1"},
        )
        try:
            for _ in range(50):
                try:
                    status, result = request("/api/health")
                    break
                except URLError:
                    if server.poll() is not None:
                        raise RuntimeError("HTTP server failed to start")
                    time.sleep(0.1)
            else:
                raise RuntimeError("HTTP server startup timed out")
            assert status == 200 and result["counts"] == expected
            assert request("/docs")[0] == request("/openapi.json")[0] == 200
            assert request("/api/pig_batches/PG-001/house")[1]["house"]["house_id"] == "A01"
            assert request("/api/growth_records?object_id=PG-001&start=2026-08-09&end=2026-08-15&order=desc")[1]["items"][0]["date"] == "2026-08-15"
            assert request("/api/reproduction_records?pig_ids=S001&pig_ids=S002&parity_min=2&parity_max=4")[1]["total"] == 6
            assert request("/api/pig_houses/A01", "DELETE")[0] == 409

            # One temporary row per business table; remove in reverse FK order.
            created = []
            for table, info in db.TABLES.items():
                original = db.list_rows(table, path=path)[0]
                original[info["pk"]] = "TEMP-" + table
                for field, parent_table in ([info["parent"]] if "parent" in info else []) + list(info.get("extra_parents", ())):
                    original[field] = "TEMP-" + parent_table
                route = f"/api/{table}"
                assert request(route, "POST", original)[0] == 201
                identifier = original[info["pk"]]
                assert request(route + "/" + identifier)[1][info["pk"]] == identifier
                edits = {"name": "临时改名", "breed": "临时品种", "temperature_c": 29, "total_born": 18, "count": 121, "cohort_id": "TEMP-COHORT"}
                field = next(key for key in edits if key in original)
                value = edits[field]
                assert request(route + "/" + identifier, "PATCH", {field: value})[1][field] == value
                created.append(route + "/" + identifier)
            for route in reversed(created):
                assert request(route, "DELETE")[0] == 204
                assert request(route)[0] == 404
            print("PASS: real FastAPI startup/Swagger, list filters, eight-table CRUD, referenced deletion rejected")

            def upload(content):
                boundary = "xumu-smoke-boundary"
                body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="records.csv"\r\nContent-Type: text/csv\r\n\r\n').encode() + content + f"\r\n--{boundary}--\r\n".encode()
                return request("/api/feeding_records/import", "POST", body=body, content_type=f"multipart/form-data; boundary={boundary}")

            with ZipFile(DEFAULT_ARCHIVE) as package:
                invalid = package.read("04_异常测试/feeding_records_invalid.csv").decode("utf-8-sig").splitlines()
                valid_line = "TEMP-CSV,PG-002,2026-08-16,80,1.8,144,16,0.8"
                mixed = (invalid[0] + "\n" + valid_line + "\n" + "\n".join(invalid[1:])).encode()
                status, result = upload(mixed)
                assert status == 422 and {item["row"] for item in result["errors"]} == {3, 4, 5, 6}
                assert len(db.list_rows("feeding_records", path=path)) == expected["feeding_records"]
                assert upload(package.read("04_异常测试/feeding_records_duplicate.csv"))[0] == 422
                assert upload((invalid[0] + "\n" + valid_line).encode())[0] == 200
                assert request("/api/feeding_records/TEMP-CSV", "DELETE")[0] == 204
            for table in db.TABLES:
                status, template = request(f"/api/{table}/template")
                assert status == 200
                assert next(csv.reader(io.StringIO(template.decode("utf-8-sig")))) == list(db.TABLES[table]["model"].model_fields)
            assert request("/api/health")[1]["counts"] == expected
            print("PASS: CSV templates, valid import, duplicate rejection, invalid mixed file fully rolled back")
        finally:
            server.terminate()
            server.wait(timeout=5)
    print("All checks passed; temporary database removed. Demo database was not touched.")


if __name__ == "__main__":
    main()
