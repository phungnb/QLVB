"""Tệp: xem trước (no-store), nội dung chữ, mở bằng Office, hiện trong Explorer, chạy lại OCR."""
import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ...core.shell import open_with_os
from ...errors import QlvbError
from ..context import AppContext, get_ctx
from ..security import NO_STORE

router = APIRouter(prefix="/api")

MEDIA = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".gif": "image/gif", ".bmp": "image/bmp", ".tif": "image/tiff", ".tiff": "image/tiff",
         ".txt": "text/plain; charset=utf-8"}


def file_row(ctx, file_id):
    with ctx.store.lock:
        f = ctx.store.q1("SELECT * FROM files WHERE id=?", (file_id,))
    if not f:
        raise HTTPException(404)
    return f


@router.get("/files/{file_id}/raw")
def raw(file_id: int, ctx: AppContext = Depends(get_ctx)):
    f = file_row(ctx, file_id)
    p = ctx.store.abs_path(f)
    if not os.path.isfile(p):
        raise HTTPException(404, "Tệp không còn trên đĩa")
    return FileResponse(p, media_type=MEDIA.get(f["ext"], "application/octet-stream"),
                        headers={**NO_STORE, "Content-Disposition": "inline"})


@router.get("/files/{file_id}/text")
def text(file_id: int, ctx: AppContext = Depends(get_ctx)):
    file_row(ctx, file_id)
    with ctx.store.lock:
        return {"text": ctx.store.file_text(file_id)[:200000]}


class OpenReq(BaseModel):
    page: Optional[int] = Field(None, ge=1, le=100000)
    term: str = Field("", max_length=200)


@router.post("/files/{file_id}/open")
def open_file(file_id: int, req: Optional[OpenReq] = None, ctx: AppContext = Depends(get_ctx)):
    """Mở bằng phần mềm có sẵn trên máy (trình duyệt, Adobe, Word...). PDF kèm page: mở đúng trang nếu phần mềm hỗ trợ."""
    req = req or OpenReq()
    f = file_row(ctx, file_id)
    p = ctx.store.abs_path(f)
    if not os.path.isfile(p):
        raise QlvbError("Tệp không còn trên đĩa")
    r = open_with_os(p, page=req.page, term=req.term)
    with ctx.store.lock, ctx.store.tx():
        ctx.store.audit("OPEN_EXTERNAL", f["document_id"], path=p)
    return {"ok": True, **(r or {})}


@router.post("/files/{file_id}/reveal")
def reveal(file_id: int, ctx: AppContext = Depends(get_ctx)):
    open_with_os(ctx.store.abs_path(file_row(ctx, file_id)), reveal=True)
    return {"ok": True}


@router.post("/files/{file_id}/ocr")
def re_ocr(file_id: int, ctx: AppContext = Depends(get_ctx)):
    file_row(ctx, file_id)
    with ctx.store.lock, ctx.store.tx():
        ctx.store.db.execute("UPDATE files SET ocr_status='PENDING', ocr_progress='' WHERE id=?", (file_id,))
    ctx.kick_ocr()
    return {"ok": True}
