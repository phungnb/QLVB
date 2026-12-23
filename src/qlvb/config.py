"""Đường dẫn chạy: thư mục ứng dụng (cạnh QLVB.exe khi đóng gói) và thư mục dữ liệu mặc định."""
import os
import sys

DATA_DIRNAME = "QLVB_Data"


def app_dir():
    """Thư mục chứa QLVB.exe (bản đóng gói) hoặc gốc repo (khi chạy mã nguồn)."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def default_root():
    return os.path.join(app_dir(), DATA_DIRNAME)
