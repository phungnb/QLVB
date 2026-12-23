"""Chỉ mục toàn văn FTS5, tìm kiếm, danh sách, thống kê."""
import datetime
import re
import time
import zlib

from ..constants import RELEVANCE_LIMIT
from ..core.vnnorm import norm

COMPOUND = re.compile(r"\w+(?:[/\-.]\w+)+")


def _with_parts(text):
    """Thêm các phần của từ ghép "125/qd-cty" để gõ "125" hay "qd-cty" cũng tìm ra."""
    parts = set()
    for m in COMPOUND.findall(text[:2_000_000]):
        pieces = re.split(r"[/\-.]", m)
        parts.update(pieces)
        parts.update("-".join(pieces[i:]) for i in range(1, len(pieces)))
    return text + ("\n" + " ".join(sorted(parts)) if parts else "")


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
                         d["signer"] or "", d["notes"] or "", d["received_no"] or "", tags])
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
