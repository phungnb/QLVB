"""Mở tệp/thư mục bằng ứng dụng mặc định của hệ điều hành."""
import os
import subprocess
import sys


def open_with_os(path, reveal=False):
    """Mở bằng ứng dụng mặc định. Máy không có ứng dụng phù hợp -> QlvbError có lời nhắn dễ hiểu."""
    try:
        _open(path, reveal)
    except OSError as e:
        from ..errors import QlvbError
        raise QlvbError(f"Không mở được {os.path.basename(path) or path}: máy chưa có ứng dụng phù hợp "
                        f"hoặc tệp đang bị chặn ({e.strerror or e}).")


def _open(path, reveal):
    if sys.platform == "win32":
        if reveal:
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        else:
            os.startfile(path)  # noqa: S606 - chỉ có trên Windows
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path] if reveal else ["open", path])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(path) if reveal else path])
