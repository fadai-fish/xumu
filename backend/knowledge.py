"""Small document library: parse, chunk, real embeddings, one FAISS index."""

import io
import json
import os
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from uuid import uuid4

import faiss
import numpy as np
from docx import Document
from docx.text.paragraph import Paragraph
from dotenv import dotenv_values
from pypdf import PdfReader

from . import db
from .schemas import DocumentMetadata, KnowledgeSearch


class KnowledgeUnavailable(RuntimeError):
    pass


def embedding_config():
    local = dotenv_values(db.PROJECT_ROOT / ".env")
    base = (os.environ.get("EMBEDDING_BASE_URL") or local.get("EMBEDDING_BASE_URL") or "").strip().rstrip("/")
    model = (os.environ.get("EMBEDDING_MODEL") or local.get("EMBEDDING_MODEL") or "").strip()
    key = (os.environ.get("EMBEDDING_API_KEY") or local.get("EMBEDDING_API_KEY") or "").strip()
    if not base or not model or not key:
        raise KnowledgeUnavailable("Embedding未配置完整：需要EMBEDDING_BASE_URL、EMBEDDING_MODEL、EMBEDDING_API_KEY。")
    parsed = urlparse(base)
    if parsed.scheme not in ("https", "http") or not parsed.netloc or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise KnowledgeUnavailable("Embedding地址应为HTTP(S) API基础地址，密钥只能单独配置。")
    return base, model, key


