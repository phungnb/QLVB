"""Văn bản: nạp tệp, STT, phiên bản, quét ổ đĩa, sửa thông tin, đổi tên tệp, chuyển thư mục an toàn (pending_ops)."""
import datetime
import json
import logging
import os
import re
import shutil
import sys

from ..constants import DATE_FIELDS, EDITABLE, FLOWS, SECRECY, TASK_STATUS, VALIDITY
from ..core.paths import MAX_FULL_PATH, build_filename, file_ext, is_junk
from ..core.utils import now_iso, sha256_file
from ..core.vnnorm import norm
from ..errors import QlvbError
from .extract import IMAGE_EXT, extract, suggest_due, suggest_meta

SYSTEM_DIRS = {"system volume information", "node_modules", "__pycache__", "windows", "program files",
               "program files (x86)", "programdata", "appdata", "recovery", "config.msi"}

log = logging.getLogger(__name__)


def _valid_date(v):
    try:
        d = datetime.date.fromisoformat(str(v).strip())
    except ValueError:
        raise QlvbError(f"Ngày không hợp lệ: {v} (cần dạng YYYY-MM-DD và là ngày có thật)")
    if not 1900 <= d.year <= 2100:
        raise QlvbError(f"Năm {d.year} không hợp lý")
    return d.isoformat()


REGISTER_FIELD = {"DEN": "received_no", "DI": "sent_no"}
REGISTER_LABEL = {"DEN": "Số đến", "DI": "Số đi"}


def _register_year(flow, doc):
    """Năm của sổ: văn bản đến theo ngày đến, văn bản đi theo ngày văn bản;
    thiếu ngày chính thì lấy ngày còn lại, không có ngày nào thì năm nay."""
    keys = ("received_date", "doc_date") if flow == "DEN" else ("doc_date", "received_date")
    for k in keys:
        v = str(doc.get(k) or "")
        if len(v) >= 4 and v[:4].isdigit() and 1900 <= int(v[:4]) <= 2100:
            return int(v[:4])
    return datetime.date.today().year


def _same_register_no(a, b):
    a, b = str(a or "").strip(), str(b or "").strip()
    if a.isdigit() and b.isdigit():
        return int(a) == int(b)  # "001" và "1" là cùng một số sổ
    return a == b


