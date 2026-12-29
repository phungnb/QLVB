"""Phân loại: quy tắc tự xếp thư mục và gợi ý thư mục học từ lịch sử (chỉ gợi ý)."""
import re

from ..constants import RULE_KINDS
from ..core.vnnorm import norm
from ..errors import QlvbError

RISKY = re.compile(r"\((?:[^()\\]|\\.)*[+*}](?:[^()\\]|\\.)*\)\s*[+*{]")


def _risky_regex(pattern):
    """Chặn mẫu dễ gây 'catastrophic backtracking' (nhóm có lượng từ lại bị lặp): (a+)+, (\\w*)*, (x+){2,}."""
    return bool(RISKY.search(pattern))


def _has_phrase(text, phrase):
    return re.search(r"(?<![a-z0-9])" + re.escape(phrase) + r"(?![a-z0-9])", text) is not None


class RoutingMixin:
    def add_rule(self, folder_id, kind, pattern, priority=100):
        if kind not in RULE_KINDS:
            raise QlvbError("Loại quy tắc không hợp lệ")
        pattern = " ".join((pattern or "").split())
        if not pattern or (kind in ("ANY_WORD", "ALL_WORDS") and not re.sub(r"[,;\s]", "", pattern)):
            raise QlvbError("Mẫu quy tắc trống")
        if kind == "REGEX":
            try:
                re.compile(pattern)
            except re.error as e:
                raise QlvbError(f"Biểu thức regex sai: {e}")
            if _risky_regex(pattern):
                raise QlvbError("Biểu thức regex có lượng từ lồng nhau, ví dụ (a+)+, có thể làm treo máy. Hãy viết đơn giản hơn.")
        with self.lock, self.tx():
            if self.folder(folder_id)["is_pool"]:
                raise QlvbError("Không đặt quy tắc vào Bể chứa")
            for r in self.q("SELECT folder_id, kind, pattern FROM routing_rules WHERE folder_id=? AND kind=?", (folder_id, kind)):
                if norm(r["pattern"]) == norm(pattern):
                    return None  # đã có quy tắc y hệt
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

    def _rule_text(self, doc, body=None):
        if body is None:
            body = self.file_text(doc["current_file_id"])[:5000] if doc.get("current_file_id") else ""
        body = body[:5000]
        raw = " ".join([doc.get("summary") or "", doc.get("doc_type") or "", doc.get("issuer") or "", body])
        return raw, norm(raw)

    def match_rule(self, doc, body=None):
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
                raw, text = self._rule_text(doc, body)
            # ANY_WORD/ALL_WORDS: có dấu phẩy/chấm phẩy thì mỗi phần là một cụm khớp nguyên cụm
            # ("hợp đồng, phụ lục" không khớp lẻ tiếng "hop"); không có thì tách theo khoảng trắng ("thép SUS304").
            sep = r"[,;]" if re.search(r"[,;]", p) else r"\s+"
            phrases = [x.strip() for x in re.split(sep, p) if x.strip()]
            if k == "KEYWORD" and p and p in text:
                return r
            if k == "ANY_WORD" and phrases and any(_has_phrase(text, w) for w in phrases):
                return r
            if k == "ALL_WORDS" and phrases and all(_has_phrase(text, w) for w in phrases):
                return r
            if k == "REGEX":
                if _risky_regex(r["pattern"]):
                    continue
                try:
                    if re.search(r["pattern"], raw[:5000], re.I) or re.search(r["pattern"], text[:5000], re.I):
                        return r
                except re.error:
                    pass
        return None

    def suggest_folders(self, doc_id, top=3, min_docs=8):
        """Gợi ý thư mục bằng độ giống TF-IDF với các văn bản đã nằm trong từng thư mục.
        Chỉ gợi ý (không tự chuyển). Thư mục có ít hơn min_docs văn bản bị bỏ qua vì dễ sai."""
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
        return toks + [a + "_" + b for a, b in zip(toks, toks[1:], strict=False)]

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

    def auto_route(self, doc_id):
        with self.lock:
            d = self.get_doc(doc_id)
            r = self.match_rule(d)
            if r:
                # định tuyến tự động khi nạp không ghi mục hoàn tác: nút Hoàn tác là của người dùng
                self._no_undo = True
                try:
                    self.move_docs([doc_id], r["folder_id"])
                finally:
                    self._no_undo = False
                return r["folder_id"]
        return None
