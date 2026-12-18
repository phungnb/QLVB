"""Lõi nghiệp vụ: thư mục, nạp tệp, STT bất biến, định tuyến, phiên bản, quan hệ, thùng rác, tìm kiếm.

Nguyên tắc:
- DB là nguồn sự thật về nghiệp vụ; đĩa là nguồn sự thật về nội dung tệp. Reconciler đối soát hai bên.
- Mọi di chuyển tệp trong kho đi qua pending_ops: ghi ý định -> đổi chỗ trên đĩa -> cập nhật DB + xóa ý định
  trong một giao dịch. Khởi động lại sẽ hoàn tất hoặc hủy thao tác dở dang (recover_pending).
- STT cấp một lần khi nạp, không bao giờ đổi hay dùng lại.
"""
import datetime, hashlib, json, os, re, shutil, threading, time, zlib

from . import db as dbm
from .extract import IMAGE_EXT, extract, suggest_meta
from .paths import MAX_FULL_PATH, build_filename, folder_dirname, is_junk, slug, warn_location
from .vnnorm import norm

POOL_DIR = "_00_BE_CHUA"
TRASH_DIR = ".trash"
TRASH_DAYS = 30
VALIDITY = {"CON_HIEU_LUC": "Còn hiệu lực", "HET_HIEU_LUC": "Hết hiệu lực", "BI_THAY_THE": "Bị thay thế", "NHAP": "Bản nháp"}
FLOWS = {"DEN": "Đến", "DI": "Đi", "NOI_BO": "Nội bộ"}
RELATIONS = {"THAY_THE": "Thay thế", "SUA_DOI": "Sửa đổi", "BO_SUNG": "Bổ sung", "BAI_BO": "Bãi bỏ", "LIEN_QUAN": "Liên quan"}
EDITABLE = ("doc_number", "doc_type", "flow", "doc_date", "summary", "issuer", "signer",
            "received_no", "received_date", "validity", "notes", "effective_date", "expiry_date")
DATE_FIELDS = ("doc_date", "received_date", "effective_date", "expiry_date")
RULE_KINDS = {"NUMBER_CONTAINS": "Số ký hiệu chứa", "KEYWORD": "Có cụm từ", "ANY_WORD": "Có bất kỳ từ nào",
              "ALL_WORDS": "Có tất cả các từ", "REGEX": "Khớp biểu thức (regex)"}
MAX_DEPTH = 4
RELEVANCE_LIMIT = 5000  # trên ngưỡng này, xếp theo liên quan quá chậm (PoC: ~11 µs/kết quả)


class QlvbError(Exception):
    pass


