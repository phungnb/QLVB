"""Nhật ký thao tác: xem audit_logs có lọc (văn bản, loại thao tác, ngày, chữ tìm không dấu)
và xuất .xlsx. Chỉ đọc — không sửa, không xóa nhật ký."""
import datetime
import json

from ..core.vnnorm import norm
from ..errors import QlvbError
from .backup import _safe_cell

# Nhãn tiếng Việt cho các loại thao tác đang ghi; loại lạ hiện nguyên mã để không mất thông tin.
ACTION_LABELS = {
    "IMPORT": "Nạp vào kho", "UPDATE": "Sửa thông tin", "MOVE": "Chuyển thư mục",
    "TRASH": "Đưa vào Thùng rác", "RESTORE": "Khôi phục từ Thùng rác", "PURGE": "Xóa vĩnh viễn",
    "TAGS": "Đổi nhãn", "ADD_VERSION": "Thêm phiên bản", "SET_VERSION": "Đổi bản hiện hành",
    "RELATION_ADD": "Thêm quan hệ", "RELATION_DELETE": "Gỡ quan hệ",
    "FOLDER_CREATE": "Tạo thư mục", "FOLDER_RENAME": "Đổi tên thư mục", "FOLDER_DELETE": "Xóa thư mục",
    "FOLDER_RENAMED_EXT": "Thư mục bị đổi tên ngoài ứng dụng",
    "RULE_ADD": "Thêm quy tắc tự xếp thư mục", "AUTO_EXPIRE": "Tự hết hiệu lực",
    "BACKUP": "Sao lưu", "RECOVER": "Khôi phục thao tác dở dang",
    "OPEN_EXTERNAL": "Mở bằng ứng dụng ngoài", "MODIFIED_EXTERNALLY": "Tệp bị sửa ngoài ứng dụng",
    "MOVED_EXT": "Tệp bị chuyển ngoài ứng dụng", "FILE_BACK": "Tệp quay lại kho",
    "RELINKED": "Tự nối lại tệp đổi tên", "RELINK_MANUAL": "Nối tệp thủ công",
    "RELINK_PICK": "Trỏ lại tệp", "UNDO": "Hoàn tác",
}

EXPORT_LIMIT = 20000


def _detail_text(detail):
    """Chi tiết lưu dạng JSON: hiện thành 'khóa: giá trị; ...' cho dễ đọc."""
    if not detail:
        return ""
    try:
        d = json.loads(detail)
    except (ValueError, TypeError):
        return str(detail)
    if isinstance(d, dict):
        return "; ".join(f"{k}: {v}" for k, v in d.items())
    return str(d)


def _valid_day(v, label):
    v = (v or "").strip()
    if not v:
        return ""
    try:
        d = datetime.date.fromisoformat(v)
    except ValueError:
        raise QlvbError(f"{label} không hợp lệ: {v} (cần ngày có thật, ví dụ 26/12/2026)")
    if not 1900 <= d.year <= 2100:
        raise QlvbError(f"{label} không hợp lệ: năm {d.year} không hợp lý")
    return d.isoformat()


