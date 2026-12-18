"""API cục bộ. Chỉ nghe 127.0.0.1; mọi /api/* cần token phiên (header X-QLVB-Token hoặc ?t= cho tệp xem trước);
kiểm Host để chặn DNS rebinding. Tệp xem trước trả Cache-Control: no-store (PoC: WebView2 không lưu bản sao)."""
import datetime, glob, os, secrets, subprocess, sys, threading, time, traceback, uuid
from typing import List, Optional

from fastapi import FastAPI, HTTPException, Request, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import backup, reconcile
from .store import FLOWS, RELATIONS, RULE_KINDS, VALIDITY, QlvbError, Store

WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")
NO_STORE = {"Cache-Control": "no-store, max-age=0", "Pragma": "no-cache"}


class Jobs:
    """Tác vụ nền (nạp nhiều tệp, quét, sao lưu, đối soát) có tiến độ để giao diện hỏi định kỳ."""
    def __init__(self):
        self.jobs, self.lock = {}, threading.Lock()

    def start(self, kind, fn):
        jid = uuid.uuid4().hex[:10]
        job = {"id": jid, "kind": kind, "status": "RUNNING", "done": 0, "total": 0, "result": None, "error": None,
               "started": time.time()}
        with self.lock:
            self.jobs[jid] = job

        def progress(d, t):
            job["done"], job["total"] = d, t

        def run():
            try:
                job["result"] = fn(progress)
                job["status"] = "DONE"
            except Exception as e:
                job["status"], job["error"] = "FAILED", str(e)
                traceback.print_exc()
        threading.Thread(target=run, daemon=True).start()
        return job

    def active(self):
        now = time.time()
        with self.lock:
            for k in [k for k, j in self.jobs.items() if j["status"] != "RUNNING" and now - j["started"] > 600]:
                del self.jobs[k]
            return list(self.jobs.values())


class Ids(BaseModel):
    ids: List[int]

class Patch(BaseModel):
    ids: List[int]
    fields: dict

class MoveReq(BaseModel):
    ids: List[int]
    folder_id: int
    save_rule: Optional[dict] = None

class TagReq(BaseModel):
    ids: List[int]
    add: List[str] = []
    remove: List[str] = []

class RelReq(BaseModel):
    from_doc: int
    to_doc: int
    kind: str

class FolderReq(BaseModel):
    name: str
    parent_id: Optional[int] = None

class RuleReq(BaseModel):
    folder_id: int
    kind: str
    pattern: str

class ImportReq(BaseModel):
    paths: List[str]
    mode: str = "COPY"
    folder_id: Optional[int] = None

class ScanReq(BaseModel):
    path: str
    mode: str = "COPY"
    exts: List[str] = []

class CommitReq(BaseModel):
    job_id: int
    mode: Optional[str] = None

class PathReq(BaseModel):
    path: str

class ResolveReq(BaseModel):
    id: int
    action: str

class RelinkReq(BaseModel):
    file_id: int
    path: str

class ExportReq(BaseModel):
    folder_id: Optional[int] = None
    year: Optional[int] = None
    flow: Optional[str] = None


def open_with_os(path, reveal=False):
    if sys.platform == "win32":
        if reveal:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            os.startfile(path)  # noqa
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R" if reveal else "", path] if reveal else ["open", path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path) if reveal else path])


