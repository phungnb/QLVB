"""Chỉ mục toàn văn FTS5, tìm kiếm, danh sách, thống kê."""
import datetime
import re
import time
import zlib

from ..constants import RELEVANCE_LIMIT, SECRECY
from ..core.vnnorm import fold, nfc, norm
from .query import LABELS, ext_list, parse_date, parse_query, secrecy_key

COMPOUND = re.compile(r"\w+(?:[/\-.]\w+)+")
DUE_LABELS = {"overdue": "Quá hạn", "today": "Hôm nay", "week": "7 ngày tới", "done": "Đã xong",
              "open": "Chưa xử lý"}


def _with_parts(text):
    """Thêm các phần của từ ghép "125/qd-cty" để gõ "125" hay "qd-cty" cũng tìm ra."""
    parts = set()
    for m in COMPOUND.findall(text[:2_000_000]):
        pieces = re.split(r"[/\-.]", m)
        parts.update(pieces)
        parts.update("-".join(pieces[i:]) for i in range(1, len(pieces)))
    return text + ("\n" + " ".join(sorted(parts)) if parts else "")


# Độ mật thực tế của văn bản d trong thư mục f0 (xem FolderMixin.effective_secrecy).
EFFECTIVE_SECRECY = """coalesce(nullif(d.secrecy,''),
    (SELECT fa.secrecy FROM folders fa WHERE fa.secrecy!=''
       AND substr(f0.rel_dir,1,length(fa.rel_dir))=fa.rel_dir
       AND (length(f0.rel_dir)=length(fa.rel_dir) OR substr(f0.rel_dir,length(fa.rel_dir)+1,1)='/')
     ORDER BY length(fa.rel_dir) DESC LIMIT 1), 'KHONG_MAT')"""


