"""Run from the project root: python -m uvicorn backend.main:app --reload."""

import sqlite3
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import Body, FastAPI, File, Query, UploadFile
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import ValidationError

from . import db
from .init_data import CsvImportError, csv_template, import_csv


def create_app(path=None):
    selected_path = db.database_path(path)

    @asynccontextmanager
    async def lifespan(app):
        db.init_db(selected_path)
        yield

    app = FastAPI(
        title="大模型驱动的生猪智慧养殖辅助决策系统 V1.0 · 养殖数据层",
        version="1.0",
        description="本阶段提供七类养殖数据CRUD及CSV导入。预置数据为模拟数据，业务截止日2026-08-15。",
        lifespan=lifespan,
    )

    @app.exception_handler(CsvImportError)
    async def csv_error(request, exc):
        return JSONResponse(status_code=422, content={"message": str(exc), "errors": exc.errors})

    @app.exception_handler(ValidationError)
    async def validation_error(request, exc):
        return JSONResponse(status_code=422, content={"detail": exc.errors(include_url=False, include_context=False, include_input=False)})

    @app.exception_handler(ValueError)
    async def value_error(request, exc):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @app.exception_handler(LookupError)
    async def missing_error(request, exc):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @app.exception_handler(sqlite3.IntegrityError)
    async def integrity_error(request, exc):
        message = "数据违反必要约束，请检查字段"
        if "FOREIGN KEY" in str(exc):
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
    return app


app = create_app()
