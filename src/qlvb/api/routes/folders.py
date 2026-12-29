"""Thư mục và quy tắc tự xếp thư mục."""
from fastapi import APIRouter, Depends

from ..context import AppContext, get_ctx
from ..schemas import FolderReq, FolderTemplateReq, FolderTreeReq, RuleReq, SecrecyReq

router = APIRouter(prefix="/api")


@router.post("/folders")
def folder_new(req: FolderReq, ctx: AppContext = Depends(get_ctx)):
    return {"id": ctx.store.create_folder(req.name, req.parent_id)}


@router.patch("/folders/{fid}")
def folder_rename(fid: int, req: FolderReq, ctx: AppContext = Depends(get_ctx)):
    ctx.store.rename_folder(fid, req.name)
    return {"ok": True}


@router.patch("/folders/{fid}/secrecy")
def folder_secrecy(fid: int, req: SecrecyReq, ctx: AppContext = Depends(get_ctx)):
    ctx.store.set_folder_secrecy(fid, req.secrecy)
    return {"ok": True}


@router.delete("/folders/{fid}")
def folder_del(fid: int, ctx: AppContext = Depends(get_ctx)):
    ctx.store.delete_folder(fid)
    return {"ok": True}


@router.get("/folder-template")
def folder_template(ctx: AppContext = Depends(get_ctx)):
    return {"lines": ctx.store.get_folder_template()}


@router.put("/folder-template")
def folder_template_save(req: FolderTemplateReq, ctx: AppContext = Depends(get_ctx)):
    return {"lines": ctx.store.set_folder_template(req.lines if req.lines is not None else req.template)}


@router.post("/folders/tree")
def folder_tree(req: FolderTreeReq, ctx: AppContext = Depends(get_ctx)):
    return ctx.store.create_folder_tree(req.year)


@router.post("/rules")
def rule_new(req: RuleReq, ctx: AppContext = Depends(get_ctx)):
    return {"id": ctx.store.add_rule(req.folder_id, req.kind, req.pattern)}


@router.delete("/rules/{rid}")
def rule_del(rid: int, ctx: AppContext = Depends(get_ctx)):
    ctx.store.delete_rule(rid)
    return {"ok": True}
