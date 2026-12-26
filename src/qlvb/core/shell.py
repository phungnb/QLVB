"""Mở tệp/thư mục bằng ứng dụng mặc định của hệ điều hành (trình duyệt, Adobe, Foxit, Word...).

Với PDF và một số trang cần tới: tìm xem máy đặt ứng dụng nào mở .pdf, nếu đó là ứng dụng biết nhận số trang
(Edge, Chrome, Firefox, Adobe, Foxit, SumatraPDF) thì gọi kèm tham số trang. Ứng dụng khác: mở bình thường.
"""
import os
import pathlib
import re
import subprocess
import sys
import urllib.parse

BROWSERS = {"msedge.exe", "chrome.exe", "brave.exe", "firefox.exe", "opera.exe", "vivaldi.exe", "coccoc.exe",
            "browser.exe"}  # browser.exe = Cốc Cốc bản cũ, Yandex
ACROBAT = {"acrobat.exe", "acrord32.exe", "acrord64.exe"}
FOXIT = {"foxitpdfreader.exe", "foxitreader.exe", "foxitphantompdf.exe", "foxitpdfeditor.exe"}
SUMATRA = {"sumatrapdf.exe"}


def open_with_os(path, reveal=False, page=None, term=""):
    """Mở bằng ứng dụng mặc định. Trả về {"app": tên ứng dụng hoặc "", "page": True nếu mở được đúng trang}.
    Máy không có ứng dụng phù hợp -> QlvbError có lời nhắn dễ hiểu."""
    try:
        return _open(path, reveal, page, term)
    except OSError as e:
        from ..errors import QlvbError
        raise QlvbError(f"Không mở được {os.path.basename(path) or path}: máy chưa có ứng dụng phù hợp "
                        f"hoặc tệp đang bị chặn ({e.strerror or e}).")


def page_command(exe, path, page, term=""):
    """Dòng lệnh mở PDF ở trang `page` bằng ứng dụng `exe`; None nếu ứng dụng không biết nhận số trang."""
    name = re.split(r"[\\/]", exe or "")[-1].lower()
    page = int(page)
    # từ khóa đi vào tham số dòng lệnh: bỏ ký tự có nghĩa với ứng dụng (& = # ") và dấu - đầu (thành cờ lệnh)
    term = re.sub(r'[&=#"\x00-\x1f]', " ", term or "").strip().lstrip("-").strip()[:100]
    if name in BROWSERS:
        frag = f"page={page}" + (f"&search={urllib.parse.quote(term)}" if term and name != "firefox.exe" else "")
        win = re.match(r"^[A-Za-z]:[\\/]", path)
        uri = pathlib.PureWindowsPath(path).as_uri() if win else pathlib.Path(os.path.abspath(path)).as_uri()
        return [exe, uri + "#" + frag]
    if name in ACROBAT:
        return [exe, "/A", f"page={page}" + (f"&search={term}" if term else ""), path]
    if name in FOXIT:
        return [exe, "/A", f"page={page}", path]
    if name in SUMATRA:
        return [exe, "-reuse-instance", "-page", str(page)] + (["-search", term] if term else []) + [path]
    return None


def default_app(ext):
    """Đường dẫn ứng dụng Windows đặt làm mặc định cho đuôi tệp (ví dụ ".pdf"), hoặc ""."""
    if sys.platform != "win32":
        return ""
    import ctypes
    from ctypes import wintypes
    size = wintypes.DWORD(1024)
    buf = ctypes.create_unicode_buffer(1024)
    # ASSOCF_NOTRUNCATE=0x20, ASSOCSTR_EXECUTABLE=2
    r = ctypes.windll.shlwapi.AssocQueryStringW(0x20, 2, ext, None, buf, ctypes.byref(size))
    return buf.value if r == 0 else ""


def _open(path, reveal, page, term):
    if sys.platform == "win32":
        if reveal:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            return {"app": "explorer.exe", "page": False}
        app = default_app(os.path.splitext(path)[1].lower())
        if page and path.lower().endswith(".pdf"):
            cmd = page_command(app, path, page, term)
            if cmd:
                subprocess.Popen(cmd, close_fds=True)
                return {"app": os.path.basename(app), "page": True}
        os.startfile(path)  # noqa: S606 - chỉ có trên Windows
        return {"app": os.path.basename(app), "page": False}
    if sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path] if reveal else ["open", path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path) if reveal else path])
    return {"app": "", "page": False}
