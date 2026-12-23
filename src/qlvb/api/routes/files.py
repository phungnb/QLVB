"""Tệp: xem trước (no-store), nội dung chữ, mở bằng Office, hiện trong Explorer, chạy lại OCR."""
import os

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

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


@router.post("/files/{file_id}/open")
def open_file(file_id: int, ctx: AppContext = Depends(get_ctx)):
    f = file_row(ctx, file_id)
    p = ctx.store.abs_path(f)
    if not os.path.isfile(p):
        raise QlvbError("Tệp không còn trên đĩa")
    open_with_os(p)
    with ctx.store.lock, ctx.store.tx():
        ctx.store.audit("OPEN_EXTERNAL", f["document_id"], path=p)
    return {"ok": True}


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
