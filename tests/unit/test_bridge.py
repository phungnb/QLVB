"""Cầu nối JS-Python: pywebview chỉ được thấy các hàm cần gọi, không được thấy cửa sổ (xem bridge.py)."""
from qlvb.desktop.bridge import Bridge


def test_cau_noi_khong_lo_cua_so_ra_ngoai():
    b = Bridge()
    b._window = object()
    public = [n for n in dir(b) if not n.startswith("_")]
    assert sorted(public) == ["pick_files", "pick_folder"], public
