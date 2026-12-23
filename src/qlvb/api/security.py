"""Bảo vệ API cục bộ: chỉ 127.0.0.1, token phiên, kiểm Host (chặn DNS rebinding), không cache phản hồi."""
import secrets

from fastapi import Request
from fastapi.responses import PlainTextResponse

NO_STORE = {"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"}


def install(app):
    @app.middleware("http")
    async def guard(request: Request, call_next):
        ctx = request.app.state.ctx
        host = request.headers.get("host", "")
        if ctx.allowed_hosts and host not in ctx.allowed_hosts:
            return PlainTextResponse("Host không hợp lệ", status_code=403)
        if request.url.path.startswith("/api/"):
            t = request.headers.get("x-qlvb-token") or request.query_params.get("t")
            if not t or not secrets.compare_digest(t, ctx.token):
                return PlainTextResponse("Thiếu hoặc sai token", status_code=401)
        resp = await call_next(request)
        if request.url.path.startswith("/api/"):
            for k, v in NO_STORE.items():
                resp.headers[k] = v
        return resp