class DocumentMixin:
    def _register_max_existing(self, flow, year):
        """Số lớn nhất đang có trong sổ chiều/năm này (kể cả văn bản ở Thùng rác và văn bản
        đã đổi chiều nhưng còn giữ số cũ) — để khởi tạo bộ đếm từ dữ liệu cũ nhập tay."""
        field = REGISTER_FIELD[flow]
        best = 0
        for r in self.q(f"SELECT {field} AS no, doc_date, received_date FROM documents WHERE {field}!=''"):
            if str(r["no"]).strip().isdigit() and _register_year(flow, r) == year:
                best = max(best, int(str(r["no"]).strip()))
        return best

    def _bump_register_counter(self, flow, year, no):
        if str(no).strip().isdigit():
            self.db.execute(
                """INSERT INTO register_counters(flow,year,last_no) VALUES(?,?,?)
                   ON CONFLICT(flow,year) DO UPDATE SET last_no=max(last_no, excluded.last_no)""",
                (flow, year, int(str(no).strip())))

    def _next_register_no(self, flow, year):
        """Cấp số sổ tiếp theo. Bộ đếm chỉ tăng nên số của văn bản đã xóa vĩnh viễn
        không bao giờ được cấp lại; số sửa tay lớn hơn bộ đếm cũng được tính vào."""
        row = self.q1("SELECT last_no FROM register_counters WHERE flow=? AND year=?", (flow, year))
        n = max(row["last_no"] if row else 0, self._register_max_existing(flow, year)) + 1
        self.db.execute(
            """INSERT INTO register_counters(flow,year,last_no) VALUES(?,?,?)
               ON CONFLICT(flow,year) DO UPDATE SET last_no=excluded.last_no""", (flow, year, n))
        return str(n)

    def _check_register_dup(self, flow, year, no, exclude_id=None):
        field = REGISTER_FIELD[flow]
        for r in self.q(f"""SELECT id, stt, {field} AS no, doc_date, received_date FROM documents
                            WHERE flow=? AND {field}!=''""", (flow,)):
            if r["id"] != exclude_id and _register_year(flow, r) == year and _same_register_no(r["no"], no):
                raise QlvbError(f"{REGISTER_LABEL[flow]} {str(no).strip()} năm {year} đã dùng cho văn bản "
                                f"{r['stt']}. Hãy chọn số khác.")

    def _next_stt(self, year=None):
        year = year or datetime.date.today().year
        row = self.q1("SELECT last_no FROM stt_counters WHERE year=?", (year,))
        n = (row["last_no"] if row else 0) + 1
        self.db.execute("INSERT INTO stt_counters(year,last_no) VALUES(?,?) ON CONFLICT(year) DO UPDATE SET last_no=excluded.last_no",
                        (year, n))
        return f"{year}-{n:04d}"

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

    def import_file(self, src, mode="COPY", folder_id=None, meta=None, skip_dup=True, route=True):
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
        # gợi ý hạn xử lý từ nội dung; giá trị người dùng nhập (meta) luôn thắng, không ghi đè
        due = suggest_due(text, base=m.get("doc_date"))
        if due:
            m["due_date"] = due
        m.update({k: v for k, v in (meta or {}).items() if k in EDITABLE and v})
        if m.get("flow") and m["flow"] not in FLOWS:
            raise QlvbError("Luồng văn bản không hợp lệ (chỉ Đến, Đi hoặc Nội bộ)")
        for k in ("received_no", "sent_no"):
            if m.get(k):
                m[k] = " ".join(str(m[k]).split())[:200]
        ext = file_ext(name)
        st = os.stat(src)
        with self.lock:
            fid_folder = folder_id or self.pool_id
            folder = self.folder(fid_folder)
            with self.tx():
                if m.get("flow") in REGISTER_FIELD:
                    flow = m["flow"]
                    field = REGISTER_FIELD[flow]
                    year = _register_year(flow, m)
                    if m.get(field):
                        self._check_register_dup(flow, year, m[field])
                        self._bump_register_counter(flow, year, m[field])
                    else:
                        m[field] = self._next_register_no(flow, year)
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
            # định tuyến tự động nếu nạp vào Bể chứa (route=False khi người dùng đã chọn thư mục từng dòng)
            routed = None
            if route and folder["is_pool"]:
                routed = self.auto_route(doc_id)
        return {"status": "ADDED", "document_id": doc_id, "stt": stt, "path": src, "routed_to": routed,
                "ocr": ocr}

    def add_version(self, doc_id, src, note=""):
        """Thêm phiên bản tệp mới cho văn bản (bản sửa, bản ký). Bản cũ giữ nguyên trên đĩa."""
        src = os.path.abspath(src)
        if not os.path.isfile(src):
            raise QlvbError("Không tìm thấy tệp (hoặc đó là thư mục), hãy chọn một tệp")
        sha = sha256_file(src)
        with self.lock:
            dup = self.find_by_sha(sha)
            if dup:
                raise QlvbError(f"Tệp này đã có trong kho (STT {dup['stt']})")
            doc = self.get_doc(doc_id)
            folder = self.folder(doc["folder_id"])
        text, needs_ocr, _ = extract(src)
        ext = file_ext(src)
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

    def scan_plan(self, target, mode="COPY", exts=None):
        """Dry-run: không ghi gì vào kho. Băm từng tệp để báo trùng chính xác."""
        raw = (target or "").strip()
        if not raw or not os.path.isabs(raw) or re.fullmatch(r"[A-Za-z]:", raw):
            raise QlvbError("Hãy chọn một thư mục cụ thể (đường dẫn đầy đủ, ví dụ D:\\Tai lieu cu)")
        target = os.path.abspath(raw)
        if not os.path.isdir(target):
            raise QlvbError("Thư mục không tồn tại")
        sysdrive = os.environ.get("SystemDrive", "C:") + "\\"
        if sys.platform == "win32" and os.path.normcase(target) == os.path.normcase(sysdrive):
            raise QlvbError("Không quét cả ổ hệ thống. Hãy chọn thư mục chứa tài liệu, ví dụ C:\\Users\\ten\\Documents")
        vault_abs = os.path.normcase(self.vault)
        if os.path.normcase(target).startswith(vault_abs):
            raise QlvbError("Không quét chính kho của phần mềm")
        exts = {e.lower() if e.startswith(".") else "." + e.lower() for e in (exts or [])}
        items, junk, dup, seen = [], 0, 0, {}
        # Không quét vào chính phần mềm (kho, sao lưu, sổ đã xuất, nhật ký) và thư mục hệ thống,
        # kể cả khi người dùng chọn cả ổ D:\ chứa thư mục QLVB.
        own = {os.path.normcase(self.root)}
        app_home = os.path.dirname(self.root)
        if os.path.isfile(os.path.join(app_home, "QLVB.exe")):
            own.add(os.path.normcase(app_home))
        for dp, dn, fn in os.walk(target):
            dn[:] = [d for d in dn if not d.startswith((".", "$", "~")) and d.lower() not in SYSTEM_DIRS
                     and os.path.normcase(os.path.join(dp, d)) not in own]
            if os.path.normcase(dp) in own:
                continue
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
            d["effective_secrecy"] = self.effective_secrecy(d)
            d["history"] = self.q("SELECT action, detail, created_at FROM audit_logs WHERE document_id=? ORDER BY id DESC LIMIT 30", (doc_id,))
            d["same_number"] = []
            key = norm(d["doc_number"] or "").replace(" ", "")
            if key:
                for o in self.q("SELECT id, stt, doc_number, summary FROM documents WHERE id!=? AND is_deleted=0 AND doc_number!=''",
                                (doc_id,)):
                    if norm(o["doc_number"]).replace(" ", "") == key:
                        d["same_number"].append(o)
        return d

    def update_docs(self, ids, fields):
        fields = {k: (v if v is not None else "") for k, v in fields.items() if k in EDITABLE}
        if "validity" in fields and fields["validity"] not in VALIDITY:
            raise QlvbError("Trạng thái hiệu lực không hợp lệ")
        if "flow" in fields and fields["flow"] not in FLOWS:
            raise QlvbError("Luồng văn bản không hợp lệ")
        if "task_status" in fields and fields["task_status"] not in TASK_STATUS:
            raise QlvbError("Trạng thái xử lý không hợp lệ (Chưa xử lý hoặc Đã xong)")
        if "secrecy" in fields:
            fields["secrecy"] = str(fields["secrecy"] or "").strip()
            if fields["secrecy"] and fields["secrecy"] not in SECRECY:
                raise QlvbError("Độ mật không hợp lệ (chọn một trong: " + ", ".join(SECRECY.values()) +
                                ", hoặc để trống để kế thừa từ thư mục)")
        for k in DATE_FIELDS:
            if fields.get(k):
                fields[k] = _valid_date(fields[k])
        for k in ("doc_number", "doc_type", "issuer", "signer", "received_no", "sent_no", "assignee"):
            if k in fields:
                fields[k] = " ".join(str(fields[k]).split())[:200]  # bỏ xuống dòng, dấu cách thừa
        if "summary" in fields:
            fields["summary"] = " ".join(str(fields["summary"]).split())[:2000]
        if not fields:
            return
        with self.lock:
            # ghi giá trị cũ từng trường/văn bản trước khi sửa, để hoàn tác quay lại đúng như cũ
            old_items = []
            for i in ids:
                cur = self.get_doc(i)
                old = {k: cur.get(k) or "" for k in fields if (cur.get(k) or "") != fields[k]}
                if "flow" in fields and "flow" in old:
                    # đổi chiều có thể tự cấp số đến/đi: hoàn tác phải trả cả số về như cũ
                    old.update({k: cur.get(k) or "" for k in ("received_no", "sent_no") if k not in fields})
                if old:
                    old_items.append({"id": i, "fields": old})
            undo_id = self._record_undo("update", {"items": old_items},
                                        f"Sửa thông tin {len(old_items)} văn bản") if old_items else None
            today = datetime.date.today().isoformat()
            was_expired_by_date = set()
            try:
                self._update_docs_tx(ids, fields, today, was_expired_by_date)
            except Exception:
                self._prune_undo(undo_id, None)
                raise

    def _update_docs_tx(self, ids, fields, today, was_expired_by_date):
        with self.tx():
            for i in ids:
                cur_doc = self.get_doc(i)
                if cur_doc.get("expiry_date") and cur_doc["expiry_date"] < today:
                    was_expired_by_date.add(i)
                eff = fields.get("effective_date", cur_doc.get("effective_date")) or ""
                exp = fields.get("expiry_date", cur_doc.get("expiry_date")) or ""
                if eff and exp and exp < eff:
                    raise QlvbError(f"Ngày hết hiệu lực ({exp}) trước ngày có hiệu lực ({eff}) ở văn bản {cur_doc['stt']}")
                eff = dict(cur_doc)
                eff.update(fields)
                doc_fields = dict(fields)  # riêng từng văn bản: số cấp tự động không lan sang văn bản sau
                if eff.get("flow") in REGISTER_FIELD:
                    flow = eff["flow"]
                    field = REGISTER_FIELD[flow]
                    year = _register_year(flow, eff)
                    if not str(eff.get(field) or "").strip() and "flow" in fields and not self._undoing:
                        # đổi chiều (hoặc đặt lại chiều) mà số còn trống: cấp số tự động
                        eff[field] = self._next_register_no(flow, year)
                        doc_fields[field] = eff[field]
                    elif str(eff.get(field) or "").strip() and \
                            {"flow", field, "doc_date", "received_date"} & fields.keys():
                        self._check_register_dup(flow, year, eff[field], exclude_id=i)
                        self._bump_register_counter(flow, year, eff[field])
                sets = ",".join(f"{k}=?" for k in doc_fields)
                self.db.execute(f"UPDATE documents SET {sets}, updated_at=? WHERE id=?",
                                (*doc_fields.values(), now_iso(), i))
                self._reindex(i)
                self.audit("UPDATE", i, **doc_fields)
                if "secrecy" in fields and (cur_doc.get("secrecy") or "") != fields["secrecy"]:
                    self.audit("SECRECY_CHANGE", i, old=cur_doc.get("secrecy") or "", new=fields["secrecy"])
        if {"doc_number", "summary"} & fields.keys():
            for i in ids:
                try:
                    self.sync_filename(i)
                except QlvbError as e:
                    # thông tin đã lưu; chỉ tên tệp chưa đổi được vì tệp đang mở. Lần sửa sau sẽ đổi lại.
                    log.info("Chưa đổi tên tệp của văn bản %s: %s", i, e)
        if "expiry_date" in fields:
            if "validity" not in fields and (not fields["expiry_date"] or
                                             fields["expiry_date"] >= datetime.date.today().isoformat()):
                # gia hạn / bỏ hạn: văn bản tự hết hiệu lực trước đó được trả lại 'Còn hiệu lực'
                # (trừ khi bị văn bản khác bãi bỏ)
                with self.tx():
                    for i in was_expired_by_date:
                        self.db.execute("""UPDATE documents SET validity='CON_HIEU_LUC' WHERE id=? AND validity='HET_HIEU_LUC'
                            AND NOT EXISTS (SELECT 1 FROM relations WHERE to_doc=? AND kind='BAI_BO')""", (i, i))
            self.expire_due()

    def mark_done(self, ids):
        """Đánh dấu Đã xong: văn bản biến khỏi danh sách việc cần xử lý, có ghi nhật ký.
        Đã xong từ trước hoặc đang ở Thùng rác thì bỏ qua, đếm vào skipped."""
        if not ids:
            raise QlvbError("Chưa chọn văn bản nào")
        done = skipped = 0
        with self.lock, self.tx():
            for i in ids:
                d = self.get_doc(i)
                if d["is_deleted"] or d.get("task_status") == "DA_XONG":
                    skipped += 1
                    continue
                self.db.execute("UPDATE documents SET task_status='DA_XONG', updated_at=? WHERE id=?",
                                (now_iso(), i))
                self.audit("TASK_DONE", i, due_date=d.get("due_date") or "")
                done += 1
        return {"done": done, "skipped": skipped}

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

    def _relocate(self, moves):
        """Chuyển cả nhóm tệp của một văn bản: một tệp hỏng (đang mở) thì trả các tệp đã chuyển về chỗ cũ,
        để dữ liệu và tệp trên đĩa không bao giờ lệch nhau. moves = [(file_row, dst_rel)]."""
        done = []
        try:
            for f, dst in moves:
                if dst == f["rel_path"]:
                    continue
                self._move_file(f, dst)
                done.append((f["id"], f["rel_path"]))
        except QlvbError:
            for fid, old in reversed(done):
                try:
                    self._move_file(self.q1("SELECT * FROM files WHERE id=?", (fid,)), old)
                except QlvbError:
                    log.exception("Không trả được tệp %s về %s", fid, old)
            raise

    @staticmethod
    def _batch_result(ok, errors, verb):
        if errors:
            head = f"Đã {verb} {ok} văn bản. " if ok else ""
            raise QlvbError(head + f"Chưa {verb} được {len(errors)}: " + errors[0])
        return ok

    def _move_file(self, f, dst_rel):
        """Di chuyển một tệp trong kho có nhật ký (pending_ops). Gọi khi đang giữ self.lock."""
        with self.tx():
            self.db.execute("INSERT INTO pending_ops(op,file_id,src,dst) VALUES('MOVE',?,?,?)", (f["id"], f["rel_path"], dst_rel))
        src = os.path.join(self.vault, *f["rel_path"].split("/"))
        dst = os.path.join(self.vault, *dst_rel.split("/"))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        if os.path.exists(src):
            try:
                os.replace(src, dst)
            except OSError:
                with self.tx():
                    self.db.execute("DELETE FROM pending_ops WHERE op='MOVE' AND file_id=?", (f["id"],))
                raise QlvbError(f"Tệp {os.path.basename(src)} đang mở (Word, Excel, PDF...). Hãy đóng tệp rồi thử lại.")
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
            # ghi thư mục cũ từng văn bản trước khi chuyển, để hoàn tác đưa về đúng chỗ
            items = [{"id": d["id"], "folder_id": d["folder_id"]} for d in (self.get_doc(i) for i in ids)
                     if not d["is_deleted"] and d["folder_id"] != folder_id]
            undo_id = self._record_undo(
                "move", {"items": items},
                f"Chuyển {len(items)} văn bản vào thư mục “{folder['name']}”") if items else None
            ok, errors, done = 0, [], set()
            for i in ids:
                d = self.get_doc(i)
                if d["is_deleted"]:
                    continue
                d["folder_id"] = folder_id
                files = self.q("SELECT * FROM files WHERE document_id=? AND rel_path IS NOT NULL", (i,))
                try:  # chuyển tệp trước, ghi dữ liệu sau: tệp đang mở thì văn bản giữ nguyên thư mục cũ
                    self._relocate([(f, self._target_name(d, folder["rel_dir"], f["ext"], f["version_no"],
                                                          exclude_file_id=f["id"])) for f in files])
                except QlvbError as e:
                    errors.append(str(e)); continue
                with self.tx():
                    self.db.execute("UPDATE documents SET folder_id=?, updated_at=? WHERE id=?", (folder_id, now_iso(), i))
                    self.audit("MOVE", i, to=folder["rel_dir"])
                ok += 1; done.add(i)
            # chỉ hoàn tác những văn bản đã chuyển được (tệp đang mở thì văn bản giữ thư mục cũ)
            kept = [it for it in items if it["id"] in done]
            self._prune_undo(undo_id, {"items": kept} if kept else None,
                             f"Chuyển {len(kept)} văn bản vào thư mục “{folder['name']}”")
            if save_rule and save_rule.get("pattern"):
                self.add_rule(folder_id, save_rule.get("kind", "NUMBER_CONTAINS"), save_rule["pattern"])
            self._batch_result(ok, errors, "chuyển")
