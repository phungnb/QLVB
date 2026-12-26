"""Dựng ứng dụng FastAPI: ngữ cảnh, bảo vệ, xử lý lỗi, các nhóm route, trang giao diện tĩnh."""
import logging
import os

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from ..errors import QlvbError
from . import security
from .context import AppContext
from .routes import documents, files, folders, operations, pool, state

log = logging.getLogger(__name__)
WEB_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")


def create_app(store, token, ocr_worker=None, inbox=None, allowed_hosts=None):
    app = FastAPI(title="QLVB", docs_url=None, redoc_url=None, openapi_url=None)
    ctx = AppContext(store=store, token=token, ocr=ocr_worker, inbox=inbox, allowed_hosts=allowed_hosts)
    app.state.ctx = ctx
    security.install(app)

    @app.exception_handler(QlvbError)
    async def business_error(request, exc):
        return JSONResponse({"error": str(exc)}, status_code=400)

    @app.exception_handler(ValueError)
    async def value_error(request, exc):
        return JSONResponse({"error": str(exc)}, status_code=400)

    @app.exception_handler(RequestValidationError)
    async def bad_request(request, exc):
        fields = ", ".join(str(e.get("loc", ["?"])[-1]) for e in exc.errors()[:3])
        return JSONResponse({"error": f"Dữ liệu gửi lên không hợp lệ ({fields})"}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        log.exception("Lỗi không mong đợi tại %s", request.url.path)
        return JSONResponse({"error": "Lỗi không mong đợi, chi tiết đã ghi vào nhật ký (logs/qlvb.log)"},
                            status_code=500)

    for r in (state, documents, files, folders, operations, pool):
        app.include_router(r.router)
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app
