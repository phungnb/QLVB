"""Bể chứa tự phân loại: thả cả loạt tệp, máy gợi ý ngành/cấp gửi/loại và thư mục đích kèm lý do.

Chỉ gợi ý: người dùng sửa được từng dòng trước khi bấm "Lưu tất cả". Tệp trùng (SHA-256)
tự loại cả khi trùng trong đợt lẫn trùng với kho. Hoàn tác cả đợt đưa văn bản vào Thùng rác,
không xóa hẳn tệp. Bộ từ khóa là dữ liệu sửa được, lưu ở meta 'pool_classify'.
"""
import copy
import json
import os
import re

from ..core.paths import is_junk
from ..core.utils import sha256_file
from ..core.vnnorm import norm
from ..errors import QlvbError
from .extract import extract, suggest_meta

META_KEY = "pool_classify"
GROUPS = ("nganh", "cap_gui", "loai")
GROUP_LABELS = {"nganh": "ngành", "cap_gui": "cấp gửi", "loai": "loại văn bản"}
MAX_PATHS = 2000

DEFAULT_SETTINGS = {
    "nganh": [
        {"name": "Đảng ủy", "keywords": ["đảng ủy", "chi bộ", "đảng viên", "cấp ủy", "kết nạp đảng"]},
        {"name": "Chính quyền", "keywords": ["ủy ban nhân dân", "ubnd", "hội đồng nhân dân", "hdnd", "chính quyền"]},
        {"name": "Tuyên huấn", "keywords": ["tuyên huấn", "tuyên truyền", "ban tuyên giáo", "học tập nghị quyết"]},
        {"name": "Đoàn thể", "keywords": ["đoàn thanh niên", "hội phụ nữ", "mặt trận tổ quốc", "hội cựu chiến binh",
                                         "hội nông dân", "công đoàn"]},
        {"name": "An ninh - Quốc phòng", "keywords": ["công an", "quân sự", "quốc phòng", "dân quân", "an ninh trật tự"]},
        {"name": "Giáo dục", "keywords": ["giáo dục", "trường học", "học sinh", "năm học"]},
        {"name": "Y tế", "keywords": ["y tế", "trạm y tế", "bệnh viện", "khám chữa bệnh"]},
    ],
    "cap_gui": [
        {"name": "Cấp trên", "keywords": ["tỉnh ủy", "thành ủy", "ủy ban nhân dân tỉnh", "ủy ban nhân dân thành phố",
                                          "hội đồng nhân dân tỉnh"]},
        {"name": "Huyện", "keywords": ["huyện ủy", "ủy ban nhân dân huyện", "hội đồng nhân dân huyện",
                                       "ubnd huyện"]},
        {"name": "Xã", "keywords": ["đảng ủy xã", "ủy ban nhân dân xã", "hội đồng nhân dân xã", "ubnd xã",
                                    "ủy ban nhân dân thị trấn", "đảng ủy thị trấn"]},
    ],
    "loai": [
        {"name": n, "keywords": [n.lower()]} for n in
        ("Quyết định", "Công văn", "Thông báo", "Báo cáo", "Tờ trình", "Biên bản", "Kế hoạch", "Nghị quyết",
         "Chỉ thị", "Hướng dẫn", "Giấy mời", "Hợp đồng", "Quy định", "Quy chế", "Phụ lục")
    ],
}


