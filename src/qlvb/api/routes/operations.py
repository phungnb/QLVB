"""Thao tác kho: nạp, tải lên, quét ổ đĩa, đối soát, sao lưu, xuất sổ, inbox, nhật ký thao tác, hoàn tác."""
import datetime
import os
import re
import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, UploadFile

from ...core.shell import open_with_os
from ...errors import QlvbError
from ...services import backup, reconcile
from ..context import AppContext, get_ctx
from ..schemas import (
    AuditExportReq,
    CommitReq,
    ExportReq,
    ImportReq,
    PathReq,
    RelinkReq,
    ResolveReq,
    RestoreReq,
    ScanReq,
    SearchExportReq,
)

router = APIRouter(prefix="/api")
IMPORT_MODES = ("COPY", "MOVE", "LINK")


@router.post("/import")
def do_import(req: ImportReq, ctx: AppContext = Depends(get_ctx)):
    if req.mode not in IMPORT_MODES:
        raise QlvbError("Chế độ nạp không hợp lệ")
    return ctx.import_paths(req.paths, req.mode, req.folder_id)


def safe_upload_name(filename):
    """Tên tệp tải lên do trình duyệt gửi: bỏ đường dẫn, ký tự Windows cấm, dấu cách/chấm ở hai đầu."""
    name = os.path.basename((filename or "").replace("\\", "/"))
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip(" .")
    return name[:150] or "tep_tai_len"


@router.post("/upload")
async def upload(files: List[UploadFile] = File(...), folder_id: Optional[int] = Form(None),
                 ctx: AppContext = Depends(get_ctx)):
    """Dùng khi chạy trong trình duyệt thường (không lấy được đường dẫn thật)."""
    inc = os.path.join(ctx.store.data, "incoming", uuid.uuid4().hex[:8])
    os.makedirs(inc, exist_ok=True)
    paths = []
    for uf in files:
        name = safe_upload_name(uf.filename)
        p = os.path.join(inc, name)
        with open(p, "wb") as out:
            while chunk := await uf.read(1 << 20):
                out.write(chunk)
        paths.append(p)
    return ctx.import_paths(paths, "MOVE", folder_id)


@router.post("/scan/plan")
def scan_plan(req: ScanReq, ctx: AppContext = Depends(get_ctx)):
    def run(progress):
        plan = ctx.store.scan_plan(req.path, req.mode, req.exts)
        plan["items"] = plan["items"][:500]  # chỉ gửi mẫu cho giao diện
        return plan
    return ctx.jobs.start("scan_plan", run)


@router.post("/scan/commit")
def scan_commit(req: CommitReq, ctx: AppContext = Depends(get_ctx)):
    def run(progress):
        r = ctx.store.scan_commit(req.job_id, req.mode, progress)
        ctx.kick_ocr()
        return r
    return ctx.jobs.start("scan_commit", run)


@router.post("/reconcile/run")
def rec_run(ctx: AppContext = Depends(get_ctx)):
    return ctx.jobs.start("reconcile", lambda p: reconcile.run(ctx.store))


@router.get("/reconcile/events")
def rec_events(ctx: AppContext = Depends(get_ctx)):
    return reconcile.list_events(ctx.store)


@router.post("/reconcile/resolve")
def rec_resolve(req: ResolveReq, ctx: AppContext = Depends(get_ctx)):
    reconcile.resolve(ctx.store, req.id, req.action)
    return {"ok": True}


@router.post("/reconcile/relink")
def rec_relink(req: RelinkReq, ctx: AppContext = Depends(get_ctx)):
    reconcile.relink_missing(ctx.store, req.file_id, req.path)
    return {"ok": True}


@router.post("/backup")
def do_backup(ctx: AppContext = Depends(get_ctx)):
    return ctx.jobs.start("backup", lambda p: backup.create_backup(ctx.store))


@router.get("/backups")
def backups(ctx: AppContext = Depends(get_ctx)):
    return {"backups": backup.list_backups(ctx.store), "dir": os.path.join(ctx.store.root, "backups")}


def _backup_path(req_path):
    p = (req_path or "").strip()
    if not p:
        raise QlvbError("Hãy chọn gói sao lưu")
    if not os.path.isabs(p):
        raise QlvbError("Hãy nhập đường dẫn đầy đủ tới gói sao lưu (ví dụ D:\\QLVB_Data\\backups\\QLVB_backup_....zip)")
    return p


@router.post("/backup/verify")
def backup_verify(req: PathReq, ctx: AppContext = Depends(get_ctx)):
    return backup.verify_backup(_backup_path(req.path))