class AuditMixin:
    def _audit_doc_id(self, document_id):
        """Lọc theo văn bản: nhận id số, hoặc STT dạng 2026-0001 (người dùng gõ trên giao diện)."""
        if document_id is None or str(document_id).strip() == "":
            return None
        s = str(document_id).strip()
        if s.isdigit():
            return int(s)
        r = self.q1("SELECT id FROM documents WHERE stt=?", (s,))
        if not r:
            raise QlvbError(f"Không tìm thấy văn bản có STT “{s}”. Hãy gõ đúng STT (ví dụ 2026-0001) hoặc để trống.")
        return r["id"]

    def audit_list(self, document_id=None, action=None, date_from=None, date_to=None, q=None,
                   limit=200, offset=0):
        """Danh sách nhật ký mới nhất trước, kèm tổng số và các loại thao tác đang có (cho ô chọn lọc).
        q tìm không dấu trong chi tiết, mã thao tác và nhãn tiếng Việt của thao tác."""
        date_from = _valid_day(date_from, "Ngày bắt đầu")
        date_to = _valid_day(date_to, "Ngày kết thúc")
        if date_from and date_to and date_to < date_from:
            raise QlvbError("Ngày kết thúc trước ngày bắt đầu, hãy kiểm lại khoảng ngày")
        limit = max(1, min(200 if limit is None else int(limit), 1000))
        offset = max(0, int(offset or 0))
        where, args = [], []
        with self.lock:
            doc_id = self._audit_doc_id(document_id)
            if doc_id is not None:
                where.append("a.document_id=?"); args.append(doc_id)
            if action:
                where.append("a.action=?"); args.append(str(action).strip())
            if date_from:
                where.append("substr(a.created_at,1,10)>=?"); args.append(date_from)
            if date_to:
                where.append("substr(a.created_at,1,10)<=?"); args.append(date_to)
            q = (q or "").strip()
            if q:
                # vn() bỏ dấu cả hai phía: gõ "thung rac" hay "Thùng rác" đều ra
                like = "%" + norm(q).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
                labels = [k for k, v in ACTION_LABELS.items() if norm(q) in norm(v)]
                # gạch dưới trong đường dẫn thư mục (01_Hop_dong) coi như dấu cách khi tìm
                cond = "(vn(replace(coalesce(a.detail,''),'_',' ')) LIKE ? ESCAPE '\\' OR vn(a.action) LIKE ? ESCAPE '\\'"
                where.append(cond + (" OR a.action IN (%s))" % ",".join("?" * len(labels)) if labels else ")"))
                args += [like, like] + labels
            sql_where = ("WHERE " + " AND ".join(where)) if where else ""
            total = self.q1(f"SELECT count(*) AS n FROM audit_logs a {sql_where}", args)["n"]
            rows = self.q(f"""SELECT a.id, a.document_id, a.action, a.detail, a.created_at,
                                     d.stt, d.summary
                              FROM audit_logs a LEFT JOIN documents d ON d.id=a.document_id
                              {sql_where} ORDER BY a.id DESC LIMIT ? OFFSET ?""",
                          (*args, limit, offset))
            actions = self.q("""SELECT action, count(*) AS n FROM audit_logs
                                GROUP BY action ORDER BY n DESC, action""")
        for r in rows:
            r["action_label"] = ACTION_LABELS.get(r["action"], r["action"])
            r["detail_text"] = _detail_text(r["detail"])
        for a in actions:
            a["label"] = ACTION_LABELS.get(a["action"], a["action"])
        return {"rows": rows, "total": total, "actions": actions, "limit": limit, "offset": offset}

    def export_audit_xlsx(self, out_path, document_id=None, action=None, date_from=None,
                          date_to=None, q=None):
        """Xuất nhật ký theo đúng bộ lọc đang xem ra .xlsx (tối đa EXPORT_LIMIT dòng mới nhất)."""
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font

        r = self.audit_list(document_id=document_id, action=action, date_from=date_from,
                            date_to=date_to, q=q, limit=1000, offset=0)
        rows = list(r["rows"])
        while len(rows) < min(r["total"], EXPORT_LIMIT):
            nxt = self.audit_list(document_id=document_id, action=action, date_from=date_from,
                                  date_to=date_to, q=q, limit=1000, offset=len(rows))
            if not nxt["rows"]:
                break
            rows += nxt["rows"]
        if not rows:
            raise QlvbError("Không có dòng nhật ký nào khớp bộ lọc để xuất")
        cols = [("Thời gian", 20), ("Thao tác", 30), ("STT", 12), ("Trích yếu", 50), ("Chi tiết", 60)]
        wb = Workbook(); ws = wb.active; ws.title = "Nhat ky thao tac"
        ws.append(["NHẬT KÝ THAO TÁC"]); ws["A1"].font = Font(bold=True, size=14)
        ws.append([f"Xuất lúc {datetime.datetime.now().strftime('%d/%m/%Y %H:%M')} · {len(rows)} dòng"
                   + (f" (tổng {r['total']} dòng khớp bộ lọc)" if r["total"] > len(rows) else "")])
        ws.append([c[0] for c in cols])
        for i, c in enumerate(cols, 1):
            ws.cell(row=3, column=i).font = Font(bold=True)
            ws.column_dimensions[ws.cell(row=3, column=i).column_letter].width = c[1]
        for row in rows:
            ws.append([_safe_cell(v) for v in (row["created_at"], row["action_label"],
                                               row["stt"] or "", row["summary"] or "", row["detail_text"])])
        for row in ws.iter_rows(min_row=4):
            for c in row:
                c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.freeze_panes = "A4"
        wb.save(out_path)
        return {"path": out_path, "rows": len(rows), "total": r["total"]}
