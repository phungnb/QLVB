"""Đặt tên tệp, giới hạn đường dẫn, nhận diện ổ mạng/thư mục đồng bộ đám mây."""
import os
import re
import sys

from .vnnorm import nfc, norm

# Excel 2016 không mở được tệp có đường dẫn đầy đủ > 218 ký tự; Word/Windows: 259.
MAX_FULL_PATH = 218
FORBIDDEN = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
JUNK_PREFIX = ("~$", ".~lock", "~WRL")
JUNK_EXT = {".tmp", ".bak", ".lnk", ".ini", ".db", ".ds_store"}
JUNK_NAMES = {"thumbs.db", "desktop.ini", ".ds_store"}

def file_ext(name: str) -> str:
    """Đuôi tệp viết thường. Tệp tên chỉ có đuôi (".docx") vẫn coi là .docx."""
    base = os.path.basename(name)
    ext = os.path.splitext(base)[1]
    if not ext and base.startswith(".") and base.count(".") == 1:
        ext = base
    return ext.lower()


def is_junk(name: str) -> bool:
    low = name.lower()
    if low in JUNK_NAMES or name.startswith(JUNK_PREFIX):
        return True
    return file_ext(low) in JUNK_EXT

def slug(s: str, keep_case=False) -> str:
    """Bỏ dấu, thay ký tự cấm và khoảng trắng bằng '_'/'-'. Dùng cho tên tệp/thư mục trên đĩa."""
    s = norm(s) if not keep_case else _fold_keep_case(s)
    s = s.replace("/", "-")
    s = FORBIDDEN.sub("-", s)
    s = re.sub(r"\s+", "_", s.strip())
    s = re.sub(r"[_]{2,}", "_", s)
    s = re.sub(r"[-]{2,}", "-", s)
    return s.strip("._- ")

def _fold_keep_case(s):
    s = nfc(s)
    out = []
    for ch in s:
        f = norm(ch)
        out.append(f.upper() if ch.isupper() else f)
    return "".join(out)

def build_filename(stt, doc_number, summary, ext, version_no, budget):
    """STT_So-ky-hieu_Trich_yeu_vN.ext, cắt Trích yếu để vừa 'budget' ký tự."""
    head = stt
    num = slug(doc_number, keep_case=True)
    if num:
        head += "_" + num
    tail = (f"_v{version_no}" if version_no > 1 else "") + ext.lower()
    room = budget - len(head) - len(tail) - 1
    summ = slug(summary, keep_case=True)
    if room < 8:
        # quá chật: chỉ giữ STT (+ số hiệu cắt ngắn)
        head = (head[: max(len(stt), budget - len(tail))]).rstrip("_-")
        return head + tail
    if summ:
        summ = summ[:room].rstrip("._- ")
        return head + "_" + summ + tail
    return head + tail

def folder_dirname(name, order):
    return f"{order:02d}_{slug(name, keep_case=True)[:40]}".rstrip("._- ")

def warn_location(path: str):
    """Trả về chuỗi cảnh báo nếu thư mục ứng dụng nằm trên ổ mạng hoặc thư mục đồng bộ đám mây."""
    p = os.path.abspath(path)
    low = p.lower()
    for key in ("onedrive", "dropbox", "google drive", "googledrive", "icloud"):
        if key in low:
            return f"Thư mục ứng dụng nằm trong thư mục đồng bộ ({key}). SQLite có thể hỏng dữ liệu; nên chuyển ra ổ cục bộ."
    if p.startswith("\\\\"):
        return "Thư mục ứng dụng nằm trên ổ mạng (UNC). SQLite WAL không an toàn trên ổ mạng."
    if sys.platform == "win32":
        try:
            import ctypes
            drive = os.path.splitdrive(p)[0] + "\\"
            if ctypes.windll.kernel32.GetDriveTypeW(drive) == 4:  # DRIVE_REMOTE
                return "Thư mục ứng dụng nằm trên ổ mạng. SQLite WAL không an toàn trên ổ mạng."
        except Exception:
            pass
    return None
