"""Small end-to-end CLI check. Real Embedding required; all writes use a temporary DB.

Run: python -m backend.init_check
"""
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile

from . import db, knowledge
from .init_data import preflight_archive


def main():
    manifest = preflight_archive()
    knowledge.embedding_config()
    with tempfile.TemporaryDirectory(prefix="xumu-init-check-") as folder:
        path = Path(folder) / "test.sqlite3"
        environment = os.environ | {"XUMU_DB_PATH": str(path), "PYTHONDONTWRITEBYTECODE": "1"}

        def run(extra=None, args=()):
            return subprocess.run([sys.executable, "-m", "backend.init_data", *args],
                                  cwd=db.PROJECT_ROOT, env=environment | (extra or {}),
                                  text=True, capture_output=True, timeout=180)

        # Whitespace suppresses local .env fallbacks without exposing any credential.
        absent = run({key: " " for key in ("EMBEDDING_BASE_URL", "EMBEDDING_MODEL", "EMBEDDING_API_KEY")})
        assert absent.returncode == 1 and "Embedding" in absent.stderr
        assert not path.exists(), "缺配置时不应创建数据库"
        removed_mode = run(args=("--knowledge",))
        assert removed_mode.returncode == 2 and not path.exists()
        print("PASS: 缺少配置在写入前失败；旧分步命令不可用。", flush=True)

        fresh = run()
        assert fresh.returncode == 0, fresh.stderr or fresh.stdout
        first = json.loads(fresh.stdout)
        assert first["status"] == "ready" and first["knowledge"]["index"]["status"] == "indexed"
        assert {t: r["total"] for t, r in first["tables"].items()} == manifest["counts"]
        assert sum(r["inserted"] for r in first["tables"].values()) == 1279
        assert first["knowledge"]["documents"]["inserted"] == 8
        assert first["knowledge"]["standards"]["inserted"] == 6
        with db.connect(path) as conn:
            assert conn.execute("SELECT COUNT(*) FROM knowledge_chunks").fetchone()[0] == first["knowledge"]["index"]["chunks"]
            assert conn.execute("SELECT COUNT(*) FROM decision_tasks").fetchone()[0] == 0
            assert not conn.execute("SELECT 1 FROM knowledge_documents WHERE filename='TEMP_KB.md'").fetchone()
            assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        hits = knowledge.search_knowledge("高温对生猪采食量有什么影响", top_k=5, path=path)
        assert any(hit["source_id"] in ("K03", "K04") for hit in hits)
        assert all(hit["content"] and hit["source_url"] for hit in hits)
        print(json.dumps({"fresh_status": first["status"], "index": first["knowledge"]["index"],
                          "rag_sources": [hit["source_id"] for hit in hits]}, ensure_ascii=False), flush=True)

        # Represent user-maintained content without extra indexing requests before the rerun.
        db.update_row("pig_houses", "A01", {"name": "用户保留的猪舍名称"}, path)
        with db.connect(path) as conn:
            conn.execute("UPDATE knowledge_documents SET title=? WHERE source_id='K08'", ("用户保留的知识标题",))
            conn.execute("UPDATE reference_standards SET source_url=? WHERE standard_id='REF-E03'", ("https://example.org/user-reference",))

        def snapshot():
            tables = list(db.TABLES) + ["knowledge_documents", "knowledge_chunks", "reference_standards", "decision_tasks"]
            with db.connect(path) as conn:
                rows = {table: [tuple(row) for row in conn.execute(f"SELECT * FROM {table} ORDER BY 1")] for table in tables}
            files = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in (knowledge.storage_dir(path) / "uploads").iterdir()}
            return rows, files

        before = snapshot()
        repeated = run()
        assert repeated.returncode == 0, repeated.stderr or repeated.stdout
        second = json.loads(repeated.stdout)
        assert second["status"] == "ready"
        assert all(row["inserted"] == 0 for row in second["tables"].values())
        assert second["knowledge"]["documents"]["inserted"] == second["knowledge"]["standards"]["inserted"] == 0
        assert second["verification"]["existing_modified_business_rows"] == [{"table": "pig_houses", "id": "A01"}]
        assert before == snapshot(), "重复初始化改动了用户数据或产生重复记录"
        print("PASS: 真实完整初始化和RAG；重复初始化零插入，保留业务、知识、标准及上传文件。", flush=True)

        # A bound but non-listening local port causes a genuine connection failure,
        # using a non-secret test key. No fake vectors or successful model responses.
        with socket.socket() as unavailable:
            unavailable.bind(("127.0.0.1", 0))
            failure = run({"EMBEDDING_BASE_URL": f"http://127.0.0.1:{unavailable.getsockname()[1]}/v1",
                           "EMBEDDING_MODEL": "unavailable", "EMBEDDING_API_KEY": "non-secret-test"})
        assert failure.returncode == 1, failure.stdout
        failed = json.loads(failure.stdout)
        assert failed["status"] == "index_not_ready" and failed["knowledge"]["index"]["status"] == "failed"
        assert not (knowledge.storage_dir(path) / "index.faiss").exists()
        with db.connect(path) as conn:
            assert {r[0] for r in conn.execute("SELECT index_status FROM knowledge_documents")} == {"failed"}
            assert conn.execute("SELECT COUNT(*) FROM pig_houses").fetchone()[0] == 8
        try:
            knowledge.search_knowledge("高温对采食量的影响", path=path)
        except knowledge.KnowledgeUnavailable:
            pass
        else:
            raise AssertionError("索引失败后仍返回旧检索结果")
        print("PASS: 实际连接失败返回非零退出码，保留数据、标记索引失败且拒绝旧检索结果。", flush=True)
    print("全部统一初始化检查通过，临时数据库与索引已清理；正式数据库未修改。")


if __name__ == "__main__":
    main()