class SearchMixin:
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
        if not d:
            return  # văn bản trong thùng rác vẫn giữ chỉ mục để tìm được trong mục Thùng rác
        tags = " ".join(r["name"] for r in self.q(
            "SELECT t.name FROM tags t JOIN doc_tags dt ON dt.tag_id=t.id WHERE dt.document_id=?", (doc_id,)))
        meta = " ".join([d["stt"], d["doc_number"] or "", d["doc_type"] or "", d["summary"] or "", d["issuer"] or "",
                         d["signer"] or "", d["notes"] or "", d["received_no"] or "", d.get("sent_no") or "", d.get("assignee") or "", tags])
        body = self.file_text(d["current_file_id"]) if d["current_file_id"] else ""
        self.db.execute("INSERT INTO docs_fts(rowid,meta,body) VALUES(?,?,?)",
                        (doc_id, _with_parts(norm(meta)), _with_parts(norm(body))))

    def reindex_all(self):
        with self.lock, self.tx():
            self.db.execute("DELETE FROM docs_fts")
            for r in self.q("SELECT id FROM documents"):
                self._reindex(r["id"])

    @staticmethod
    def to_match(q):
        """Chuyển chữ người dùng gõ thành biểu thức FTS5 an toàn: mọi từ đặt trong ngoặc kép (không có toán tử),
        cụm trong ngoặc kép giữ nguyên cụm, từ cuối cùng tìm theo tiền tố khi đang gõ dở ("nghiem th")."""
        out = []
        for ph in re.findall(r'"([^"]+)"', q):
            toks = re.findall(r"[\w/\-.]+", norm(ph))
            if toks:
                out.append('"' + " ".join(toks) + '"')
        rest = re.sub(r'"[^"]*"', " ", q)
        toks = []
        for t in re.findall(r"[\w/\-.]+\*?", norm(rest)):
            star = t.endswith("*")
            t = t.rstrip("*").strip(".-/_")
            if t:
                toks.append([t, star])
        if toks and not q.endswith((" ", '"')) and len(toks[-1][0]) >= 2:
            toks[-1][1] = True
        out += [f'"{t}"' + ("*" if star else "") for t, star in toks]
        return " ".join(out)

    def list_docs(self, folder_id=None, q="", sort="new", validity=None, flow=None, year=None, tag=None,
                  trash=False, recursive=True, limit=200, offset=0, unclassified=False, state=None, expiring_days=None,
                  date_from=None, date_to=None, doc_type=None, issuer=None, signer=None, doc_number=None, ext=None,
                  secrecy=None, due=None):
        text, qf, query_errors = parse_query(q or "")
        # bộ lọc gõ trong ô tìm (loai:..., tu:...) cộng dồn với bộ lọc chọn trên giao diện
        explicit = {"date_from": date_from, "date_to": date_to, "doc_type": doc_type, "issuer": issuer,
                    "signer": signer, "doc_number": doc_number, "ext": ext, "year": year, "tag": tag,
                    "secrecy": secrecy, "due": due}
        for k, v in explicit.items():
            if k in ("date_from", "date_to") and v:
                d = parse_date(v, end=k == "date_to")
                if not d:
                    query_errors.append(f"Không hiểu ngày “{v}”")
                    continue
                v = d.isoformat()
            if v not in (None, ""):
                qf.setdefault(k, str(v))
        where, args = ["d.is_deleted=?"], [1 if trash else 0]
        if folder_id and not trash:
            ids = self.subfolder_ids(folder_id) if recursive else [folder_id]
            where.append(f"d.folder_id IN ({','.join('?' * len(ids))})"); args += ids
        if unclassified:
            where.append("d.folder_id=?"); args.append(self.pool_id)
        if "secrecy" in qf:
            k = qf["secrecy"] if qf["secrecy"] in SECRECY else secrecy_key(qf["secrecy"])
            if k:
                qf["secrecy"] = k
                where.append(f"{EFFECTIVE_SECRECY}=?"); args.append(k)
            else:  # gõ sai độ mật (mat:...) thì không hiện gì, kèm lỗi ở query_errors
                if not any("độ mật" in e for e in query_errors):
                    query_errors.append(f"Không hiểu độ mật “{qf['secrecy']}” (gõ một trong: " +
                                        ", ".join(SECRECY.values()) + ")")
                where.append("1=0")
        if validity:
            where.append("d.validity=?"); args.append(validity)
        if flow:
            where.append("d.flow=?"); args.append(flow)
        if qf.get("year"):
            where.append("substr(d.doc_date,1,4)=?"); args.append(str(qf["year"]))
        if qf.get("tag"):
            where.append("d.id IN (SELECT dt.document_id FROM doc_tags dt JOIN tags t ON t.id=dt.tag_id WHERE vn(t.name)=?)")
            args.append(norm(qf["tag"]).lstrip("#"))
        if qf.get("date_from"):
            where.append("d.doc_date!='' AND d.doc_date>=?"); args.append(qf["date_from"])
        if qf.get("date_to"):
            where.append("d.doc_date!='' AND d.doc_date<=?"); args.append(qf["date_to"])
        for key in ("doc_type", "issuer", "signer", "doc_number"):
            if qf.get(key):
                # "có chứa", không dấu, không phân biệt hoa thường; % và _ người dùng gõ là chữ thường
                pat = norm(qf[key]).strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
                if key == "doc_number":  # số ký hiệu: chứa ở bất kỳ đâu ("125" khớp "125/QĐ-CTY")
                    where.append(f"vn(d.{key}) LIKE ? ESCAPE '\\'"); args.append(f"%{pat}%")
                else:  # tên người, cơ quan, loại: khớp từ đầu một từ, để "An" không khớp "Văn"
                    where.append(f"(vn(d.{key}) LIKE ? ESCAPE '\\' OR vn(d.{key}) LIKE ? ESCAPE '\\')")
                    args += [f"{pat}%", f"% {pat}%"]
        if qf.get("ext"):
            exts = ext_list(qf["ext"])
            where.append(f"lower(f.ext) IN ({','.join('?' * len(exts))})"); args += exts
        if state:
            where.append("f.state=?"); args.append(state)
        if qf.get("due"):
            today = datetime.date.today()
            t, week = today.isoformat(), (today + datetime.timedelta(days=7)).isoformat()
            due_sql = {
                "overdue": ("d.due_date!='' AND d.due_date<? AND d.task_status='CHUA_XU_LY'", [t]),
                "today": ("d.due_date=? AND d.task_status='CHUA_XU_LY'", [t]),
                "week": ("d.due_date!='' AND d.due_date>=? AND d.due_date<=? AND d.task_status='CHUA_XU_LY'", [t, week]),
                "done": ("d.task_status='DA_XONG'", []),
                "open": ("d.task_status='CHUA_XU_LY'", []),
            }.get(qf["due"])
            if due_sql:
                where.append(due_sql[0]); args += due_sql[1]
            elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", qf["due"]):
                where.append("d.due_date=?"); args.append(qf["due"])
            else:
                query_errors.append(f"Không hiểu hạn xử lý “{qf['due']}”")
        if expiring_days:
            today = datetime.date.today()
            where.append("d.expiry_date!='' AND d.expiry_date>=? AND d.expiry_date<=? AND d.validity='CON_HIEU_LUC'")
            args += [today.isoformat(), (today + datetime.timedelta(days=int(expiring_days))).isoformat()]
        match = self.to_match(text) if text else ""
        cols = f"""d.id, d.stt, d.doc_number, d.doc_type, d.flow, d.doc_date, d.summary, d.issuer, d.validity, d.expiry_date,
                  d.secrecy, {EFFECTIVE_SECRECY} AS effective_secrecy, d.due_date, d.task_status, d.assignee,
                  d.received_no, d.sent_no, d.folder_id, d.updated_at, d.deleted_at, f.ext, f.state AS file_state, f.ocr_status, f.ocr_progress,
                  f.id AS file_id, f.ext_path IS NOT NULL AS is_external"""
        base_from = "documents d JOIN folders f0 ON f0.id=d.folder_id LEFT JOIN files f ON f.id=d.current_file_id"
        fts_from = ("docs_fts JOIN documents d ON d.id=docs_fts.rowid JOIN folders f0 ON f0.id=d.folder_id "
                    "LEFT JOIN files f ON f.id=d.current_file_id")
        with self.lock:
            t0 = time.perf_counter()
            if match:
                total = self.db.execute(
                    f"""SELECT count(*) FROM {fts_from}
                        WHERE docs_fts MATCH ? AND {' AND '.join(where)}""", (match, *args)).fetchone()[0]
                use_rel = sort == "rel" and total <= RELEVANCE_LIMIT
                order = ("bm25(docs_fts, 4.0, 1.0)" if use_rel
                         else "d.due_date ASC, d.id DESC" if qf.get("due") else "d.doc_date DESC, d.id DESC")
                rows = self.q(f"""SELECT {cols} FROM {fts_from}
                                  WHERE docs_fts MATCH ? AND {' AND '.join(where)}
                                  ORDER BY {order} LIMIT ? OFFSET ?""", (match, *args, limit, offset))
                sort_used = "rel" if use_rel else "new"
            else:
                total = self.db.execute(f"SELECT count(*) FROM {base_from} WHERE {' AND '.join(where)}", args).fetchone()[0]
                order = ("d.deleted_at DESC" if trash
                         else "d.due_date ASC, d.id DESC" if qf.get("due") else "d.doc_date DESC, d.id DESC")
                rows = self.q(f"SELECT {cols} FROM {base_from} WHERE {' AND '.join(where)} ORDER BY {order} LIMIT ? OFFSET ?",
                              (*args, limit, offset))
                sort_used = "new"
            if match:
                terms = self.match_terms(match)
                for r in rows:
                    hit = self._snippet(r, terms)
                    r["snippet"], r["snippet_page"] = (hit["text"], hit["page"]) if hit else ("", None)
            ms = round((time.perf_counter() - t0) * 1000, 1)
        return {"total": total, "rows": rows, "sort_used": sort_used, "ms": ms,
                "relevance_disabled": bool(match) and sort == "rel" and sort_used == "new",
                "filters": [{"key": k, "label": LABELS[k],
                             "value": SECRECY.get(v, v) if k == "secrecy" else DUE_LABELS.get(v, v) if k == "due" else v}
                            for k, v in qf.items() if not (k == "secrecy" and v not in SECRECY)],
                "query_errors": query_errors, "text": text}

    @staticmethod
    def match_terms(match):
        return [t.strip('"*') for t in re.findall(r'"[^"]+"\*?', match)]

    @staticmethod
    def _term_sets(terms):
        """Người dùng gõ "bao tri" (không ngoặc kép) thường muốn cả cụm: ưu tiên tìm vị trí cả cụm,
        không có cụm mới tô từng từ riêng lẻ."""
        words = [t for t in terms if " " not in t]
        phrases = [t for t in terms if " " in t]
        if len(words) > 1:
            return [phrases + [" ".join(words)], terms]
        return [terms]

    @staticmethod
    def _term_re(terms):
        """Biểu thức tìm vị trí trong văn bản đã chuẩn hóa: đầu từ khớp, cụm nhiều từ cho phép xuống dòng/sang trang."""
        parts = [r"\s+".join(re.escape(w) for w in t.split()) for t in sorted(set(terms), key=len, reverse=True) if t]
        return re.compile(r"(?<![a-z0-9])(?:" + "|".join(parts) + ")") if parts else None

    @staticmethod
    def _cut(body, a, b, width):
        s, e = max(0, a - width), min(len(body), b + width)
        # không cắt lấn sang trang khác: đoạn trích ghi "Trang 3" thì chỉ chứa chữ của trang 3
        pf = body.rfind("\f", s, a)
        if pf >= 0:
            s = pf + 1
        nf = body.find("\f", b, e)
        if nf >= 0:
            e = nf
        clean = lambda x: re.sub(r"\s+", " ", x)
        return (("…" if s and body[s - 1] != "\f" else "") + clean(body[s:a]) + "[[" + clean(body[a:b]) + "]]" + clean(body[b:e])
                + ("…" if e < len(body) and body[e] != "\f" else ""))

    def _snippet(self, row, terms, width=70):
        if not row.get("file_id"):
            return None
        body = nfc(self.file_text(row["file_id"])[:60000])
        fb = fold(body)
        m = None
        for ts in self._term_sets(terms):
            rx = self._term_re(ts)
            m = rx.search(fb) if rx else None
            if m:
                break
        if not m:
            return None
        page = body.count("\f", 0, m.start()) + 1 if "\f" in body else None
        return {"text": self._cut(body, m.start(), m.end(), width), "page": page}

    def _page_texts(self, f):
        """Trang của tệp PDF có lớp chữ, đọc trực tiếp khi văn bản đã lưu chưa có dấu ngắt trang (nạp trước bản 0.4)."""
        try:
            import pypdfium2 as pdfium
            pdf = pdfium.PdfDocument(self.abs_path(f))
        except Exception:
            return None
        try:
            out = []
            for i in range(min(len(pdf), 2000)):
                page = pdf[i]; tp = page.get_textpage()
                out.append(tp.get_text_range() or ""); tp.close(); page.close()
            return out
        finally:
            pdf.close()

    def hits(self, doc_id, q, limit=100, width=60):
        """Mọi vị trí từ khóa xuất hiện trong tệp hiện hành của văn bản, kèm số trang nếu là PDF."""
        text, _, _ = parse_query(q or "")
        match = self.to_match(text) if text else ""
        terms = self.match_terms(match) if match else []
        with self.lock:
            d = self.get_doc(doc_id)
            f = self.q1("SELECT * FROM files WHERE id=?", (d["current_file_id"],)) if d.get("current_file_id") else None
            body = nfc(self.file_text(f["id"])) if f else ""
        if not terms or not f:
            return {"terms": terms, "hits": [], "total": 0, "paged": False}
        if "\f" not in body and (f["ext"] or "").lower() == ".pdf":
            pages = self._page_texts(f)
            if pages and sum(len(p.strip()) for p in pages) >= len(body.strip()) * 0.8:
                body = nfc("\f".join(pages))
        paged = "\f" in body
        fb = fold(body)
        for ts in self._term_sets(terms):
            rx = self._term_re(ts)
            if rx and rx.search(fb):
                terms = ts
                break
        out, total = [], 0
        for m in (rx.finditer(fb) if rx else ()):
            total += 1
            if len(out) < limit:
                page = body.count("\f", 0, m.start()) + 1 if paged else None
                out.append({"page": page, "text": self._cut(body, m.start(), m.end(), width)})
        return {"terms": terms, "hits": out, "total": total, "paged": paged}

    def stats(self):
        today = datetime.date.today()
        t, week = today.isoformat(), (today + datetime.timedelta(days=7)).isoformat()
        with self.lock:
            def task_count(cond, args):
                return self.q1(f"""SELECT count(*) AS n FROM documents WHERE is_deleted=0
                                   AND task_status='CHUA_XU_LY' AND {cond}""", args)["n"]
            return {
                "tasks": {
                    "overdue": task_count("due_date!='' AND due_date<?", (t,)),
                    "today": task_count("due_date=?", (t,)),
                    "week": task_count("due_date!='' AND due_date>=? AND due_date<=?", (t, week)),
                },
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
