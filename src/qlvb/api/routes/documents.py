"""Văn bản: danh sách, chi tiết, sửa hàng loạt, chuyển, thùng rác, nhãn, quan hệ, phiên bản."""
from typing import Optional

from fastapi import APIRouter, Depends

from ..context import AppContext, get_ctx
from ..schemas import Ids, MoveReq, Patch, PathReq, RelReq, TagReq

router = APIRouter(prefix="/api")


@router.get("/docs")
def docs(folder_id: Optional[int] = None, q: str = "", sort: str = "new", validity: Optional[str] = None,
         flow: Optional[str] = None, year: Optional[int] = None, tag: Optional[str] = None, trash: bool = False,
         unclassified: bool = False, state: Optional[str] = None, offset: int = 0, limit: int = 200,
         expiring: Optional[int] = None, date_from: str = "", date_to: str = "", doc_type: str = "",
         issuer: str = "", signer: str = "", ext: str = "", secrecy: str = "", due: str = "",
         ctx: AppContext = Depends(get_ctx)):
    return ctx.store.list_docs(folder_id=folder_id, q=q, sort=sort, validity=validity or None, flow=flow or None,
                               expiring_days=expiring, year=year, tag=tag or None, trash=trash,
                               unclassified=unclassified, state=state or None,
                               date_from=date_from, date_to=date_to, doc_type=doc_type, issuer=issuer,
                               signer=signer, ext=ext, secrecy=secrecy or None, due=due or None,
                               offset=max(offset, 0), limit=max(1, min(limit, 1000)))


@router.get("/docs/{doc_id}/hits")
def hits(doc_id: int, q: str = "", ctx: AppContext = Depends(get_ctx)):
    """Mọi vị trí từ khóa trong tệp của văn bản (kèm số trang PDF) để nhảy thẳng tới chỗ cần đọc."""
    return ctx.store.hits(doc_id, q)


@router.get("/docs/{doc_id}")
def doc(doc_id: int, ctx: AppContext = Depends(get_ctx)):
    return ctx.store.doc_detail(doc_id)


@router.get("/docs/{doc_id}/suggest")
def suggest(doc_id: int, ctx: AppContext = Depends(get_ctx)):
    return ctx.store.suggest_folders(doc_id)


@router.patch("/docs")
def patch(req: Patch, ctx: AppContext = Depends(get_ctx)):
    ctx.store.update_docs(req.ids, req.fields)
    return {"ok": True}


@router.post("/docs/done")
def done(req: Ids, ctx: AppContext = Depends(get_ctx)):
    return ctx.store.mark_done(req.ids)


@router.post("/docs/move")
def move(req: MoveReq, ctx: AppContext = Depends(get_ctx)):
    ctx.store.move_docs(req.ids, req.folder_id, req.save_rule)
    return {"ok": True}


@router.post("/docs/trash")
def trash(req: Ids, ctx: AppContext = Depends(get_ctx)):
    ctx.store.trash_docs(req.ids)
    return {"ok": True}


@router.post("/docs/restore")
def restore(req: Ids, ctx: AppContext = Depends(get_ctx)):
    ctx.store.restore_docs(req.ids)
    return {"ok": True}


@router.post("/docs/purge")
def purge(req: Ids, ctx: AppContext = Depends(get_ctx)):
    return {"purged": ctx.store.purge_trash(ids=req.ids)}


@router.post("/docs/tags")
def tags(req: TagReq, ctx: AppContext = Depends(get_ctx)):
    ctx.store.set_tags(req.ids, req.add, req.remove)
    return {"ok": True}


@router.post("/relations")
def rel(req: RelReq, ctx: AppContext = Depends(get_ctx)):
    ctx.store.add_relation(req.from_doc, req.to_doc, req.kind)
    return {"ok": True}


@router.delete("/relations/{rid}")
def rel_del(rid: int, ctx: AppContext = Depends(get_ctx)):
    ctx.store.delete_relation(rid)
    return {"ok": True}


@router.post("/docs/{doc_id}/version")
def version(doc_id: int, req: PathReq, ctx: AppContext = Depends(get_ctx)):
    fid = ctx.store.add_version(doc_id, req.path)
    ctx.kick_ocr()
    return {"file_id": fid}


@router.post("/docs/{doc_id}/current/{file_id}")
def current(doc_id: int, file_id: int, ctx: AppContext = Depends(get_ctx)):
    ctx.store.set_current_version(doc_id, file_id)
    return {"ok": True}