def sha256_file(path, buf=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(buf)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def now_iso():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


class Store:
    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.vault = os.path.join(self.root, "vault")
        self.data = os.path.join(self.root, "data")
        os.makedirs(self.vault, exist_ok=True)
        os.makedirs(self.data, exist_ok=True)
        os.makedirs(os.path.join(self.vault, TRASH_DIR), exist_ok=True)
        self.lock = threading.RLock()
        self.db = dbm.connect(os.path.join(self.data, "vault.db"))
        dbm.init(self.db)
        self._ensure_pool()
        self.location_warning = warn_location(self.root)
        self.recover_pending()

    # ------------------------------------------------------------------ tiện ích
    def tx(self):
        return dbm.Tx(self.db)

    def q(self, sql, args=()):
        return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def q1(self, sql, args=()):
        r = self.db.execute(sql, args).fetchone()
        return dict(r) if r else None

    def audit(self, action, document_id=None, **detail):
        self.db.execute("INSERT INTO audit_logs(document_id,action,detail) VALUES(?,?,?)",
                        (document_id, action, json.dumps(detail, ensure_ascii=False) if detail else None))

    def abs_path(self, f):
        if f.get("ext_path"):
            return f["ext_path"]
        return os.path.join(self.vault, *f["rel_path"].split("/"))

    def close(self):
        with self.lock:
            self.db.close()

    # ------------------------------------------------------------------ thư mục
    def _ensure_pool(self):
        with self.lock, self.tx():
            if not self.q1("SELECT id FROM folders WHERE is_pool=1"):
                self.db.execute("INSERT INTO folders(name,rel_dir,is_pool,sort_order) VALUES('Bể chứa',?,1,-1)", (POOL_DIR,))
        os.makedirs(os.path.join(self.vault, POOL_DIR), exist_ok=True)

    @property
    def pool_id(self):
        return self.q1("SELECT id FROM folders WHERE is_pool=1")["id"]

    def folder(self, fid):
        f = self.q1("SELECT * FROM folders WHERE id=?", (fid,))
        if not f:
            raise QlvbError("Không tìm thấy thư mục")
        return f

    def folder_depth(self, fid):
        d = 0
        while fid:
            d += 1
            fid = self.folder(fid)["parent_id"]
        return d

    def list_folders(self):
        with self.lock:
            rows = self.q("""SELECT f.*, (SELECT count(*) FROM documents d WHERE d.folder_id=f.id AND d.is_deleted=0) AS n
                             FROM folders f ORDER BY is_pool DESC, sort_order, name""")
        return rows

    def create_folder(self, name, parent_id=None):
        name = (name or "").strip()
        if not name:
            raise QlvbError("Tên thư mục trống")
        with self.lock:
            if parent_id:
                p = self.folder(parent_id)
                if p["is_pool"]:
                    raise QlvbError("Không tạo thư mục con trong Bể chứa")
                if self.folder_depth(parent_id) >= MAX_DEPTH:
                    raise QlvbError(f"Tối đa {MAX_DEPTH} cấp thư mục")
                base = p["rel_dir"]
            else:
                base = ""
            order = (self.q1("SELECT coalesce(max(sort_order),0)+1 AS o FROM folders WHERE coalesce(parent_id,0)=?",
                             (parent_id or 0,))["o"])
            dirname = folder_dirname(name, order)
            rel = f"{base}/{dirname}" if base else dirname
            if len(os.path.join(self.vault, rel)) > MAX_FULL_PATH - 60:
                raise QlvbError("Đường dẫn thư mục quá dài, hãy đặt tên ngắn hơn")
            with self.tx():
                cur = self.db.execute("INSERT INTO folders(parent_id,name,rel_dir,sort_order) VALUES(?,?,?,?)",
                                      (parent_id, name, rel, order))
                self.audit("FOLDER_CREATE", name=name, rel_dir=rel)
            os.makedirs(os.path.join(self.vault, *rel.split("/")), exist_ok=True)
            return cur.lastrowid

    def rename_folder(self, fid, new_name):
        new_name = (new_name or "").strip()
        if not new_name:
            raise QlvbError("Tên thư mục trống")
        with self.lock:
            f = self.folder(fid)
            if f["is_pool"]:
                raise QlvbError("Không đổi tên Bể chứa")
            parent_rel = f["rel_dir"].rsplit("/", 1)[0] if "/" in f["rel_dir"] else ""
            new_dir = folder_dirname(new_name, f["sort_order"])
            new_rel = f"{parent_rel}/{new_dir}" if parent_rel else new_dir
            old_rel = f["rel_dir"]
            if new_rel == old_rel:
                with self.tx():
                    self.db.execute("UPDATE folders SET name=? WHERE id=?", (new_name, fid))
                return
            if self.q1("SELECT id FROM folders WHERE rel_dir=?", (new_rel,)):
                raise QlvbError("Trùng tên thư mục")
            src = os.path.join(self.vault, *old_rel.split("/"))
            dst = os.path.join(self.vault, *new_rel.split("/"))
            with self.tx():
                self.db.execute("INSERT INTO pending_ops(op,file_id,src,dst) VALUES('MOVE_DIR',?,?,?)", (fid, old_rel, new_rel))
            os.makedirs(src, exist_ok=True)
            os.replace(src, dst)
            with self.tx():
                self._apply_dir_rename(old_rel, new_rel)
                self.db.execute("UPDATE folders SET name=? WHERE id=?", (new_name, fid))
                self.db.execute("DELETE FROM pending_ops WHERE op='MOVE_DIR' AND file_id=?", (fid,))
                self.audit("FOLDER_RENAME", old=old_rel, new=new_rel)

    def _apply_dir_rename(self, old_rel, new_rel):
        n = len(old_rel)
        self.db.execute("UPDATE folders SET rel_dir=?||substr(rel_dir,?) WHERE rel_dir=? OR rel_dir LIKE ?",
                        (new_rel, n + 1, old_rel, old_rel + "/%"))
        self.db.execute("UPDATE files SET rel_path=?||substr(rel_path,?) WHERE rel_path LIKE ?",
                        (new_rel, n + 1, old_rel + "/%"))

    def delete_folder(self, fid):
        with self.lock:
            f = self.folder(fid)
            if f["is_pool"]:
                raise QlvbError("Không xóa được Bể chứa")
            if self.q1("SELECT id FROM folders WHERE parent_id=?", (fid,)):
                raise QlvbError("Thư mục còn thư mục con")
            if self.q1("SELECT id FROM documents WHERE folder_id=?", (fid,)):
                raise QlvbError("Thư mục còn văn bản (kể cả trong thùng rác)")
            with self.tx():
                self.db.execute("DELETE FROM routing_rules WHERE folder_id=?", (fid,))
                self.db.execute("DELETE FROM folders WHERE id=?", (fid,))
                self.audit("FOLDER_DELETE", rel_dir=f["rel_dir"])
            try:
                os.rmdir(os.path.join(self.vault, *f["rel_dir"].split("/")))
            except OSError:
                pass

    def subfolder_ids(self, fid):
        f = self.folder(fid)
        return [r["id"] for r in self.q("SELECT id FROM folders WHERE rel_dir=? OR rel_dir LIKE ?",
                                        (f["rel_dir"], f["rel_dir"] + "/%"))]

    # ------------------------------------------------------------------ STT
    def _next_stt(self, year=None):
        year = year or datetime.date.today().year
        row = self.q1("SELECT last_no FROM stt_counters WHERE year=?", (year,))
        n = (row["last_no"] if row else 0) + 1
        self.db.execute("INSERT INTO stt_counters(year,last_no) VALUES(?,?) ON CONFLICT(year) DO UPDATE SET last_no=excluded.last_no",
                        (year, n))
        return f"{year}-{n:04d}"

    # ------------------------------------------------------------------ nạp tệp
    def find_by_sha(self, sha):
        return self.q1("""SELECT f.id AS file_id, f.document_id, d.is_deleted, d.stt FROM files f
                          JOIN documents d ON d.id=f.document_id WHERE f.sha256=? ORDER BY d.is_deleted LIMIT 1""", (sha,))

    def _target_name(self, doc, folder_rel, ext, version_no, exclude_file_id=None):
        dir_abs = os.path.join(self.vault, *folder_rel.split("/"))
        budget = min(150, MAX_FULL_PATH - len(dir_abs) - 1)
        if budget < 16:
            raise QlvbError("Đường dẫn thư mục quá dài, không đặt được tên tệp")
        name = build_filename(doc["stt"], doc.get("doc_number") or "", doc.get("summary") or "", ext, version_no, budget)
        rel = f"{folder_rel}/{name}"
        # tránh trùng tên (hiếm, do cắt ngắn)
        i = 2
        base, e = os.path.splitext(name)
        while True:
            hit = self.q1("SELECT id FROM files WHERE rel_path=?", (rel,))
            if not hit or hit["id"] == exclude_file_id:
                break
            rel = f"{folder_rel}/{base[: budget - len(e) - 4]}~{i}{e}"
            i += 1
        return rel

    def import_file(self, src, mode="COPY", folder_id=None, meta=None, skip_dup=True):
        """Nạp một tệp. mode: COPY | MOVE | LINK (chỉ lập chỉ mục tại chỗ).
        Trả về dict {status: ADDED|DUPLICATE|JUNK|ERROR, document_id?, message?}."""
        src = os.path.abspath(src)
        name = os.path.basename(src)
        if is_junk(name):
            return {"status": "JUNK", "path": src}
        if not os.path.isfile(src):
            return {"status": "ERROR", "path": src, "message": "Không đọc được tệp"}
        sha = sha256_file(src)
        with self.lock:
            dup = self.find_by_sha(sha)
        if dup and skip_dup:
            return {"status": "DUPLICATE", "path": src, "document_id": dup["document_id"], "stt": dup["stt"],
                    "in_trash": bool(dup["is_deleted"])}
        text, needs_ocr, _ = extract(src)
        sug = suggest_meta(name, text)
        m = {"summary": os.path.splitext(name)[0]}
        m.update(sug)
        m.update({k: v for k, v in (meta or {}).items() if k in EDITABLE and v})
        ext = os.path.splitext(name)[1].lower()
        st = os.stat(src)
        with self.lock:
            fid_folder = folder_id or self.pool_id
            folder = self.folder(fid_folder)
            with self.tx():
                stt = self._next_stt()
                cur = self.db.execute(
                    f"INSERT INTO documents(folder_id,stt,{','.join(m.keys())}) VALUES(?,?,{','.join('?' * len(m))})",
                    (fid_folder, stt, *m.values()))
                doc_id = cur.lastrowid
                doc = self.q1("SELECT * FROM documents WHERE id=?", (doc_id,))
                if mode == "LINK":
                    rel, extp = None, src
                else:
                    rel, extp = self._target_name(doc, folder["rel_dir"], ext, 1), None
                ocr = "PENDING" if needs_ocr else "NONE"
                fcur = self.db.execute(
                    """INSERT INTO files(document_id,version_no,rel_path,ext_path,orig_name,ext,size,mtime_ns,sha256,ocr_status)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""",
                    (doc_id, 1, rel, extp, name, ext, st.st_size, 0, sha, ocr))
                file_id = fcur.lastrowid
                self.db.execute("UPDATE documents SET current_file_id=? WHERE id=?", (file_id, doc_id))
                if rel:
                    dst = os.path.join(self.vault, *rel.split("/"))
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    if mode == "MOVE":
                        try:
                            os.replace(src, dst)
                        except OSError:
                            shutil.copy2(src, dst); os.remove(src)
                    else:
                        shutil.copy2(src, dst)
                    st2 = os.stat(dst)
                else:
                    st2 = st
                self.db.execute("UPDATE files SET mtime_ns=?, size=? WHERE id=?", (st2.st_mtime_ns, st2.st_size, file_id))
                self._store_text(file_id, text)
                self._reindex(doc_id)
                self.audit("IMPORT", doc_id, src=src, mode=mode, stt=stt)
            # định tuyến tự động nếu nạp vào Bể chứa
            routed = None
            if folder["is_pool"]:
                routed = self.auto_route(doc_id)
        return {"status": "ADDED", "document_id": doc_id, "stt": stt, "path": src, "routed_to": routed,
                "ocr": ocr}

    def add_version(self, doc_id, src, note=""):
        """Thêm phiên bản tệp mới cho văn bản (bản sửa, bản ký). Bản cũ giữ nguyên trên đĩa."""
        src = os.path.abspath(src)
        sha = sha256_file(src)
        with self.lock:
            dup = self.find_by_sha(sha)
            if dup:
                raise QlvbError(f"Tệp này đã có trong kho (STT {dup['stt']})")
            doc = self.get_doc(doc_id)
            folder = self.folder(doc["folder_id"])
        text, needs_ocr, _ = extract(src)
        ext = os.path.splitext(src)[1].lower()
        with self.lock, self.tx():
            v = self.q1("SELECT max(version_no) AS v FROM files WHERE document_id=?", (doc_id,))["v"] + 1
            rel = self._target_name(doc, folder["rel_dir"], ext, v)
            dst = os.path.join(self.vault, *rel.split("/"))
            shutil.copy2(src, dst)
            st = os.stat(dst)
            cur = self.db.execute(
                """INSERT INTO files(document_id,version_no,rel_path,orig_name,ext,size,mtime_ns,sha256,ocr_status)
                   VALUES(?,?,?,?,?,?,?,?,?)""",
                (doc_id, v, rel, os.path.basename(src), ext, st.st_size, st.st_mtime_ns, sha,
                 "PENDING" if needs_ocr else "NONE"))
            self.db.execute("UPDATE documents SET current_file_id=?, updated_at=? WHERE id=?", (cur.lastrowid, now_iso(), doc_id))
            self._store_text(cur.lastrowid, text)
            self._reindex(doc_id)
            self.audit("ADD_VERSION", doc_id, version=v, note=note)
            return cur.lastrowid

    def set_current_version(self, doc_id, file_id):
        with self.lock, self.tx():
            f = self.q1("SELECT * FROM files WHERE id=? AND document_id=?", (file_id, doc_id))
            if not f:
                raise QlvbError("Không có phiên bản này")
            self.db.execute("UPDATE documents SET current_file_id=?, updated_at=? WHERE id=?", (file_id, now_iso(), doc_id))
            self._reindex(doc_id)
            self.audit("SET_VERSION", doc_id, version=f["version_no"])

    # ------------------------------------------------------------------ quét ổ đĩa
    def scan_plan(self, target, mode="COPY", exts=None):
        """Dry-run: không ghi gì vào kho. Băm từng tệp để báo trùng chính xác."""
        target = os.path.abspath(target)
        if not os.path.isdir(target):
            raise QlvbError("Thư mục không tồn tại")
        vault_abs = os.path.normcase(self.vault)
        if os.path.normcase(target).startswith(vault_abs):
            raise QlvbError("Không quét chính kho của phần mềm")
        exts = {e.lower() if e.startswith(".") else "." + e.lower() for e in (exts or [])}
        items, junk, dup, seen = [], 0, 0, {}
        for dp, dn, fn in os.walk(target):
            dn[:] = [d for d in dn if not d.startswith((".", "$"))]
            for f in fn:
                p = os.path.join(dp, f)
                if is_junk(f):
                    junk += 1
                    continue
                if exts and os.path.splitext(f)[1].lower() not in exts:
                    continue
                try:
                    size = os.path.getsize(p)
                    sha = sha256_file(p)
                except OSError:
                    items.append({"path": p, "result": "ERROR", "size": 0}); continue
                if sha in seen:
                    dup += 1
                    items.append({"path": p, "size": size, "result": "DUP_IN_SCAN", "same_as": seen[sha]}); continue
                seen[sha] = p
                with self.lock:
                    hit = self.find_by_sha(sha)
                if hit:
                    dup += 1
                    items.append({"path": p, "size": size, "result": "DUP_IN_VAULT", "stt": hit["stt"],
                                  "in_trash": bool(hit["is_deleted"])}); continue
                ext = os.path.splitext(f)[1].lower()
                items.append({"path": p, "size": size, "result": "ADD",
                              "maybe_ocr": ext in IMAGE_EXT or ext == ".pdf"})
        add = [i for i in items if i["result"] == "ADD"]
        plan = {"target": target, "mode": mode, "items": items,
                "counts": {"add": len(add), "dup": dup, "junk": junk,
                           "error": sum(1 for i in items if i["result"] == "ERROR")}}
        with self.lock, self.tx():
            cur = self.db.execute("INSERT INTO scan_jobs(target_path,mode,plan_json,found,dup_skip,junk_skip) VALUES(?,?,?,?,?,?)",
                                  (target, mode, json.dumps(plan, ensure_ascii=False), len(items) + junk, dup, junk))
        plan["job_id"] = cur.lastrowid
        return plan

    def scan_commit(self, job_id, mode=None, progress=None):
        with self.lock:
            job = self.q1("SELECT * FROM scan_jobs WHERE id=?", (job_id,))
        if not job or job["status"] != "PLANNED":
            raise QlvbError("Phiên quét không hợp lệ hoặc đã chạy")
        plan = json.loads(job["plan_json"])
        mode = mode or job["mode"]
        with self.lock, self.tx():
            self.db.execute("UPDATE scan_jobs SET status='RUNNING', mode=? WHERE id=?", (mode, job_id))
        added, results = 0, []
        todo = [i for i in plan["items"] if i["result"] == "ADD"]
        for n, it in enumerate(todo, 1):
            try:
                r = self.import_file(it["path"], mode=mode)
            except Exception as e:  # một tệp lỗi không làm hỏng cả phiên
                r = {"status": "ERROR", "path": it["path"], "message": str(e)}
            results.append(r)
            if r["status"] == "ADDED":
                added += 1
            if progress:
                progress(n, len(todo))
        with self.lock, self.tx():
            self.db.execute("UPDATE scan_jobs SET status='DONE', added=?, finished_at=? WHERE id=?", (added, now_iso(), job_id))
        return {"added": added, "errors": [r for r in results if r["status"] == "ERROR"],
                "duplicates": sum(1 for r in results if r["status"] == "DUPLICATE")}

    # ------------------------------------------------------------------ văn bản
    def get_doc(self, doc_id):
        d = self.q1("SELECT * FROM documents WHERE id=?", (doc_id,))
        if not d:
            raise QlvbError("Không tìm thấy văn bản")
        return d

    def doc_detail(self, doc_id):
        with self.lock:
            d = self.get_doc(doc_id)
            d["files"] = self.q("SELECT * FROM files WHERE document_id=? ORDER BY version_no DESC", (doc_id,))
            d["tags"] = self.q("SELECT t.* FROM tags t JOIN doc_tags dt ON dt.tag_id=t.id WHERE dt.document_id=?", (doc_id,))
            d["relations"] = self.q(
                """SELECT r.id, r.kind, 'out' AS dir, d.id AS doc_id, d.stt, d.doc_number, d.summary FROM relations r
                   JOIN documents d ON d.id=r.to_doc WHERE r.from_doc=?
                   UNION ALL
                   SELECT r.id, r.kind, 'in' AS dir, d.id, d.stt, d.doc_number, d.summary FROM relations r
                   JOIN documents d ON d.id=r.from_doc WHERE r.to_doc=?""", (doc_id, doc_id))
            d["folder"] = self.folder(d["folder_id"])
            d["history"] = self.q("SELECT action, detail, created_at FROM audit_logs WHERE document_id=? ORDER BY id DESC LIMIT 30", (doc_id,))
        return d

    def update_docs(self, ids, fields):
        fields = {k: (v if v is not None else "") for k, v in fields.items() if k in EDITABLE}
        if "validity" in fields and fields["validity"] not in VALIDITY:
            raise QlvbError("Trạng thái hiệu lực không hợp lệ")
        if "flow" in fields and fields["flow"] not in FLOWS:
            raise QlvbError("Luồng văn bản không hợp lệ")
        for k in DATE_FIELDS:
            if fields.get(k) and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", fields[k]):
                raise QlvbError("Ngày phải có dạng YYYY-MM-DD")
        if not fields:
            return
        with self.lock:
            with self.tx():
                for i in ids:
                    self.get_doc(i)
                    sets = ",".join(f"{k}=?" for k in fields)
                    self.db.execute(f"UPDATE documents SET {sets}, updated_at=? WHERE id=?", (*fields.values(), now_iso(), i))
                    self._reindex(i)
                    self.audit("UPDATE", i, **fields)
            if {"doc_number", "summary"} & fields.keys():
                for i in ids:
                    self.sync_filename(i)
            if "expiry_date" in fields:
                self.expire_due()

    def sync_filename(self, doc_id):
        """Đổi tên tệp hiện hành theo STT/Số/Trích yếu nếu văn bản đã nằm trong thư mục (không phải Bể chứa)."""
        with self.lock:
            d = self.get_doc(doc_id)
            folder = self.folder(d["folder_id"])
            if folder["is_pool"] or d["is_deleted"]:
                return
            for f in self.q("SELECT * FROM files WHERE document_id=? AND rel_path IS NOT NULL", (doc_id,)):
                new_rel = self._target_name(d, folder["rel_dir"], f["ext"], f["version_no"], exclude_file_id=f["id"])
                if new_rel != f["rel_path"]:
                    self._move_file(f, new_rel)

    def _move_file(self, f, dst_rel):
        """Di chuyển một tệp trong kho có nhật ký (pending_ops). Gọi khi đang giữ self.lock."""
        with self.tx():
            self.db.execute("INSERT INTO pending_ops(op,file_id,src,dst) VALUES('MOVE',?,?,?)", (f["id"], f["rel_path"], dst_rel))
        src = os.path.join(self.vault, *f["rel_path"].split("/"))
        dst = os.path.join(self.vault, *dst_rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(src):
            os.replace(src, dst)
        with self.tx():
            self.db.execute("UPDATE files SET rel_path=? WHERE id=?", (dst_rel, f["id"]))
            self.db.execute("DELETE FROM pending_ops WHERE op='MOVE' AND file_id=?", (f["id"],))

    def recover_pending(self):
        """Hoàn tất hoặc hủy các thao tác di chuyển dở dang (sau khi mất điện / bị tắt ngang)."""
        out = []
        with self.lock:
            for op in self.q("SELECT * FROM pending_ops ORDER BY id"):
                if op["op"] == "MOVE":
                    s = os.path.exists(os.path.join(self.vault, *op["src"].split("/")))
                    d = os.path.exists(os.path.join(self.vault, *op["dst"].split("/")))
                    with self.tx():
                        if d and not s:
                            self.db.execute("UPDATE files SET rel_path=? WHERE id=?", (op["dst"], op["file_id"]))
                            out.append(("ROLL_FORWARD", op["src"], op["dst"]))
                        else:
                            out.append(("ROLL_BACK" if s and not d else "CONFLICT", op["src"], op["dst"]))
                        self.db.execute("DELETE FROM pending_ops WHERE id=?", (op["id"],))
                elif op["op"] == "MOVE_DIR":
                    s = os.path.isdir(os.path.join(self.vault, *op["src"].split("/")))
                    d = os.path.isdir(os.path.join(self.vault, *op["dst"].split("/")))
                    with self.tx():
                        if d and not s:
                            self._apply_dir_rename(op["src"], op["dst"])
                            out.append(("ROLL_FORWARD", op["src"], op["dst"]))
                        else:
                            out.append(("ROLL_BACK", op["src"], op["dst"]))
                        self.db.execute("DELETE FROM pending_ops WHERE id=?", (op["id"],))
                if out:
                    self.audit("RECOVER", None, op=out[-1])
        return out

    def move_docs(self, ids, folder_id, save_rule=None):
        """Chuyển văn bản sang thư mục. save_rule = {'kind':..., 'pattern':...} để nhớ quy tắc."""
        with self.lock:
            folder = self.folder(folder_id)
            for i in ids:
                d = self.get_doc(i)
                if d["is_deleted"]:
                    continue
                with self.tx():
                    self.db.execute("UPDATE documents SET folder_id=?, updated_at=? WHERE id=?", (folder_id, now_iso(), i))
                    self.audit("MOVE", i, to=folder["rel_dir"])
                d["folder_id"] = folder_id
                for f in self.q("SELECT * FROM files WHERE document_id=? AND rel_path IS NOT NULL", (i,)):
                    self._move_file(f, self._target_name(d, folder["rel_dir"], f["ext"], f["version_no"], exclude_file_id=f["id"]))
            if save_rule and save_rule.get("pattern"):
                self.add_rule(folder_id, save_rule.get("kind", "NUMBER_CONTAINS"), save_rule["pattern"])

    # ------------------------------------------------------------------ quy tắc định tuyến
    def add_rule(self, folder_id, kind, pattern, priority=100):
        if kind not in RULE_KINDS:
            raise QlvbError("Loại quy tắc không hợp lệ")
        pattern = pattern.strip()
        if not pattern:
            raise QlvbError("Mẫu quy tắc trống")
        if kind == "REGEX":
            try:
                re.compile(pattern)
            except re.error as e:
                raise QlvbError(f"Biểu thức regex sai: {e}")
        with self.lock, self.tx():
            if self.folder(folder_id)["is_pool"]:
                raise QlvbError("Không đặt quy tắc vào Bể chứa")
            cur = self.db.execute("INSERT INTO routing_rules(folder_id,kind,pattern,priority) VALUES(?,?,?,?)",
                                  (folder_id, kind, pattern, priority))
            self.audit("RULE_ADD", folder_id=folder_id, kind=kind, pattern=pattern)
            return cur.lastrowid

    def list_rules(self):
        with self.lock:
            return self.q("""SELECT r.*, f.name AS folder_name FROM routing_rules r JOIN folders f ON f.id=r.folder_id
                             ORDER BY priority, r.id""")

    def delete_rule(self, rid):
        with self.lock, self.tx():
            self.db.execute("DELETE FROM routing_rules WHERE id=?", (rid,))

    def _rule_text(self, doc):
        body = self.file_text(doc["current_file_id"])[:5000] if doc.get("current_file_id") else ""
        raw = " ".join([doc.get("summary") or "", doc.get("doc_type") or "", doc.get("issuer") or "", body])
        return raw, norm(raw)

    def match_rule(self, doc):
        num = norm(doc.get("doc_number") or "")
        raw = text = None
        for r in self.list_rules():
            p = norm(r["pattern"])
            k = r["kind"]
            if k == "NUMBER_CONTAINS":
                if num and re.search(r"(^|[^a-z0-9])" + re.escape(p) + r"($|[^a-z0-9])", num):
                    return r
                continue
            if raw is None:
                raw, text = self._rule_text(doc)
            words = re.findall(r"[\w/\-]+", p)
            hit = lambda w: re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", text)
            if k == "KEYWORD" and p and p in text:
                return r
            if k == "ANY_WORD" and words and any(hit(w) for w in words):
                return r
            if k == "ALL_WORDS" and words and all(hit(w) for w in words):
                return r
            if k == "REGEX":
                try:
                    if re.search(r["pattern"], raw, re.I) or re.search(r["pattern"], text, re.I):
                        return r
                except re.error:
                    pass
        return None

    # ------------------------------------------------------------------ gợi ý thư mục (học từ văn bản đã xếp)
    def suggest_folders(self, doc_id, top=3, min_docs=8):
        """Gợi ý thư mục bằng độ giống TF-IDF với các văn bản đã nằm trong từng thư mục.
        Chỉ gợi ý (không tự chuyển). Thư mục có ít hơn min_docs văn bản bị bỏ qua vì dễ sai."""
        import math
        with self.lock:
            model = self._suggest_model(min_docs)
            if not model["folders"]:
                return []
            d = self.get_doc(doc_id)
            vec = self._doc_vec(d, model["idf"])
        if not vec:
            return []
        scores = []
        for fid, cen in model["folders"].items():
            dot = sum(w * cen.get(t, 0.0) for t, w in vec.items())
            scores.append((dot, fid))
        scores.sort(reverse=True)
        out = []
        for sc, fid in scores[:top]:
            if sc <= 0.05:
                break
            f = self.folder(fid)
            out.append({"folder_id": fid, "name": f["name"], "score": round(sc, 3)})
        return out

    def _tokens(self, d):
        body = self.file_text(d["current_file_id"])[:4000] if d.get("current_file_id") else ""
        meta = " ".join([d.get("doc_number") or "", d.get("doc_type") or "", d.get("summary") or "", d.get("issuer") or ""])
        toks = re.findall(r"[a-z][a-z0-9]{1,}", norm(meta + " " + meta + " " + body))
        # cặp từ liền nhau giữ nghĩa tiếng Việt tốt hơn từ đơn ("hop dong", "quyet dinh")
        return toks + [a + "_" + b for a, b in zip(toks, toks[1:])]

    def _suggest_model(self, min_docs):
        import math
        sig = self.q1("""SELECT count(*) AS n, max(updated_at) AS u FROM documents
                         WHERE is_deleted=0 AND folder_id!=?""", (self.pool_id,))
        key = (sig["n"], sig["u"], min_docs)
        if getattr(self, "_sugg_cache", None) and self._sugg_cache[0] == key:
            return self._sugg_cache[1]
        rows = self.q("""SELECT d.* FROM documents d JOIN folders f ON f.id=d.folder_id
                         WHERE d.is_deleted=0 AND f.is_pool=0 ORDER BY d.id DESC LIMIT 5000""")
        by_folder, df, docs = {}, {}, []
        for d in rows:
            tf = {}
            for t in self._tokens(d):
                tf[t] = tf.get(t, 0) + 1
            docs.append((d["folder_id"], tf))
            for t in tf:
                df[t] = df.get(t, 0) + 1
        n = max(1, len(docs))
        idf = {t: math.log((n + 1) / (c + 1)) + 1 for t, c in df.items()}
        counts = {}
        for fid, _ in docs:
            counts[fid] = counts.get(fid, 0) + 1
        for fid, tf in docs:
            if counts[fid] < min_docs:
                continue
            cen = by_folder.setdefault(fid, {})
            for t, c in tf.items():
                cen[t] = cen.get(t, 0.0) + (1 + math.log(c)) * idf[t]
        for fid, cen in by_folder.items():
            nrm = math.sqrt(sum(v * v for v in cen.values())) or 1.0
            by_folder[fid] = {t: v / nrm for t, v in cen.items()}
        model = {"idf": idf, "folders": by_folder}
        self._sugg_cache = (key, model)
        return model

    def _doc_vec(self, d, idf):
        import math
        tf = {}
        for t in self._tokens(d):
            if t in idf:
                tf[t] = tf.get(t, 0) + 1
        vec = {t: (1 + math.log(c)) * idf[t] for t, c in tf.items()}
        nrm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {t: v / nrm for t, v in vec.items()}

    # ------------------------------------------------------------------ hiệu lực theo ngày
    def expire_due(self, today=None):
        """Văn bản có ngày hết hiệu lực < hôm nay mà vẫn 'Còn hiệu lực' -> 'Hết hiệu lực'."""
        today = today or datetime.date.today().isoformat()
        with self.lock, self.tx():
            rows = self.q("""SELECT id FROM documents WHERE is_deleted=0 AND validity='CON_HIEU_LUC'
                             AND expiry_date!='' AND expiry_date IS NOT NULL AND expiry_date < ?""", (today,))
            for r in rows:
                self.db.execute("UPDATE documents SET validity='HET_HIEU_LUC', updated_at=? WHERE id=?", (now_iso(), r["id"]))
                self.audit("AUTO_EXPIRE", r["id"], today=today)
        return len(rows)

    def auto_route(self, doc_id):
        with self.lock:
            d = self.get_doc(doc_id)
            r = self.match_rule(d)
            if r:
                self.move_docs([doc_id], r["folder_id"])
                return r["folder_id"]
        return None

    # ------------------------------------------------------------------ thùng rác
    def trash_docs(self, ids):
        with self.lock:
            for i in ids:
                d = self.get_doc(i)
                if d["is_deleted"]:
                    continue
                with self.tx():
                    self.db.execute("UPDATE documents SET is_deleted=1, deleted_at=? WHERE id=?", (now_iso(), i))
                    self.db.execute("DELETE FROM docs_fts WHERE rowid=?", (i,))
                    self.audit("TRASH", i)
                for f in self.q("SELECT * FROM files WHERE document_id=? AND rel_path IS NOT NULL", (i,)):
                    base = os.path.basename(f["rel_path"])
                    self._move_file(f, f"{TRASH_DIR}/{f['id']}_{base}")

    def restore_docs(self, ids):
        with self.lock:
            for i in ids:
                d = self.get_doc(i)
                if not d["is_deleted"]:
                    continue
                folder = self.folder(d["folder_id"])
                with self.tx():
                    self.db.execute("UPDATE documents SET is_deleted=0, deleted_at=NULL WHERE id=?", (i,))
                    self.audit("RESTORE", i)
                for f in self.q("SELECT * FROM files WHERE document_id=? AND rel_path IS NOT NULL", (i,)):
                    self._move_file(f, self._target_name(d, folder["rel_dir"], f["ext"], f["version_no"], exclude_file_id=f["id"]))
                with self.tx():
                    self._reindex(i)

    def purge_trash(self, older_than_days=TRASH_DAYS, ids=None):
        """Xóa vĩnh viễn. Mặc định chỉ văn bản đã ở thùng rác quá 30 ngày."""
        with self.lock:
            if ids:
                rows = self.q(f"SELECT id FROM documents WHERE is_deleted=1 AND id IN ({','.join('?' * len(ids))})", ids)
            else:
                cutoff = (datetime.datetime.now() - datetime.timedelta(days=older_than_days)).strftime("%Y-%m-%d %H:%M:%S")
                rows = self.q("SELECT id FROM documents WHERE is_deleted=1 AND deleted_at < ?", (cutoff,))
            for r in rows:
                i = r["id"]
                files = self.q("SELECT * FROM files WHERE document_id=?", (i,))
                with self.tx():
                    for f in files:
                        self.db.execute("DELETE FROM file_text WHERE file_id=?", (f["id"],))
                    self.db.execute("DELETE FROM files WHERE document_id=?", (i,))
                    self.db.execute("DELETE FROM doc_tags WHERE document_id=?", (i,))
                    self.db.execute("DELETE FROM relations WHERE from_doc=? OR to_doc=?", (i, i))
                    self.db.execute("UPDATE documents SET current_file_id=NULL WHERE id=?", (i,))
                    self.db.execute("DELETE FROM documents WHERE id=?", (i,))
                    self.audit("PURGE", None, doc=i)
                for f in files:
                    if f["rel_path"]:
                        try:
                            os.remove(os.path.join(self.vault, *f["rel_path"].split("/")))
                        except OSError:
                            pass
            return len(rows)

    # ------------------------------------------------------------------ nhãn, quan hệ
    def set_tags(self, doc_ids, add=(), remove=()):
        with self.lock, self.tx():
            for name in add:
                name = name.strip().lstrip("#")
                if not name:
                    continue
                self.db.execute("INSERT OR IGNORE INTO tags(name) VALUES(?)", (name,))
                tid = self.q1("SELECT id FROM tags WHERE name=?", (name,))["id"]
                for d in doc_ids:
                    self.db.execute("INSERT OR IGNORE INTO doc_tags(document_id,tag_id) VALUES(?,?)", (d, tid))
            for name in remove:
                t = self.q1("SELECT id FROM tags WHERE name=?", (name.strip().lstrip("#"),))
                if t:
                    for d in doc_ids:
                        self.db.execute("DELETE FROM doc_tags WHERE document_id=? AND tag_id=?", (d, t["id"]))
            for d in doc_ids:
                self._reindex(d)
                self.audit("TAGS", d, add=list(add), remove=list(remove))

    def list_tags(self):
        with self.lock:
            return self.q("""SELECT t.*, count(dt.document_id) AS n FROM tags t LEFT JOIN doc_tags dt ON dt.tag_id=t.id
                             LEFT JOIN documents d ON d.id=dt.document_id AND d.is_deleted=0
                             GROUP BY t.id ORDER BY t.name""")

    def add_relation(self, from_doc, to_doc, kind):
        if kind not in RELATIONS:
            raise QlvbError("Loại quan hệ không hợp lệ")
        if from_doc == to_doc:
            raise QlvbError("Văn bản không thể quan hệ với chính nó")
        with self.lock, self.tx():
            self.get_doc(from_doc); self.get_doc(to_doc)
            self.db.execute("INSERT OR IGNORE INTO relations(from_doc,to_doc,kind) VALUES(?,?,?)", (from_doc, to_doc, kind))
            if kind in ("THAY_THE", "BAI_BO"):
                self.db.execute("UPDATE documents SET validity=?, updated_at=? WHERE id=?",
                                ("BI_THAY_THE" if kind == "THAY_THE" else "HET_HIEU_LUC", now_iso(), to_doc))
                self._reindex(to_doc)
            self.audit("RELATION_ADD", from_doc, kind=kind, to=to_doc)

    def delete_relation(self, rid):
        with self.lock, self.tx():
            self.db.execute("DELETE FROM relations WHERE id=?", (rid,))

    # ------------------------------------------------------------------ chữ & chỉ mục
    def _store_text(self, file_id, text):
        text = text or ""
        self.db.execute("INSERT OR REPLACE INTO file_text(file_id,body_z) VALUES(?,?)",
                        (file_id, zlib.compress(text.encode("utf-8"), 6)))
        self.db.execute("UPDATE files SET text_chars=? WHERE id=?", (len(text.strip()), file_id))

    def file_text(self, file_id):
        r = self.q1("SELECT body_z FROM file_text WHERE file_id=?", (file_id,))
        return zlib.decompress(r["body_z"]).decode("utf-8") if r and r["body_z"] else ""

    def _reindex(self, doc_id):
        d = self.q1("SELECT * FROM documents WHERE id=?", (doc_id,))
        self.db.execute("DELETE FROM docs_fts WHERE rowid=?", (doc_id,))
        if not d or d["is_deleted"]:
            return
        tags = " ".join(r["name"] for r in self.q(
            "SELECT t.name FROM tags t JOIN doc_tags dt ON dt.tag_id=t.id WHERE dt.document_id=?", (doc_id,)))
        meta = " ".join([d["stt"], d["doc_number"] or "", d["doc_type"] or "", d["summary"] or "", d["issuer"] or "",
                         d["signer"] or "", d["notes"] or "", d["received_no"] or "", tags])
        body = self.file_text(d["current_file_id"]) if d["current_file_id"] else ""
        self.db.execute("INSERT INTO docs_fts(rowid,meta,body) VALUES(?,?,?)", (doc_id, norm(meta), norm(body)))

    def reindex_all(self):
        with self.lock, self.tx():
            self.db.execute("DELETE FROM docs_fts")
            for r in self.q("SELECT id FROM documents WHERE is_deleted=0"):
                self._reindex(r["id"])

    # ------------------------------------------------------------------ danh sách / tìm kiếm
    @staticmethod
    def to_match(q):
        out = []
        for ph in re.findall(r'"([^"]+)"', q):
            toks = re.findall(r"[\w/\-.]+", norm(ph))
            if toks:
                out.append('"' + " ".join(toks) + '"')
        rest = re.sub(r'"[^"]*"', " ", q)
        for t in re.findall(r"[\w/\-.]+\*?", norm(rest)):
            star = t.endswith("*")
            t = t.rstrip("*").strip(".-/")
            if t:
                out.append(f'"{t}"' + ("*" if star else ""))
        return " ".join(out)

    def list_docs(self, folder_id=None, q="", sort="new", validity=None, flow=None, year=None, tag=None,
                  trash=False, recursive=True, limit=200, offset=0, unclassified=False, state=None, expiring_days=None):
        where, args = ["d.is_deleted=?"], [1 if trash else 0]
        if folder_id and not trash:
            ids = self.subfolder_ids(folder_id) if recursive else [folder_id]
            where.append(f"d.folder_id IN ({','.join('?' * len(ids))})"); args += ids
        if unclassified:
            where.append("d.folder_id=?"); args.append(self.pool_id)
        if validity:
            where.append("d.validity=?"); args.append(validity)
        if flow:
            where.append("d.flow=?"); args.append(flow)
        if year:
            where.append("substr(d.doc_date,1,4)=?"); args.append(str(year))
        if tag:
            where.append("d.id IN (SELECT dt.document_id FROM doc_tags dt JOIN tags t ON t.id=dt.tag_id WHERE t.name=?)")
            args.append(tag)
        if state:
            where.append("f.state=?"); args.append(state)
        if expiring_days:
            today = datetime.date.today()
            where.append("d.expiry_date!='' AND d.expiry_date>=? AND d.expiry_date<=? AND d.validity='CON_HIEU_LUC'")
            args += [today.isoformat(), (today + datetime.timedelta(days=int(expiring_days))).isoformat()]
        match = self.to_match(q) if q and q.strip() else ""
        cols = """d.id, d.stt, d.doc_number, d.doc_type, d.flow, d.doc_date, d.summary, d.issuer, d.validity, d.expiry_date,
                  d.folder_id, d.updated_at, d.deleted_at, f.ext, f.state AS file_state, f.ocr_status, f.ocr_progress,
                  f.id AS file_id, f.ext_path IS NOT NULL AS is_external"""
        base_from = "documents d LEFT JOIN files f ON f.id=d.current_file_id"
        fts_from = "docs_fts JOIN documents d ON d.id=docs_fts.rowid LEFT JOIN files f ON f.id=d.current_file_id"
        with self.lock:
            t0 = time.perf_counter()
            if match:
                total = self.db.execute(
                    f"""SELECT count(*) FROM {fts_from}
                        WHERE docs_fts MATCH ? AND {' AND '.join(where)}""", (match, *args)).fetchone()[0]
                use_rel = sort == "rel" and total <= RELEVANCE_LIMIT
                order = "bm25(docs_fts, 4.0, 1.0)" if use_rel else "d.doc_date DESC, d.id DESC"
                rows = self.q(f"""SELECT {cols} FROM {fts_from}
                                  WHERE docs_fts MATCH ? AND {' AND '.join(where)}
                                  ORDER BY {order} LIMIT ? OFFSET ?""", (match, *args, limit, offset))
                sort_used = "rel" if use_rel else "new"
            else:
                total = self.db.execute(f"SELECT count(*) FROM {base_from} WHERE {' AND '.join(where)}", args).fetchone()[0]
                order = "d.deleted_at DESC" if trash else "d.doc_date DESC, d.id DESC"
                rows = self.q(f"SELECT {cols} FROM {base_from} WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?",
                              (*args, limit, offset))
                sort_used = "new"
            if match:
                terms = [t.strip('"*') for t in re.findall(r'"[^"]+"\*?', match)]
                for r in rows:
                    r["snippet"] = self._snippet(r, terms)
            ms = round((time.perf_counter() - t0) * 1000, 1)
        return {"total": total, "rows": rows, "sort_used": sort_used, "ms": ms,
                "relevance_disabled": bool(match) and sort == "rel" and sort_used == "new"}

    def _snippet(self, row, terms, width=70):
        if not row.get("file_id"):
            return ""
        body = self.file_text(row["file_id"])[:30000]
        nb = norm(body)
        for t in terms:
            m = re.search(r"(?<![a-z0-9])" + re.escape(t), nb)
            if m:
                a = max(0, m.start() - width); b = min(len(body), m.end() + width)
                return ("…" if a else "") + body[a:m.start()] + "[[" + body[m.start():m.end()] + "]]" + body[m.end():b] + ("…" if b < len(body) else "")
        return ""

    def stats(self):
        with self.lock:
            return {
                "pool": self.q1("SELECT count(*) AS n FROM documents WHERE folder_id=? AND is_deleted=0", (self.pool_id,))["n"],
                "trash": self.q1("SELECT count(*) AS n FROM documents WHERE is_deleted=1")["n"],
                "total": self.q1("SELECT count(*) AS n FROM documents WHERE is_deleted=0")["n"],
                "reconcile": self.q1("SELECT count(*) AS n FROM reconcile_events")["n"],
                "ocr_pending": self.q1("SELECT count(*) AS n FROM files WHERE ocr_status IN ('PENDING','RUNNING')")["n"],
                "ocr_running": self.q1("SELECT ocr_progress, document_id FROM files WHERE ocr_status='RUNNING' LIMIT 1"),
                "location_warning": self.location_warning,
                "expiring": self.q1("""SELECT count(*) AS n FROM documents WHERE is_deleted=0 AND validity='CON_HIEU_LUC'
                                       AND expiry_date!='' AND expiry_date>=? AND expiry_date<=?""",
                                    (datetime.date.today().isoformat(),
                                     (datetime.date.today() + datetime.timedelta(days=30)).isoformat()))["n"],
            }
