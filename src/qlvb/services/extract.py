"""Trích xuất chữ: PDF (pypdfium2), DOCX/XLSX (đọc XML), TXT. Ảnh và trang PDF scan -> cần OCR."""
import os
import re
import zipfile
from xml.etree import ElementTree as ET

from ..core.paths import file_ext

IMAGE_EXT = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"}
OCR_MIN_CHARS = 25  # trang PDF có ít hơn số ký tự này coi là trang scan

def extract(path):
    """Trả về (text, needs_ocr: bool, scan_pages: list[int])."""
    ext = file_ext(path)
    try:
        if ext == ".pdf":
            return _pdf(path)
        if ext == ".docx":
            return _docx(path), False, []
        if ext in (".xlsx", ".xlsm"):
            return _xlsx(path), False, []
        if ext in (".txt", ".csv", ".md"):
            with open(path, "rb") as f:
                b = f.read(5_000_000)
            for enc in ("utf-8", "utf-16", "cp1258"):
                try: return b.decode(enc), False, []
                except Exception: pass
            return b.decode("utf-8", "ignore"), False, []
        if ext in IMAGE_EXT:
            return "", True, [0]
    except Exception:
        return "", False, []
    return "", False, []

def _pdf(path):
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(path)
    try:
        texts, scan = [], []
        for i in range(len(pdf)):
            page = pdf[i]
            tp = page.get_textpage()
            t = tp.get_text_range() or ""
            tp.close(); page.close()
            if len(t.strip()) < OCR_MIN_CHARS:
                scan.append(i)
            texts.append(t)
        return "\f".join(texts), bool(scan), scan  # \f = ngắt trang, để biết từ khóa ở trang nào
    finally:
        pdf.close()

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

def _docx(path):
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml")
    root = ET.fromstring(xml)
    out = []
    for p in root.iter(W + "p"):
        parts = []
        for node in p.iter():
            if node.tag == W + "t" and node.text:
                parts.append(node.text)
            elif node.tag == W + "tab":
                parts.append("\t")
        out.append("".join(parts))
    return "\n".join(out)

def _xlsx(path):
    from openpyxl import load_workbook
    wb = load_workbook(path, read_only=True, data_only=True)
    out = []
    try:
        for ws in wb.worksheets:
            out.append(f"[{ws.title}]")
            n = 0
            for row in ws.iter_rows(values_only=True):
                vals = [str(v) for v in row if v is not None]
                if vals:
                    out.append("\t".join(vals)); n += 1
                if n > 20000: break
    finally:
        wb.close()
    return "\n".join(out)

NUMBER_RE = re.compile(r"(?:Số|SỐ|So|SO)\s*[:.]?\s*([0-9]{1,5}\s*/\s*[0-9]{0,4}\s*/?\s*[A-ZĐa-zđ][A-ZĐa-zđ0-9\-]*(?:-[A-ZĐa-zđ0-9]+)*)")
NUMBER_IN_NAME = re.compile(r"(?<![0-9])([0-9]{1,5})[ _-]*(QĐ|QD|HĐ|HD|BC|TB|CV|TTr|BB|KH|NQ|CT|TTr)(?:[ _-]+([A-Z0-9Đ]{2,10}))?", re.I)
DATE_RE = re.compile(r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})", re.I)
TYPES = ["QUYẾT ĐỊNH", "HỢP ĐỒNG", "CÔNG VĂN", "THÔNG BÁO", "BÁO CÁO", "TỜ TRÌNH", "BIÊN BẢN", "KẾ HOẠCH",
         "NGHỊ QUYẾT", "CHỈ THỊ", "QUY ĐỊNH", "QUY CHẾ", "HƯỚNG DẪN", "GIẤY MỜI", "PHỤ LỤC"]