def create_app(store: Store, token: str, ocr_worker=None, allowed_hosts=None):
    app = FastAPI(title="QLVB", docs_url=None, redoc_url=None, openapi_url=None)
    jobs = Jobs()
    app.state.store, app.state.jobs, app.state.token = store, jobs, token
    allowed_hosts = allowed_hosts  # set sau khi biết cổng

    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = request.headers.get("host", "")
        hosts = app.state.allowed_hosts if hasattr(app.state, "allowed_hosts") else None
        if hosts and host not in hosts:
            return PlainTextResponse("Host không hợp lệ", status_code=403)
        if request.url.path.startswith("/api/"):
            t = request.headers.get("x-qlvb-token") or request.query_params.get("t")
            if not t or not secrets.compare_digest(t, token):
                return PlainTextResponse("Thiếu hoặc sai token", status_code=401)
        resp = await call_next(request)
        if request.url.path.startswith("/api/"):
            for k, v in NO_STORE.items():
                resp.headers[k] = v
        return resp

    @app.exception_handler(QlvbError)
    async def qerr(request, exc):
        return JSONResponse({"error": str(exc)}, status_code=400)

    @app.exception_handler(ValueError)
    async def verr(request, exc):
        return JSONResponse({"error": str(exc)}, status_code=400)

    def kick_ocr():
        if ocr_worker:
            ocr_worker.wake.set()

    # ---------------------------------------------------------------- trạng thái
    @app.get("/api/state")
    def state():
        st = store.stats()
        return {"stats": st, "folders": store.list_folders(), "tags": store.list_tags(), "rules": store.list_rules(),
                "pool_id": store.pool_id, "jobs": jobs.active(), "root": store.root,
                "ocr_engine": bool(ocr_worker and ocr_worker.exe),
                "enums": {"validity": VALIDITY, "flow": FLOWS, "relations": RELATIONS, "rule_kinds": RULE_KINDS},
                "inbox": {"path": os.path.join(store.root, "inbox"),
                          "stats": getattr(getattr(app.state, "inbox", None), "last", None)},
                "last_reconcile": (store.q1("SELECT value FROM meta WHERE key='last_reconcile'") or {}).get("value")}

    @app.get("/api/jobs/{jid}")
    def job(jid: str):
        for j in jobs.active():
            if j["id"] == jid:
                return j
        raise HTTPException(404)

    # ---------------------------------------------------------------- văn bản
    @app.get("/api/docs")
    def docs(folder_id: Optional[int] = None, q: str = "", sort: str = "new", validity: Optional[str] = None,
             flow: Optional[str] = None, year: Optional[int] = None, tag: Optional[str] = None, trash: bool = False,
             unclassified: bool = False, state: Optional[str] = None, offset: int = 0, limit: int = 200,
             expiring: Optional[int] = None):
        return store.list_docs(folder_id=folder_id, q=q, sort=sort, validity=validity or None, flow=flow or None,
                               expiring_days=expiring,
                               year=year, tag=tag or None, trash=trash, unclassified=unclassified, state=state or None,
                               offset=offset, limit=min(limit, 1000))

    @app.get("/api/docs/{doc_id}")
    def doc(doc_id: int):
        return store.doc_detail(doc_id)

    @app.get("/api/docs/{doc_id}/suggest")
    def suggest(doc_id: int):
        return store.suggest_folders(doc_id)

    @app.post("/api/inbox/open")
    def inbox_open():
        p = os.path.join(store.root, "inbox"); os.makedirs(p, exist_ok=True)
        open_with_os(p); return {"ok": True}

    @app.patch("/api/docs")
    def patch(req: Patch):
        store.update_docs(req.ids, req.fields)
        return {"ok": True}

    @app.post("/api/docs/move")
    def move(req: MoveReq):
        store.move_docs(req.ids, req.folder_id, req.save_rule)
        return {"ok": True}

    @app.post("/api/docs/trash")
    def trash(req: Ids):
        store.trash_docs(req.ids); return {"ok": True}

    @app.post("/api/docs/restore")
    def restore(req: Ids):
        store.restore_docs(req.ids); return {"ok": True}

    @app.post("/api/docs/purge")
    def purge(req: Ids):
        return {"purged": store.purge_trash(ids=req.ids)}

    @app.post("/api/docs/tags")
    def tags(req: TagReq):
        store.set_tags(req.ids, req.add, req.remove); return {"ok": True}

    @app.post("/api/relations")
    def rel(req: RelReq):
        store.add_relation(req.from_doc, req.to_doc, req.kind); return {"ok": True}

    @app.delete("/api/relations/{rid}")
    def rel_del(rid: int):
        store.delete_relation(rid); return {"ok": True}

    @app.post("/api/docs/{doc_id}/version")
    def version(doc_id: int, req: PathReq):
        fid = store.add_version(doc_id, req.path); kick_ocr(); return {"file_id": fid}

    @app.post("/api/docs/{doc_id}/current/{file_id}")
    def current(doc_id: int, file_id: int):
        store.set_current_version(doc_id, file_id); return {"ok": True}

    @app.post("/api/files/{file_id}/ocr")
    def re_ocr(file_id: int):
        with store.lock, store.tx():
            store.db.execute("UPDATE files SET ocr_status='PENDING', ocr_progress='' WHERE id=?", (file_id,))
        kick_ocr(); return {"ok": True}

    # ---------------------------------------------------------------- tệp
    def file_row(file_id):
        with store.lock:
            f = store.q1("SELECT * FROM files WHERE id=?", (file_id,))
        if not f:
            raise HTTPException(404)
        return f

    @app.get("/api/files/{file_id}/raw")
    def raw(file_id: int):
        f = file_row(file_id)
        p = store.abs_path(f)
        if not os.path.isfile(p):
            raise HTTPException(404, "Tệp không còn trên đĩa")
        media = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                 ".gif": "image/gif", ".bmp": "image/bmp", ".tif": "image/tiff", ".tiff": "image/tiff",
                 ".txt": "text/plain; charset=utf-8"}.get(f["ext"], "application/octet-stream")
        return FileResponse(p, media_type=media, headers={**NO_STORE, "Content-Disposition": "inline"})

    @app.get("/api/files/{file_id}/text")
    def text(file_id: int):
        file_row(file_id)
        with store.lock:
            return {"text": store.file_text(file_id)[:200000]}

    @app.post("/api/files/{file_id}/open")
    def open_file(file_id: int):
        f = file_row(file_id)
        p = store.abs_path(f)
        if not os.path.isfile(p):
            raise QlvbError("Tệp không còn trên đĩa")
        open_with_os(p)
        with store.lock, store.tx():
            store.audit("OPEN_EXTERNAL", f["document_id"], path=p)
        return {"ok": True}

    @app.post("/api/files/{file_id}/reveal")
    def reveal(file_id: int):
        open_with_os(store.abs_path(file_row(file_id)), reveal=True); return {"ok": True}

    # ---------------------------------------------------------------- thư mục, quy tắc
    @app.post("/api/folders")
    def folder_new(req: FolderReq):
        return {"id": store.create_folder(req.name, req.parent_id)}

    @app.patch("/api/folders/{fid}")
    def folder_rename(fid: int, req: FolderReq):
        store.rename_folder(fid, req.name); return {"ok": True}

    @app.delete("/api/folders/{fid}")
    def folder_del(fid: int):
        store.delete_folder(fid); return {"ok": True}

    @app.post("/api/rules")
    def rule_new(req: RuleReq):
        return {"id": store.add_rule(req.folder_id, req.kind, req.pattern)}

    @app.delete("/api/rules/{rid}")
    def rule_del(rid: int):
        store.delete_rule(rid); return {"ok": True}

    # ---------------------------------------------------------------- nạp & quét
    def import_paths(paths, mode="COPY", folder_id=None):
        def run(progress):
            files = []
            for p in paths:
                if os.path.isdir(p):
                    for dp, dn, fn in os.walk(p):
                        files += [os.path.join(dp, f) for f in fn]
                else:
                    files.append(p)
            out = {"ADDED": 0, "DUPLICATE": 0, "JUNK": 0, "ERROR": 0, "errors": []}
            for i, p in enumerate(files, 1):
                try:
                    r = store.import_file(p, mode=mode, folder_id=folder_id)
                except Exception as e:
                    r = {"status": "ERROR", "message": str(e), "path": p}
                out[r["status"]] += 1
                if r["status"] == "ERROR":
                    out["errors"].append({"path": p, "message": r.get("message")})
                progress(i, len(files))
            kick_ocr()
            return out
        return jobs.start("import", run)

    app.state.import_paths = import_paths

    @app.post("/api/import")
    def do_import(req: ImportReq):
        if req.mode not in ("COPY", "MOVE", "LINK"):
            raise QlvbError("Chế độ nạp không hợp lệ")
        return import_paths(req.paths, req.mode, req.folder_id)

    @app.post("/api/upload")
    async def upload(files: List[UploadFile] = File(...), folder_id: Optional[int] = Form(None)):
        """Dùng khi chạy trong trình duyệt thường (không lấy được đường dẫn thật)."""
        inc = os.path.join(store.data, "incoming", uuid.uuid4().hex[:8])
        os.makedirs(inc, exist_ok=True)
        paths = []
        for uf in files:
            name = os.path.basename(uf.filename or "tep")
            p = os.path.join(inc, name)
            with open(p, "wb") as out:
                while chunk := await uf.read(1 << 20):
                    out.write(chunk)
            paths.append(p)
        return import_paths(paths, "MOVE", folder_id)

    @app.post("/api/scan/plan")
    def scan_plan(req: ScanReq):
        def run(progress):
            plan = store.scan_plan(req.path, req.mode, req.exts)
            plan["items"] = plan["items"][:500]  # chỉ gửi mẫu cho giao diện
            return plan
        return jobs.start("scan_plan", run)

    @app.post("/api/scan/commit")
    def scan_commit(req: CommitReq):
        def run(progress):
            r = store.scan_commit(req.job_id, req.mode, progress)
            kick_ocr(); return r
        return jobs.start("scan_commit", run)

    # ---------------------------------------------------------------- đối soát
    @app.post("/api/reconcile/run")
    def rec_run():
        return jobs.start("reconcile", lambda p: reconcile.run(store))

    @app.get("/api/reconcile/events")
    def rec_events():
        return reconcile.list_events(store)

    @app.post("/api/reconcile/resolve")
    def rec_resolve(req: ResolveReq):
        reconcile.resolve(store, req.id, req.action); return {"ok": True}

    @app.post("/api/reconcile/relink")
    def rec_relink(req: RelinkReq):
        reconcile.relink_missing(store, req.file_id, req.path); return {"ok": True}

    # ---------------------------------------------------------------- sao lưu, xuất sổ
    @app.post("/api/backup")
    def do_backup():
        return jobs.start("backup", lambda p: backup.create_backup(store))

    @app.post("/api/export")
    def export(req: ExportReq):
        out_dir = os.path.join(store.root, "exports")
        os.makedirs(out_dir, exist_ok=True)
        name = "So_van_ban_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".xlsx"
        r = backup.export_register(store, os.path.join(out_dir, name), req.folder_id, req.year, req.flow)
        return r

    @app.post("/api/reveal_path")
    def reveal_path(req: PathReq):
        p = os.path.abspath(req.path)
        if not p.startswith(store.root):
            raise QlvbError("Chỉ mở được tệp trong thư mục ứng dụng")
        open_with_os(p, reveal=True); return {"ok": True}

    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
    return app


def auto_backup_if_due(store, keep=7, hours=24):
    """Sao lưu tự động: tối đa một lần mỗi 24 giờ, giữ 7 bản gần nhất."""
    d = os.path.join(store.root, "backups")
    files = sorted(glob.glob(os.path.join(d, "QLVB_backup_*.zip")))
    if files and time.time() - os.path.getmtime(files[-1]) < hours * 3600:
        return None
    if store.stats()["total"] == 0:
        return None
    r = backup.create_backup(store)
    files = sorted(glob.glob(os.path.join(d, "QLVB_backup_*.zip")))
    for old in files[:-keep]:
        try:
            os.remove(old)
        except OSError:
            pass
    return r