@router.post("/backup/restore")
def backup_restore(req: RestoreReq, ctx: AppContext = Depends(get_ctx)):
    target = (req.target or "").strip()
    if not target:
        raise QlvbError("Hãy nhập thư mục đích để khôi phục (một thư mục mới, chưa có dữ liệu)")
    if not os.path.isabs(target):
        raise QlvbError("Hãy nhập đường dẫn đầy đủ của thư mục đích (ví dụ D:\\QLVB_khoi_phuc)")
    return backup.restore_backup_to(ctx.store, _backup_path(req.path), target)


@router.post("/export")
def export(req: ExportReq, ctx: AppContext = Depends(get_ctx)):
    out_dir = os.path.join(ctx.store.root, "exports")
    os.makedirs(out_dir, exist_ok=True)
    name = "So_van_ban_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".xlsx"
    return backup.export_register(ctx.store, os.path.join(out_dir, name), req.folder_id, req.year, req.flow)


@router.post("/export/search")
def export_search(req: SearchExportReq, ctx: AppContext = Depends(get_ctx)):
    r = ctx.store.list_docs(folder_id=req.folder_id, q=req.q, validity=req.validity or None, flow=req.flow or None,
                            year=req.year, tag=req.tag or None, trash=req.trash, unclassified=req.unclassified,
                            expiring_days=req.expiring, date_from=req.date_from, date_to=req.date_to,
                            doc_type=req.doc_type, issuer=req.issuer, signer=req.signer, ext=req.ext,
                            secrecy=req.secrecy or None,
                            due=req.due or None,
                            limit=backup.SEARCH_EXPORT_LIMIT)
    if r["query_errors"]:
        raise QlvbError(r["query_errors"][0])
    if not r["total"]:
        raise QlvbError("Không có văn bản nào để xuất")
    out_dir = os.path.join(ctx.store.root, "exports")
    os.makedirs(out_dir, exist_ok=True)
    name = "Ket_qua_tim_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".xlsx"
    res = backup.export_register(ctx.store, os.path.join(out_dir, name), ids=[x["id"] for x in r["rows"]],
                                 title="KẾT QUẢ TÌM VĂN BẢN", subtitle=_describe(req, r),
                                 snippets={x["id"]: x for x in r["rows"]} if r["text"] else None)
    res["total"] = r["total"]
    return res


def _describe(req, r):
    parts = [f"Từ khóa: {r['text']}"] if r["text"] else []
    for f in r["filters"]:
        v = f["value"]
        if f["key"] in ("date_from", "date_to") and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
            v = f"{v[8:10]}/{v[5:7]}/{v[0:4]}"
        parts.append(f"{f['label']}: {v}")
    parts.append(f"Xuất lúc {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')}")
    return " · ".join(parts)


@router.post("/reveal_path")
def reveal_path(req: PathReq, ctx: AppContext = Depends(get_ctx)):
    p = os.path.abspath(req.path)
    if os.path.commonpath([p, ctx.store.root]) != ctx.store.root:
        raise QlvbError("Chỉ mở được tệp trong thư mục ứng dụng")
    open_with_os(p, reveal=True)
    return {"ok": True}


@router.post("/inbox/open")
def inbox_open(ctx: AppContext = Depends(get_ctx)):
    p = os.path.join(ctx.store.root, "inbox")
    os.makedirs(p, exist_ok=True)
    open_with_os(p)
    return {"ok": True}


@router.get("/audit")
def audit_list(document_id: Optional[str] = None, action: str = "", date_from: str = "", date_to: str = "",
               q: str = "", limit: int = 200, offset: int = 0, ctx: AppContext = Depends(get_ctx)):
    return ctx.store.audit_list(document_id=document_id, action=action or None, date_from=date_from,
                                date_to=date_to, q=q, limit=limit, offset=offset)


@router.post("/audit/export")
def audit_export(req: AuditExportReq, ctx: AppContext = Depends(get_ctx)):
    out_dir = os.path.join(ctx.store.root, "exports")
    os.makedirs(out_dir, exist_ok=True)
    name = "Nhat_ky_thao_tac_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".xlsx"
    return ctx.store.export_audit_xlsx(os.path.join(out_dir, name), document_id=req.document_id,
                                       action=req.action or None, date_from=req.date_from,
                                       date_to=req.date_to, q=req.q)


@router.get("/undo")
def undo_info(ctx: AppContext = Depends(get_ctx)):
    """Mô tả thao tác gần nhất có thể hoàn tác (undo = null nếu không còn gì)."""
    return {"undo": ctx.store.undo_info()}


@router.post("/undo")
def undo(ctx: AppContext = Depends(get_ctx)):
    r = ctx.store.undo_last()
    return {"ok": True, **r}
