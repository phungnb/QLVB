"""Bể chứa tự phân loại: bộ từ khóa sửa được, xem trước cả loạt, lưu tất cả, hoàn tác đợt."""
from fastapi import APIRouter, Depends

from ..context import AppContext, get_ctx
from ..schemas import PoolPlanReq, PoolSaveReq, PoolUndoReq

router = APIRouter(prefix="/api")


@router.get("/pool/settings")
def pool_settings(ctx: AppContext = Depends(get_ctx)):
    return ctx.store.pool_settings()


@router.put("/pool/settings")
def pool_settings_save(req: dict, ctx: AppContext = Depends(get_ctx)):
    return ctx.store.set_pool_settings(req)


@router.post("/pool/plan")
def pool_plan(req: PoolPlanReq, ctx: AppContext = Depends(get_ctx)):
    return ctx.store.pool_plan(req.paths)


@router.post("/pool/save-all")
def pool_save_all(req: PoolSaveReq, ctx: AppContext = Depends(get_ctx)):
    r = ctx.store.pool_save_all([it.model_dump() for it in req.items])
    ctx.kick_ocr()
    return r


@router.post("/pool/undo")
def pool_undo(req: PoolUndoReq, ctx: AppContext = Depends(get_ctx)):
    return ctx.store.pool_undo(req.doc_ids)