def _clean_settings(data):
    """Kiểm và chuẩn hóa bộ từ khóa người dùng gửi lên. Sai thì báo tiếng Việt, không lưu."""
    if not isinstance(data, dict):
        raise QlvbError("Bộ từ khóa phân loại không hợp lệ")
    unknown = set(data) - set(GROUPS)
    if unknown:
        raise QlvbError(f"Nhóm từ khóa không hợp lệ: {', '.join(sorted(unknown))} (chỉ có ngành, cấp gửi, loại văn bản)")
    out = {}
    for g in GROUPS:
        rows = data.get(g, [])
        if not isinstance(rows, list) or len(rows) > 100:
            raise QlvbError(f"Danh sách {GROUP_LABELS[g]} không hợp lệ (tối đa 100 mục)")
        cleaned, seen_names = [], set()
        for row in rows:
            if not isinstance(row, dict):
                raise QlvbError(f"Mục {GROUP_LABELS[g]} không hợp lệ")
            name = " ".join(str(row.get("name") or "").split())[:100]
            if not name:
                raise QlvbError(f"Tên {GROUP_LABELS[g]} không được để trống")
            if norm(name) in seen_names:
                raise QlvbError(f"Tên {GROUP_LABELS[g]} bị trùng: {name}")
            seen_names.add(norm(name))
            kws = row.get("keywords")
            if not isinstance(kws, list) or len(kws) > 100:
                raise QlvbError(f"Từ khóa của “{name}” không hợp lệ (tối đa 100 từ khóa)")
            words, seen_words = [], set()
            for kw in kws:
                w = " ".join(str(kw or "").split())[:100]
                if w and norm(w) not in seen_words:
                    seen_words.add(norm(w))
                    words.append(w)
            if not words:
                raise QlvbError(f"“{name}” chưa có từ khóa nào")
            cleaned.append({"name": name, "keywords": words})
        out[g] = cleaned
    return out


def _has_keyword(text_norm, keyword):
    kw = norm(keyword).strip()
    return bool(kw) and re.search(r"(?<![a-z0-9])" + re.escape(kw) + r"(?![a-z0-9])", text_norm) is not None


def classify_text(name, text, settings):
    """Phân loại từ tên tệp + nội dung trích xuất. Trả ngành/cấp gửi/loại kèm lý do từng nhóm.

    Khớp không phân biệt dấu và hoa thường, khớp nguyên cụm từ (ranh giới là ký tự chữ/số kề bên,
    nên từ khóa "chi bộ" không khớp "chi bộx").
    """
    raw = re.sub(r"[_\-.]+", " ", os.path.splitext(os.path.basename(name or ""))[0])
    hay = norm(raw + "\n" + (text or "")[:20000])
    out, reasons = {}, []
    for g in GROUPS:
        best = None  # (số từ khóa khớp, tổng độ dài từ khóa, tên, [từ khóa khớp])
        for row in settings.get(g, []):
            hit = [kw for kw in row["keywords"] if _has_keyword(hay, kw)]
            if not hit:
                continue
            score = (len(hit), sum(len(norm(kw)) for kw in hit))
            if best is None or score > best[0]:
                best = (score, row["name"], hit)
        out[g] = best[1] if best else ""
        out[g + "_keywords"] = best[2] if best else []
        if best:
            reasons.append(f"{GROUP_LABELS[g].capitalize()} {best[1]}: thấy từ khóa "
                           + ", ".join(f"“{kw}”" for kw in best[2]))
    out["reasons"] = reasons
    return out