def embed_texts(texts):
    base, model, key = embedding_config()
    url = base if base.endswith("/embeddings") else base + "/embeddings"
    vectors = []
    for offset in range(0, len(texts), 32):
        batch = texts[offset:offset + 32]
        request = Request(url, data=json.dumps({"model": model, "input": batch}).encode(),
                          headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"}, method="POST")
        try:
            with urlopen(request, timeout=60) as response:
                body = json.load(response)
            items = sorted(body["data"], key=lambda item: item["index"])
            if [item["index"] for item in items] != list(range(len(batch))):
                raise ValueError("向量数量或位置编号不正确")
            vectors.extend(item["embedding"] for item in items)
        except HTTPError as exc:
            raise KnowledgeUnavailable(f"Embedding请求失败，HTTP {exc.code}；请检查模型、认证及服务地址。") from None
        except (URLError, TimeoutError, OSError):
            raise KnowledgeUnavailable("Embedding请求失败或超时，请检查服务连接。") from None
        except (KeyError, TypeError, ValueError):
            raise KnowledgeUnavailable("Embedding响应不符合预期，未构建索引。") from None
    try:
        array = np.asarray(vectors, dtype="float32")
        if array.ndim != 2 or array.shape[0] != len(texts) or array.shape[1] == 0 or not np.isfinite(array).all():
            raise ValueError()
        if (np.linalg.norm(array, axis=1) == 0).any():
            raise ValueError()
    except (TypeError, ValueError):
        raise KnowledgeUnavailable("Embedding返回无效向量，未构建索引。") from None
    faiss.normalize_L2(array)
    return array


def storage_dir(path=None):
    database = db.database_path(path)
    return database.parent / (database.stem + "_knowledge")


def parse_document(filename, content):
    suffix = Path(filename).suffix.lower()
    sections = []
    try:
        if suffix in (".md", ".txt"):
            sections = [(content.decode("utf-8-sig"), "全文")]
        elif suffix == ".docx":
            document = Document(io.BytesIO(content))
            for number, block in enumerate(document.iter_inner_content(), 1):
                if isinstance(block, Paragraph):
                    sections.append((block.text, f"正文段落{number}"))
                else:
                    sections.append(("\n".join(" | ".join(cell.text for cell in row.cells) for row in block.rows), f"正文表格{number}"))
        elif suffix == ".pdf":
            document = PdfReader(io.BytesIO(content))
            sections = [(page.extract_text() or "", f"第{number}页") for number, page in enumerate(document.pages, 1)]
        else:
            raise ValueError("仅支持MD、TXT、DOCX及文字型PDF")
    except ValueError:
        raise
    except Exception:
        raise ValueError("文档解析失败，请检查文件格式、编码或是否加密") from None
    sections = [(text.strip(), location) for text, location in sections if text.strip()]
    if not sections:
        if suffix == ".pdf":
            raise ValueError("PDF无法提取文字，可能为扫描件；本系统不提供OCR")
        raise ValueError("文档没有可用文字")
    full_text = "\n\n".join(text for text, _ in sections)
    return full_text, sections


def chunk_sections(sections):
    chunks = []
    for text, location in sections:
        if len(text) <= 1000:
            chunks.append((text, location))
            continue
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n|(?m:^)(?=#{1,6} )", text) if p.strip()]
        buffer, first, last = [], 1, 1
        for number, paragraph in enumerate(paragraphs, 1):
            if buffer and (sum(map(len, buffer)) + len(paragraph) > 800 or paragraph.startswith("#")):
                chunks.append(("\n\n".join(buffer), f"{location}，段落{first}—{last}"))
                buffer = []
            if len(paragraph) > 800:
                for start in range(0, len(paragraph), 720):
                    chunks.append((paragraph[start:start + 800], f"{location}，段落{number}，字符{start + 1}起"))
            else:
                if not buffer:
                    first = number
                buffer.append(paragraph)
                last = number
        if buffer:
            chunks.append(("\n\n".join(buffer), f"{location}，段落{first}—{last}"))
    return chunks


def extract_metadata(text, filename):
    def field(name):
        match = re.search(rf"^{name}[：:]\s*(.+)$", text, re.MULTILINE)
        return match.group(1).strip() if match else None
    heading = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
    return {"title": heading.group(1).strip() if heading else Path(filename).stem,
            "source_id": field("资料编号"), "domains": [d.strip() for d in (field("领域") or "").split(",") if d.strip()],
            "source_url": field("来源网址"), "source_note": field("资料性质") or "用户上传资料"}


def document_dict(row):
    result = dict(row)
    result["domains"] = json.loads(result.pop("domains_json"))
    result.pop("file_path", None)
    return result


def list_documents(domain=None, q=None, path=None):
    with db.connect(path) as conn:
        rows = [document_dict(row) for row in conn.execute("SELECT * FROM knowledge_documents ORDER BY id")]
    return [row for row in rows if (not domain or domain in row["domains"]) and (not q or q.lower() in (row["title"] + " " + (row["source_id"] or "")).lower())]


def get_document(identifier, path=None):
    with db.connect(path) as conn:
        row = conn.execute("SELECT * FROM knowledge_documents WHERE id=?", (identifier,)).fetchone()
        if row is None:
            raise LookupError("知识文档不存在")
        result = document_dict(row)
        result["chunks"] = [dict(c) for c in conn.execute("SELECT id,chunk_no,content,location FROM knowledge_chunks WHERE document_id=? ORDER BY chunk_no", (identifier,))]
    return result


def invalidate_index(path=None):
    folder = storage_dir(path)
    for name in ("index.faiss", "chunks.json"):
        (folder / name).unlink(missing_ok=True)
    with db.connect(path) as conn:
        conn.execute("UPDATE knowledge_documents SET index_status='pending'")


def rebuild_index(path=None):
    invalidate_index(path)
    folder = storage_dir(path)
    with db.connect(path) as conn:
        rows = conn.execute("SELECT c.id,c.content,d.title FROM knowledge_chunks c JOIN knowledge_documents d ON d.id=c.document_id ORDER BY c.id").fetchall()
    if not rows:
        return {"status": "empty", "chunks": 0, "message": "知识库为空，无可检索片段"}
    try:
        base, model, _ = embedding_config()
    except KnowledgeUnavailable as exc:
        with db.connect(path) as conn:
            conn.execute("UPDATE knowledge_documents SET index_status='unconfigured'")
        return {"status": "unconfigured", "chunks": len(rows), "message": str(exc)}
    try:
        with db.connect(path) as conn:
            conn.execute("UPDATE knowledge_documents SET index_status='building'")
        vectors = embed_texts([row["title"] + "\n" + row["content"] for row in rows])
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        folder.mkdir(parents=True, exist_ok=True)
        faiss.write_index(index, str(folder / "index.faiss"))
        (folder / "chunks.json").write_text(json.dumps({"chunk_ids": [row["id"] for row in rows], "model": model, "base_url": base}), encoding="utf-8")
        with db.connect(path) as conn:
            conn.execute("UPDATE knowledge_documents SET index_status='indexed'")
        return {"status": "indexed", "chunks": index.ntotal, "dimension": index.d, "model": model}
    except Exception as exc:
        for name in ("index.faiss", "chunks.json"):
            (folder / name).unlink(missing_ok=True)
        with db.connect(path) as conn:
            conn.execute("UPDATE knowledge_documents SET index_status='failed'")
        message = str(exc) if isinstance(exc, KnowledgeUnavailable) else "索引构建失败，请检查文档和本地文件后手动重建"
        return {"status": "failed", "message": message}


def ensure_source_unique(conn, source_id, identifier):
    if source_id and conn.execute("SELECT 1 FROM knowledge_documents WHERE source_id=? AND id<>?", (source_id, identifier)).fetchone():
        raise ValueError("资料编号已存在，请修改现有文档或使用不同编号")


def add_document(filename, content, metadata=None, path=None, rebuild=True, document_id=None):
    filename = Path(filename).name
    text, sections = parse_document(filename, content)
    meta = DocumentMetadata.model_validate(extract_metadata(text, filename) | (metadata or {})).model_dump()
    identifier = document_id or uuid4().hex
    chunks = chunk_sections(sections)
    with db.connect(path) as conn:
        ensure_source_unique(conn, meta["source_id"], identifier)
        if conn.execute("SELECT 1 FROM knowledge_documents WHERE id=?", (identifier,)).fetchone():
            raise ValueError("文档编号已存在")
    invalidate_index(path)
    target = storage_dir(path) / "uploads" / (identifier + Path(filename).suffix.lower())
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    with db.connect(path) as conn:
        conn.execute("INSERT INTO knowledge_documents(id,source_id,title,filename,file_path,domains_json,source_url,source_note,index_status) VALUES(?,?,?,?,?,?,?,?,?)",
                     (identifier, meta["source_id"], meta["title"], filename, str(target), json.dumps(meta["domains"]), meta["source_url"], meta["source_note"], "pending"))
        conn.executemany("INSERT INTO knowledge_chunks(document_id,chunk_no,content,location) VALUES(?,?,?,?)", [(identifier, n, value, location) for n, (value, location) in enumerate(chunks, 1)])
    index_state = rebuild_index(path) if rebuild else {"status": "pending"}
    return {"document": get_document(identifier, path), "index": index_state}


def update_document(identifier, changes, path=None):
    current = get_document(identifier, path)
    metadata = {key: current[key] for key in DocumentMetadata.model_fields}
    meta = DocumentMetadata.model_validate(metadata | changes).model_dump()
    with db.connect(path) as conn:
        ensure_source_unique(conn, meta["source_id"], identifier)
    invalidate_index(path)
    with db.connect(path) as conn:
        conn.execute("UPDATE knowledge_documents SET title=?,domains_json=?,source_id=?,source_url=?,source_note=? WHERE id=?",
                     (meta["title"], json.dumps(meta["domains"]), meta["source_id"], meta["source_url"], meta["source_note"], identifier))
    index_state = rebuild_index(path)
    return {"document": get_document(identifier, path), "index": index_state}


def replace_document(identifier, filename, content, path=None):
    get_document(identifier, path)
    filename = Path(filename).name
    _, sections = parse_document(filename, content)
    chunks = chunk_sections(sections)
    with db.connect(path) as conn:
        old_path = Path(conn.execute("SELECT file_path FROM knowledge_documents WHERE id=?", (identifier,)).fetchone()[0])
    invalidate_index(path)
    target = storage_dir(path) / "uploads" / (identifier + Path(filename).suffix.lower())
    target.write_bytes(content)
    with db.connect(path) as conn:
        conn.execute("UPDATE knowledge_documents SET filename=?,file_path=? WHERE id=?", (filename, str(target), identifier))
        conn.execute("DELETE FROM knowledge_chunks WHERE document_id=?", (identifier,))
        conn.executemany("INSERT INTO knowledge_chunks(document_id,chunk_no,content,location) VALUES(?,?,?,?)", [(identifier, n, value, location) for n, (value, location) in enumerate(chunks, 1)])
    if old_path != target:
        old_path.unlink(missing_ok=True)
    index_state = rebuild_index(path)
    return {"document": get_document(identifier, path), "index": index_state}


def delete_document(identifier, path=None):
    get_document(identifier, path)
    invalidate_index(path)
    with db.connect(path) as conn:
        file_path = Path(conn.execute("SELECT file_path FROM knowledge_documents WHERE id=?", (identifier,)).fetchone()[0])
        conn.execute("DELETE FROM knowledge_documents WHERE id=?", (identifier,))
    file_path.unlink(missing_ok=True)
    return {"deleted": identifier, "index": rebuild_index(path)}


def search_knowledge(query, top_k=5, domains=None, path=None):
    search = KnowledgeSearch(query=query, top_k=top_k, domains=domains)
    documents = list_documents(path=path)
    if not documents:
        return []
    if any(row["index_status"] != "indexed" for row in documents):
        raise KnowledgeUnavailable("知识索引尚未就绪，请配置Embedding并重建索引。")
    base, model, _ = embedding_config()
    folder = storage_dir(path)
    try:
        mapping = json.loads((folder / "chunks.json").read_text())
        index = faiss.read_index(str(folder / "index.faiss"))
        if mapping["model"] != model or mapping["base_url"] != base or len(mapping["chunk_ids"]) != index.ntotal:
            raise ValueError()
    except (OSError, RuntimeError, ValueError, KeyError):
        raise KnowledgeUnavailable("索引不可用或Embedding配置已改变，请重建。") from None
    vector = embed_texts([search.query])
    if vector.shape[1] != index.d:
        raise KnowledgeUnavailable("查询向量维度与索引不一致，请重建索引。")
    scores, positions = index.search(vector, index.ntotal)
    with db.connect(path) as conn:
        rows = {row["chunk_id"]: dict(row) for row in conn.execute("SELECT c.id AS chunk_id,c.document_id,c.content,c.location,d.source_id,d.title,d.domains_json,d.source_url,d.source_note FROM knowledge_chunks c JOIN knowledge_documents d ON d.id=c.document_id")}
    hits = []
    for score, position in zip(scores[0], positions[0]):
        if position < 0:
            continue
        row = rows.get(mapping["chunk_ids"][int(position)])
        if row is None:
            continue
        row = dict(row)
        row["domains"] = json.loads(row.pop("domains_json"))
        if search.domains and not set(search.domains).intersection(row["domains"]):
            continue
        row["score"] = float(score)
        hits.append(row)
        if len(hits) == search.top_k:
            break
    return hits