def suggest_meta(filename, text):
    """Gợi ý Số ký hiệu, Ngày, Loại, Trích yếu từ tên tệp và trang đầu. Chỉ là gợi ý."""
    out = {}
    head = (text or "")[:3000]
    m = NUMBER_RE.search(head)
    if m:
        out["doc_number"] = re.sub(r"\s+", "", m.group(1))
    else:
        m = NUMBER_IN_NAME.search(os.path.splitext(filename)[0])
        if m:
            num = f"{m.group(1)}/{m.group(2).upper().replace('QD','QĐ').replace('HD','HĐ')}"
            if m.group(3): num += "-" + m.group(3).upper()
            out["doc_number"] = num
    d = DATE_RE.search(head)
    if d:
        dd, mm, yy = int(d.group(1)), int(d.group(2)), int(d.group(3))
        if 1 <= dd <= 31 and 1 <= mm <= 12 and 1980 <= yy <= 2100:
            out["doc_date"] = f"{yy:04d}-{mm:02d}-{dd:02d}"
    up = head.upper()
    best = None
    for t in TYPES:
        i = up.find(t)
        if i >= 0 and (best is None or i < best[0]):
            best = (i, t)
    if best:
        out["doc_type"] = best[1].capitalize()
        # trích yếu: dòng ngay sau tên loại văn bản (thường "Về việc ...")
        rest = head[best[0] + len(best[1]):].strip().splitlines()
        for line in rest[:4]:
            line = line.strip()
            if len(line) > 8:
                out["summary"] = line[:300]; break
    vv = re.search(r"^\s*((?:Về việc|V/v|Về)\s.{6,})$", head[:2500], re.M | re.I)
    if vv:
        out["summary"] = vv.group(1).strip()[:300]
    return out


# ------------------------------------------------------------------ hạn xử lý
_DUE_WORDS = (r"(?:truoc ngay|cham nhat(?: ngay)?|han cuoi(?: ngay)?|han chot(?: ngay)?|"
              r"hoan thanh truoc ngay|bao cao truoc ngay|gui truoc ngay)")
_DUE_DATE_RE = re.compile(_DUE_WORDS + r"\s+(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4}|\d{2})(?!\d)")
_DUE_DATE_VN_RE = re.compile(_DUE_WORDS + r"\s+(\d{1,2})\s+thang\s+(\d{1,2})\s+nam\s+(\d{4})")
_DUE_REL_RE = re.compile(r"(?:trong thoi han|thoi han|trong vong|trong)\s+(\d{1,4})\s+ngay\b")


def suggest_due(text, base=None):
    """Gợi ý hạn xử lý từ nội dung văn bản. Chỉ là gợi ý, trả 'YYYY-MM-DD' hoặc None.

    Nhận: "trước ngày 15/01/2027", "chậm nhất ngày ...", "hạn cuối/chót ngày ...",
    "trước ngày 15 tháng 1 năm 2027" (có dấu hay không dấu đều được) và
    "trong thời hạn 10 ngày" / "trong vòng 10 ngày" (cộng từ ngày văn bản `base`,
    không có thì từ hôm nay). Ngày không có thật (31/02) thì bỏ qua.
    """
    import datetime

    from ..core.vnnorm import norm

    hay = norm(text or "")
    found = []
    for rx in (_DUE_DATE_RE, _DUE_DATE_VN_RE):
        for m in rx.finditer(hay):
            dd, mm, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if yy < 100:
                yy += 2000
            try:
                d = datetime.date(yy, mm, dd)
            except ValueError:
                continue
            if 1900 <= d.year <= 2100:
                found.append((m.start(), d))
    if found:
        return min(found)[1].isoformat()
    m = _DUE_REL_RE.search(hay)
    if m:
        n = int(m.group(1))
        if 1 <= n <= 3650:
            if isinstance(base, str) and base:
                try:
                    base = datetime.date.fromisoformat(base)
                except ValueError:
                    base = None
            start = base if isinstance(base, datetime.date) else datetime.date.today()
            return (start + datetime.timedelta(days=n)).isoformat()
    return None