class PoolMixin:
    def pool_settings(self):
        with self.lock:
            raw = (self.q1("SELECT value FROM meta WHERE key=?", (META_KEY,)) or {}).get("value")
        if raw:
            try:
                return _clean_settings(json.loads(raw))
            except (ValueError, QlvbError):
                pass  # dữ liệu cũ hỏng: dùng mặc định, không chặn người dùng
        return copy.deepcopy(DEFAULT_SETTINGS)

    def set_pool_settings(self, data):
        cleaned = _clean_settings(data)
        with self.lock, self.tx():
            self.db.execute("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)",
                            (META_KEY, json.dumps(cleaned, ensure_ascii=False)))
            self.audit("POOL_SETTINGS", counts={g: len(cleaned[g]) for g in GROUPS})
        return cleaned

    def classify_pool(self, name, text):
        return classify_text(name, text, self.pool_settings())

    def _pool_folder_suggestion(self, cls, doc, text):
        """Ưu tiên: quy tắc định tuyến sẵn có > thư mục tên khớp ngành/loại > Bể chứa."""
        rule = self.match_rule(doc, body=text)
        if rule:
            return rule["folder_id"], f"Khớp quy tắc tự xếp “{rule['pattern']}” → {rule['folder_name']}"
        folders = [f for f in self.list_folders() if not f["is_pool"]]
        for g in ("nganh", "loai", "cap_gui"):
            label = norm(cls.get(g) or "")
            if len(label) < 3:
                continue
            hits = [f for f in folders
                    if label in norm(f["name"]) or (len(norm(f["name"])) >= 3 and norm(f["name"]) in label)]
            if hits:
                f = max(hits, key=lambda x: len(norm(x["name"])))
                return f["id"], f"Thư mục “{f['name']}” khớp {GROUP_LABELS[g]} {cls[g]}"
        return self.pool_id, "Chưa rõ thư mục đích, để ở Bể chứa"

    def pool_plan(self, paths):
        """Xem trước cả loạt tệp: không ghi gì vào kho. Trùng trong đợt và trùng kho tự loại."""
        if not isinstance(paths, list) or not paths:
            raise QlvbError("Chưa chọn tệp nào")
        if len(paths) > MAX_PATHS:
            raise QlvbError(f"Một đợt tối đa {MAX_PATHS} tệp, hãy chia nhỏ")
        settings = self.pool_settings()
        items, seen = [], {}
        counts = {"valid": 0, "duplicate": 0, "error": 0, "junk": 0, "total": len(paths)}
        for raw in paths:
            p = os.path.abspath(str(raw).strip()) if str(raw or "").strip() else ""
            name = os.path.basename(p)
            if not p:
                items.append({"path": "", "name": "", "result": "ERROR", "reason": "Đường dẫn trống"})
                counts["error"] += 1
                continue
            if is_junk(name):
                items.append({"path": p, "name": name, "result": "JUNK",
                              "reason": "Tệp rác/tạm (~$, .tmp…), tự bỏ qua"})
                counts["junk"] += 1
                continue
            if not os.path.isfile(p):
                items.append({"path": p, "name": name, "result": "ERROR", "reason": "Không đọc được tệp"})
                counts["error"] += 1
                continue
            try:
                sha, size = sha256_file(p), os.path.getsize(p)
            except OSError:
                items.append({"path": p, "name": name, "result": "ERROR", "reason": "Không đọc được tệp"})
                counts["error"] += 1
                continue
            if sha in seen:
                items.append({"path": p, "name": name, "size": size, "result": "DUPLICATE",
                              "reason": f"Trùng nội dung với tệp “{os.path.basename(seen[sha])}” trong cùng đợt",
                              "same_as": seen[sha]})
                counts["duplicate"] += 1
                continue
            seen[sha] = p
            with self.lock:
                hit = self.find_by_sha(sha)
            if hit:
                items.append({"path": p, "name": name, "size": size, "result": "DUPLICATE",
                              "reason": f"Đã có trong kho (STT {hit['stt']})"
                                        + (" — đang ở Thùng rác" if hit["is_deleted"] else ""),
                              "stt": hit["stt"], "in_trash": bool(hit["is_deleted"])})
                counts["duplicate"] += 1
                continue
            text, _needs_ocr, _pages = extract(p)
            cls = classify_text(name, text, settings)
            sug = suggest_meta(name, text)
            doc = {"doc_number": sug.get("doc_number", ""), "doc_type": cls["loai"] or sug.get("doc_type", ""),
                   "summary": sug.get("summary") or os.path.splitext(name)[0], "issuer": "",
                   "current_file_id": None}
            folder_id, folder_reason = self._pool_folder_suggestion(cls, doc, text)
            reasons = [folder_reason, *cls["reasons"]]
            items.append({"path": p, "name": name, "size": size, "result": "VALID",
                          "folder_id": folder_id,
                          "folder_name": self.folder(folder_id)["name"],
                          "classify": {g: cls[g] for g in GROUPS},
                          "reason": "; ".join(reasons), "reasons": reasons})
            counts["valid"] += 1
        return {"items": items, "counts": counts}

    def pool_save_all(self, items):
        """Lưu tất cả bằng 1 lần bấm vào thư mục đã chọn từng dòng. Trùng tự bỏ, lỗi từng tệp không hỏng cả đợt."""
        if not isinstance(items, list) or not items:
            raise QlvbError("Chưa có tệp nào để lưu")
        if len(items) > MAX_PATHS:
            raise QlvbError(f"Một đợt tối đa {MAX_PATHS} tệp, hãy chia nhỏ")
        results, doc_ids = [], []
        counts = {"added": 0, "duplicate": 0, "error": 0, "junk": 0}
        for it in items:
            if not isinstance(it, dict) or not str(it.get("path") or "").strip():
                results.append({"path": "", "status": "ERROR", "message": "Thiếu đường dẫn tệp"})
                counts["error"] += 1
                continue
            path = str(it["path"])
            folder_id = it.get("folder_id")
            try:
                if folder_id is not None:
                    folder_id = int(folder_id)
                    self.folder(folder_id)  # thư mục không còn tồn tại thì báo riêng dòng này
                meta = {"doc_type": str(it.get("doc_type") or "").strip()} if it.get("doc_type") else None
                r = self.import_file(path, mode="COPY", folder_id=folder_id, meta=meta, route=False)
            except (QlvbError, ValueError, TypeError) as e:
                r = {"status": "ERROR", "path": path, "message": str(e) or "Thư mục đích không hợp lệ"}
            except Exception as e:  # một tệp lỗi không làm hỏng cả đợt
                r = {"status": "ERROR", "path": path, "message": str(e)}
            results.append(r)
            key = {"ADDED": "added", "DUPLICATE": "duplicate", "JUNK": "junk"}.get(r["status"], "error")
            counts[key] += 1
            if r["status"] == "ADDED":
                doc_ids.append(r["document_id"])
        with self.lock, self.tx():
            self.audit("POOL_SAVE_ALL", doc_ids=doc_ids, **counts)
        return {"doc_ids": doc_ids, "counts": counts, "results": results}

    def pool_undo(self, doc_ids):
        """Hoàn tác cả đợt: đưa văn bản của đợt vào Thùng rác (không xóa hẳn tệp)."""
        if not isinstance(doc_ids, list) or not doc_ids:
            raise QlvbError("Chưa có đợt nào để hoàn tác")
        ids, errors = [], []
        for raw in doc_ids:
            try:
                i = int(raw)
            except (TypeError, ValueError):
                errors.append(f"Mã văn bản không hợp lệ: {raw}")
                continue
            if i not in ids:
                ids.append(i)
        todo, skipped = [], 0
        with self.lock:
            for i in ids:
                d = self.q1("SELECT id, is_deleted FROM documents WHERE id=?", (i,))
                if not d:
                    errors.append(f"Không tìm thấy văn bản mã {i}")
                elif d["is_deleted"]:
                    skipped += 1
                else:
                    todo.append(i)
        if todo:
            try:
                self.trash_docs(todo)
            except QlvbError as e:  # tệp đang mở: phần chuyển được đã vào Thùng rác, báo rõ phần còn lại
                errors.append(str(e))
        with self.lock:
            trashed = [i for i in todo
                       if (self.q1("SELECT is_deleted FROM documents WHERE id=?", (i,)) or {}).get("is_deleted")]
            with self.tx():
                self.audit("POOL_UNDO", doc_ids=trashed, skipped=skipped)
        return {"trashed": len(trashed), "doc_ids": trashed, "skipped": skipped, "errors": errors}
