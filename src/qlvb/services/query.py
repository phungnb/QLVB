"""Cú pháp tìm theo trường gõ thẳng trong ô tìm kiếm, ví dụ:

    hợp đồng loai:"quyết định" noigui:"sở tài chính" tu:01/2024 den:2024 duoi:pdf

Khóa nhận cả có dấu lẫn không dấu (loại: = loai:). Giá trị có dấu cách đặt trong ngoặc kép.
Khóa lạ ("dieu:") được giữ nguyên như từ khóa thường để không nuốt mất chữ người dùng gõ.
"""
import calendar
import datetime
import re

from ..constants import SECRECY
from ..core.vnnorm import norm

KEYS = {
    "so": "doc_number", "sokyhieu": "doc_number", "kyhieu": "doc_number",
    "loai": "doc_type", "loaivb": "doc_type",
    "noigui": "issuer", "noinhan": "issuer", "coquan": "issuer", "noi": "issuer",
    "ky": "signer", "nguoiky": "signer",
    "tu": "date_from", "tungay": "date_from",
    "den": "date_to", "denngay": "date_to",
    "nam": "year",
    "duoi": "ext", "dang": "ext", "tep": "ext",
    "nhan": "tag",
    "mat": "secrecy", "domat": "secrecy",
    "han": "due", "hanxuly": "due",
}

LABELS = {"doc_number": "Số, ký hiệu", "doc_type": "Loại", "issuer": "Nơi gửi/nhận", "signer": "Người ký",
          "date_from": "Từ ngày", "date_to": "Đến ngày", "year": "Năm", "ext": "Dạng tệp", "tag": "Nhãn",
          "secrecy": "Độ mật",
          "due": "Hạn xử lý"}

# han:qua-han / hom-nay / 7-ngay / da-xong / chua-xu-ly / han:15/01/2027
DUE_WORDS = {"qua-han": "overdue", "quahan": "overdue", "hom-nay": "today", "homnay": "today",
             "7-ngay": "week", "7ngay": "week", "tuan": "week", "da-xong": "done", "daxong": "done",
             "xong": "done", "chua-xu-ly": "open", "chua": "open"}

EXT_GROUPS = {
    "word": [".doc", ".docx", ".rtf", ".odt"],
    "excel": [".xls", ".xlsx", ".ods", ".csv"],
    "anh": [".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff"],
    "scan": [".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff"],
}

TOKEN = re.compile(r'(?<![\w/\-.])([^\W\d_]+)\s*:\s*(?:"([^"]*)"?|(\S*))')


def secrecy_key(value):
    """Nhận độ mật gõ có dấu/không dấu, có/không dấu cách, gạch nối, gạch dưới: "tối mật", "toi-mat", "TOI_MAT".
    Trả khóa trong SECRECY, hoặc None nếu không hiểu."""
    v = re.sub(r"[\s\-_]+", "", norm(value or ""))
    return {"khongmat": "KHONG_MAT", "noibo": "NOI_BO", "mat": "MAT", "toimat": "TOI_MAT"}.get(v)


def parse_date(text, end=False):
    """Nhận dd/mm/yyyy, d/m/yy, dd.mm.yyyy, dd-mm-yyyy, yyyy-mm-dd, mm/yyyy, yyyy.
    end=True: "03/2024" thành ngày cuối tháng, "2024" thành 31/12 (dùng cho "đến")."""
    s = (text or "").strip()
    try:
        m = re.fullmatch(r"(\d{4})", s)
        if m:
            y = int(m.group(1))
            return datetime.date(y, 12, 31) if end else datetime.date(y, 1, 1)
        m = re.fullmatch(r"(\d{1,2})[/.\-](\d{4})", s)
        if m:
            mo, y = int(m.group(1)), int(m.group(2))
            return datetime.date(y, mo, calendar.monthrange(y, mo)[1] if end else 1)
        m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s)
        if m:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.fullmatch(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{2}|\d{4})", s)
        if m:
            y = int(m.group(3))
            if y < 100:
                y += 2000 if y < 70 else 1900
            return datetime.date(y, int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None
    return None


def ext_list(value):
    v = norm(value or "").strip().lstrip(".")
    if not v:
        return []
    if v in EXT_GROUPS:
        return EXT_GROUPS[v]
    return ["." + x.strip().lstrip(".") for x in re.split(r"[,;\s]+", v) if x.strip().lstrip(".")]


def parse_query(q):
    """Tách ô tìm kiếm thành (chữ tìm toàn văn, bộ lọc, lỗi). Lỗi là câu tiếng Việt để hiện cho người dùng."""
    filters, errors = {}, []

    def take(m):
        key = KEYS.get(norm(m.group(1)))
        if not key:
            return m.group(0)
        val = (m.group(2) if m.group(2) is not None else m.group(3) or "").strip()
        if not val:
            errors.append(f"Thiếu giá trị sau “{m.group(1)}:”")
            if key == "secrecy":
                filters[key] = ""  # như gõ sai độ mật: không hiện văn bản nào
            return " "
        if key in ("date_from", "date_to"):
            d = parse_date(val, end=key == "date_to")
            if not d:
                errors.append(f"Không hiểu ngày “{val}” (gõ dạng 15/03/2024, 03/2024 hoặc 2024)")
                return " "
            val = d.isoformat()
        elif key == "year":
            if not re.fullmatch(r"\d{4}", val):
                errors.append(f"Năm “{val}” phải có 4 chữ số")
                return " "
        elif key == "secrecy":
            k = secrecy_key(val)
            if not k:
                errors.append(f"Không hiểu độ mật “{val}” (gõ một trong: " +
                              ", ".join(SECRECY.values()) + ")")
                filters[key] = ""  # độ mật gõ sai: không hiện văn bản nào, tránh tưởng là đã lọc
                return " "
            val = k
        elif key == "due":
            word = DUE_WORDS.get(norm(val).strip())
            if word:
                val = word
            else:
                d = parse_date(val)
                if not d or not re.fullmatch(r"\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4}|\d{4}-\d{1,2}-\d{1,2}", val):
                    errors.append(f"Không hiểu hạn xử lý “{val}” (gõ han:qua-han, han:hom-nay, han:7-ngay, "
                                  "han:da-xong hoặc han:15/01/2027)")
                    return " "
                val = d.isoformat()
        elif key == "ext":
            if not ext_list(val):
                errors.append(f"Không hiểu dạng tệp “{val}”")
                return " "
        filters[key] = val
        return " "

    text = TOKEN.sub(take, q or "")
    text = re.sub(r"\s+", " ", text).strip()
    if filters.get("date_from") and filters.get("date_to") and filters["date_from"] > filters["date_to"]:
        errors.append("“Từ ngày” đang sau “Đến ngày”, sẽ không có kết quả")
    return text, filters, errors
