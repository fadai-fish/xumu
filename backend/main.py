"""Run from the project root: python -m uvicorn backend.main:app --reload."""

import sqlite3
import asyncio
import logging
from threading import Thread, Event
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Body, Depends, FastAPI, File, Form, Query, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from pydantic import ValidationError

from . import db, guard, knowledge, standards, tasks, speech, sessions
from .init_data import CsvImportError, csv_template, import_csv
from .schemas import Domain, KnowledgeSearch, ReferenceStandard, StandardQuery, DecisionCreate, DecisionReply, SessionCreate, SessionRename


def create_app(path=None):
    selected_path = db.database_path(path)

    @asynccontextmanager
    async def lifespan(app):
        # One server per SQLite file. Recovery runs here only, never in init_db.
        with sessions.server_lock(selected_path):
            db.init_db(selected_path)
            app.state.task_recovery = sessions.recover_interrupted(selected_path)
            if app.state.task_recovery["preserved_unconfirmed_or_live"]:
                logging.getLogger(__name__).warning("保留%d条仍存活或无法确认进程归属的running任务，未自动标记失败",
                    len(app.state.task_recovery["preserved_unconfirmed_or_live"]))
            yield

    app = FastAPI(
        title="大模型驱动的生猪养殖数字人交互式辅助决策系统 V1.0",
        version="1.0",
        description="养殖数据、畜牧知识、专业标准及智能决策任务管理，支持数字人文字与语音交互及实际任务状态展示。预置养殖数据为模拟数据，业务截止日2026-08-15。",
        lifespan=lifespan,
        dependencies=[Depends(guard.check_access)],
    )

    @app.exception_handler(speech.SpeechError)
    async def speech_error(request, exc):
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.get("/api/speech/config", tags=["语音输入"])
    def speech_config():
        # Public capabilities only; never include service URLs or credentials.
        return speech.capabilities()

    @app.post("/api/speech/transcribe", tags=["语音输入"])
    async def speech_transcribe(file: UploadFile = File(...)):
        try:
            data = await file.read(speech.MAX_BYTES + 1)
            return await speech.transcribe(data, file.filename, file.content_type)
        finally:
            await file.close()

    @app.get("/api/speech/tts/config", tags=["语音播报"])
    def speech_tts_config():
        return speech.tts_capabilities()

    @app.post("/api/speech/synthesize", tags=["语音播报"], response_class=Response,
              responses={200: {"content": {"audio/mpeg": {}}}})
    async def speech_synthesize(payload: dict = Body(...)):
        audio = await speech.synthesize(payload.get("text"))
        return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})

    @app.exception_handler(CsvImportError)
    async def csv_error(request, exc):
        return JSONResponse(status_code=422, content={"message": str(exc), "errors": exc.errors})

    @app.exception_handler(knowledge.KnowledgeUnavailable)
    async def knowledge_error(request, exc):
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.exception_handler(ValidationError)
    async def validation_error(request, exc):
        return JSONResponse(status_code=422, content={"detail": exc.errors(include_url=False, include_context=False, include_input=False)})

    @app.exception_handler(sessions.SessionConflict)
    async def session_conflict(request, exc):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @app.exception_handler(ValueError)
    async def value_error(request, exc):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(LookupError)
    async def missing_error(request, exc):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(sqlite3.IntegrityError)
    async def integrity_error(request, exc):
        message = "数据违反必要约束，请检查字段"
        if "猪群历史周期不能重叠" in str(exc):
            message = "同一猪群的历史周期不能重叠（开始和结束日期均包含在内）"
        elif "FOREIGN KEY" in str(exc):
            message = "存在关联档案或养殖记录，不能删除被引用的对象；请先处理关联数据"
        elif "UNIQUE" in str(exc):
            message = "主键或业务唯一键重复，未覆盖已有记录"
        return JSONResponse(status_code=409, content={"detail": message})

    @app.get("/", include_in_schema=False)
    def root():
        return RedirectResponse("/docs")

    @app.get("/api/health", tags=["运行信息"])
    def health():
        with db.connect(selected_path) as conn:
            counts = {table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in db.TABLES}
        return {"status": "ok", "data_label": "预置养殖数据为模拟数据", "business_date": db.DEMO_DATE, "timezone": "Asia/Shanghai", "counts": counts}

    @app.get("/api/pig_batches/{batch_id}/house", tags=["关联查询"])
    def batch_house(batch_id: str, start: str | None = None, end: str | None = None):
        return db.get_batch_house(batch_id, start, end, selected_path)

    def add_business_routes(table):
        model = db.TABLES[table]["model"]
        prefix = f"/api/{table}"

        def listing(q: str | None = None, object_id: str | None = None,
                    start: str | None = None, end: str | None = None,
                    order: Literal["asc", "desc"] = "asc",
                    pig_ids: list[str] | None = Query(None),
                    parity_min: int | None = Query(None, ge=1), parity_max: int | None = Query(None, ge=1)):
            rows = db.list_rows(table, q=q, object_id=object_id, start=start, end=end, order=order,
                                pig_ids=pig_ids, parity_min=parity_min, parity_max=parity_max, path=selected_path)
            return {"items": rows, "total": len(rows)}

        def template():
            return Response(csv_template(table), media_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{table}.csv"'})

        async def upload(file: UploadFile = File(...)):
            return import_csv(table, await file.read(), selected_path)

        def detail(identifier: str):
            return db.get_row(table, identifier, selected_path)

        def create(payload: model):
            return db.create_row(table, payload.model_dump(), selected_path)

        def replace(identifier: str, payload: model):
            return db.update_row(table, identifier, payload.model_dump(), selected_path, replace=True)

        def patch(identifier: str, changes: dict = Body(..., description="仅提供需要修改的字段；编号不可修改")):
            return db.update_row(table, identifier, changes, selected_path)

        def delete(identifier: str):
            db.delete_row(table, identifier, selected_path)
            return Response(status_code=204)

        routes = [("", listing, "GET", 200), ("/template", template, "GET", 200),
                  ("/import", upload, "POST", 200), ("", create, "POST", 201),
                  ("/{identifier}", detail, "GET", 200), ("/{identifier}", replace, "PUT", 200),
                  ("/{identifier}", patch, "PATCH", 200), ("/{identifier}", delete, "DELETE", 204)]
        for suffix, endpoint, method, status in routes:
            app.add_api_route(prefix + suffix, endpoint, methods=[method], status_code=status,
                              tags=[table], name=f"{table}_{endpoint.__name__}")

    for table in db.TABLES:
        add_business_routes(table)

    @app.get("/api/knowledge/documents", tags=["知识文档"])
    def documents(domain: Domain | None = None, q: str | None = None):
        items = knowledge.list_documents(domain, q, selected_path)
        return {"items": items, "total": len(items)}

    @app.post("/api/knowledge/documents", tags=["知识文档"], status_code=201)
    async def upload_document(file: UploadFile = File(...), title: str | None = Form(None),
                              domains: str | None = Form(None, description="逗号分隔：nutrition,environment,breeding,production；有资料元信息时可不填"),
                              source_id: str | None = Form(None), source_url: str | None = Form(None),
                              source_note: str | None = Form(None)):
        metadata = {key: value for key, value in {"title": title, "source_id": source_id, "source_url": source_url, "source_note": source_note}.items() if value is not None}
        if domains is not None:
            metadata["domains"] = [domain.strip() for domain in domains.split(",") if domain.strip()]
        return knowledge.add_document(file.filename or "document", await file.read(), metadata, selected_path)

    @app.get("/api/knowledge/documents/{identifier}", tags=["知识文档"])
    def document_detail(identifier: str):
        return knowledge.get_document(identifier, selected_path)

    @app.get("/api/knowledge/documents/{identifier}/chunks", tags=["知识文档"])
    def document_chunks(identifier: str):
        return knowledge.get_document(identifier, selected_path)["chunks"]

    @app.patch("/api/knowledge/documents/{identifier}", tags=["知识文档"])
    def edit_document(identifier: str, changes: dict = Body(..., description="可修改title、domains（数组）、source_id、source_url、source_note")):
        return knowledge.update_document(identifier, changes, selected_path)

    @app.put("/api/knowledge/documents/{identifier}/content", tags=["知识文档"])
    async def replace_document(identifier: str, file: UploadFile = File(...)):
        return knowledge.replace_document(identifier, file.filename or "document", await file.read(), selected_path)

    @app.delete("/api/knowledge/documents/{identifier}", tags=["知识文档"])
    def delete_document(identifier: str):
        return knowledge.delete_document(identifier, selected_path)

    @app.post("/api/knowledge/rebuild", tags=["知识检索"])
    def rebuild_knowledge():
        result = knowledge.rebuild_index(selected_path)
        return JSONResponse(status_code=200 if result["status"] in ("indexed", "empty") else 503, content=result)

    @app.post("/api/knowledge/search", tags=["知识检索"])
    def search_knowledge(payload: KnowledgeSearch):
        items = knowledge.search_knowledge(**payload.model_dump(), path=selected_path)
        return {"items": items, "total": len(items)}

    @app.get("/api/reference_standards", tags=["专业参考标准"])
    def reference_list(domain: Domain | None = None, metric: str | None = None, status: Literal["active", "inactive"] | None = None):
        items = standards.list_standards(domain, metric, status, selected_path)
        return {"items": items, "total": len(items), "note": standards.GUIDANCE_NOTE}

    @app.post("/api/reference_standards", tags=["专业参考标准"], status_code=201)
    def reference_create(payload: ReferenceStandard):
        return standards.create_standard(payload.model_dump(), selected_path)

    @app.get("/api/reference_standards/template", tags=["专业参考标准"])
    def reference_template():
        return Response(standards.csv_template(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="reference_standards.csv"'})

    @app.post("/api/reference_standards/import", tags=["专业参考标准"])
    async def reference_import(file: UploadFile = File(...)):
        return standards.import_standards(await file.read(), selected_path)

    @app.post("/api/reference_standards/match", tags=["专业参考标准"])
    def reference_match(payload: StandardQuery):
        return standards.query_reference_standards(**payload.model_dump(), path=selected_path)

    @app.get("/api/reference_standards/{identifier}", tags=["专业参考标准"])
    def reference_detail(identifier: str):
        return standards.get_standard(identifier, selected_path)

    @app.patch("/api/reference_standards/{identifier}", tags=["专业参考标准"])
    def reference_edit(identifier: str, changes: dict = Body(...)):
        return standards.update_standard(identifier, changes, selected_path)

    @app.delete("/api/reference_standards/{identifier}", tags=["专业参考标准"], status_code=204)
    def reference_delete(identifier: str):
        standards.delete_standard(identifier, selected_path)
        return Response(status_code=204)

    def decision_stream(payload, task_id=None, session_id=None):
        # One request-local channel, not a task scheduler. A disconnected browser does not
        # repeat execution; the worker finishes and saves through the existing tasks module.
        async def events():
            queue = asyncio.Queue()
            loop = asyncio.get_running_loop()
            disconnected = Event()

            def emit(event, data):
                if not disconnected.is_set():
                    encoded = tasks._json(data)
                    try:
                        loop.call_soon_threadsafe(queue.put_nowait, (event, encoded))
                    except RuntimeError:
                        pass  # Application shutdown; no browser remains to receive events.

            def work():
                try:
                    options = dict(path=selected_path, stream=True,
                                   on_started=lambda task: emit("task_started", task),
                                   on_round=lambda record: emit("round", record),
                                   on_tool_started=lambda record: emit("tool_started", record),
                                   on_answer_delta=lambda record: emit("answer_delta", record),
                                   on_answer_reset=lambda record: emit("answer_reset", record),
                                   on_tool=lambda record: emit("tool", tasks.public_tool_record(record)))
                    result = (tasks.reply_task(task_id, payload, **options) if task_id
                              else tasks.create_task(payload, session_id=session_id, **options))
                    emit(result["status"], result)  # task_detail after final SQLite save
                except Exception as exc:
                    from .agent import _error_message
                    emit("failed", {"error": _error_message(exc)})
                finally:
                    emit("end", None)

            Thread(target=work, daemon=True, name="decision-request").start()
            try:
                while True:
                    event, data = await queue.get()
                    if event == "end":
                        break
                    yield f"event: {event}\ndata: {data}\n\n"
            finally:
                disconnected.set()

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    @app.post("/api/decision/sessions", tags=["决策会话"], status_code=201)
    def session_create(payload: SessionCreate = Body(default=SessionCreate())):
        return sessions.create_session(payload.model_dump(exclude_unset=True), selected_path)

    @app.get("/api/decision/sessions", tags=["决策会话"])
    def session_list(q: str | None = None, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
        return sessions.list_sessions(q, limit, offset, selected_path)

    @app.get("/api/decision/sessions/{session_id}", tags=["决策会话"])
    def session_detail(session_id: str):
        return sessions.session_detail(session_id, selected_path)

    @app.patch("/api/decision/sessions/{session_id}", tags=["决策会话"])
    def session_rename(session_id: str, payload: SessionRename):
        return sessions.rename_session(session_id, payload.model_dump(), selected_path)

    @app.delete("/api/decision/sessions/{session_id}", tags=["决策会话"], status_code=204)
    def session_delete(session_id: str):
        sessions.delete_session(session_id, selected_path)
        return Response(status_code=204)

    @app.post("/api/decision/sessions/{session_id}/tasks", tags=["决策会话"], status_code=201)
    def session_task_create(session_id: str, payload: DecisionCreate):
        return sessions.create_task(session_id, payload.model_dump(exclude_unset=True), path=selected_path)

    @app.post("/api/decision/sessions/{session_id}/tasks/stream", tags=["决策会话"])
    def session_task_stream(session_id: str, payload: DecisionCreate):
        return decision_stream(payload.model_dump(exclude_unset=True), session_id=session_id)

    @app.post("/api/decision/tasks/stream", tags=["智能决策"])
    def decision_create_stream(payload: DecisionCreate):
        return decision_stream(payload.model_dump(exclude_unset=True))

    @app.post("/api/decision/tasks/{task_id}/reply/stream", tags=["智能决策"])
    def decision_reply_stream(task_id: str, payload: DecisionReply):
        return decision_stream(payload.model_dump(exclude_unset=True), task_id)

    @app.post("/api/decision/tasks", tags=["智能决策"], status_code=201)
    def decision_create(payload: DecisionCreate):
        return tasks.create_task(payload.model_dump(exclude_unset=True), path=selected_path)

    @app.post("/api/decision/tasks/{task_id}/reply", tags=["智能决策"])
    def decision_reply(task_id: str, payload: DecisionReply):
        return tasks.reply_task(task_id, payload.model_dump(exclude_unset=True), path=selected_path)

    @app.get("/api/decision/tasks", tags=["智能决策"])
    def decision_list(status: Literal["running", "waiting_input", "completed", "failed"] | None = None,
                      q: str | None = None, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
        return tasks.list_tasks(status, q, limit, offset, selected_path)

    @app.get("/api/decision/tasks/{task_id}", tags=["智能决策"])
    def decision_detail(task_id: str):
        return tasks.task_detail(task_id, selected_path)

    async def with_attachments(payload, files, model):
        data = model.model_validate_json(payload).model_dump(exclude_unset=True)
        attachments = data.setdefault("attachments", [])
        for file in files:
            content = await file.read(200001)
            if len(content) > 200000:
                raise ValueError("临时附件须不超过200KB")
            try:
                text = content.decode("utf-8-sig")
            except UnicodeDecodeError:
                raise ValueError("临时附件须使用UTF-8编码") from None
            attachments.append({"filename": file.filename or "attachment.txt", "content": text})
        return model.model_validate(data).model_dump(exclude_unset=True)

    @app.post("/api/decision/tasks/upload", tags=["智能决策"], status_code=201)
    async def decision_upload(payload: str = Form(..., description='DecisionCreate的JSON，如 {"question":"分析附件中的营养数据"}'),
                              files: list[UploadFile] = File(...)):
        data = await with_attachments(payload, files, DecisionCreate)
        return await run_in_threadpool(tasks.create_task, data, path=selected_path)

    @app.post("/api/decision/tasks/{task_id}/reply/upload", tags=["智能决策"])
    async def decision_reply_upload(task_id: str, payload: str = Form(..., description='DecisionReply的JSON，如 {"answer":"补充数据见附件"}'),
                                    files: list[UploadFile] = File(...)):
        data = await with_attachments(payload, files, DecisionReply)
        return await run_in_threadpool(tasks.reply_task, task_id, data, path=selected_path)

    return app


app = create_app()
