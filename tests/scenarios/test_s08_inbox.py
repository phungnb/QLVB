"""Nhóm 8 - Thư mục nhận tự động (máy scan, người dùng lưu thẳng vào inbox)."""
import os

import pytest

from helpers import make_docx
from qlvb.workers.inbox import InboxWatcher


@pytest.fixture
def inbox(store, user):
    w = InboxWatcher(store, interval=999)
    os.makedirs(w.dir, exist_ok=True)
    return w


def two_scans(w):
    w.scan_once()
    return w.scan_once()


def test_tep_binh_thuong(inbox, user):
    make_docx(os.path.join(inbox.dir, "scan001.docx"), ["Công văn đến số 1"])
    assert two_scans(inbox) == 1
    assert user.docs(q="cong van den")["total"] == 1
    assert not os.listdir(inbox.dir)


def test_tep_dang_ghi_do(inbox, user):
    """Máy scan đang ghi: kích thước đổi giữa hai lượt -> chưa nạp."""
    p = os.path.join(inbox.dir, "dang_ghi.pdf")
    open(p, "wb").write(b"%PDF-1.4 phan dau")
    inbox.scan_once()
    open(p, "ab").write(b" phan tiep theo")
    assert inbox.scan_once() == 0
    assert inbox.scan_once() == 1


def test_tep_trung(inbox, user, src):
    make_docx(src / "a.docx", ["Bản gốc"])
    user.import_paths(src / "a.docx")
    import shutil
    shutil.copy2(src / "a.docx", os.path.join(inbox.dir, "a.docx"))
    assert two_scans(inbox) == 0
    assert os.listdir(os.path.join(inbox.dir, "_trung")) == ["a.docx"]


def test_trung_ten_nhieu_lan_khong_de(inbox, user, src):
    import shutil
    make_docx(src / "a.docx", ["Bản gốc"])
    user.import_paths(src / "a.docx")
    for _ in range(3):
        shutil.copy2(src / "a.docx", os.path.join(inbox.dir, "a.docx"))
        two_scans(inbox)
    assert len(os.listdir(os.path.join(inbox.dir, "_trung"))) == 3


def test_tep_rac(inbox, user):
    for n in ("Thumbs.db", "desktop.ini", "~$tam.docx", "x.tmp"):
        open(os.path.join(inbox.dir, n), "wb").write(b"x")
    assert two_scans(inbox) == 0
    assert user.docs()["total"] == 0


def test_thu_muc_con(inbox, user):
    d = os.path.join(inbox.dir, "2026", "12")
    os.makedirs(d)
    make_docx(os.path.join(d, "a.docx"), ["Trong thư mục con"])
    assert two_scans(inbox) == 1
    assert not os.path.exists(os.path.join(inbox.dir, "2026")), "Thư mục con trống nên được dọn"


def test_nhieu_tep_cung_luc(inbox, user):
    for i in range(30):
        make_docx(os.path.join(inbox.dir, f"s{i:03d}.docx"), [f"Tệp scan số {i}"])
    assert two_scans(inbox) == 30


def test_tep_rong(inbox, user):
    open(os.path.join(inbox.dir, "New Text Document.txt"), "wb").close()
    two_scans(inbox)
    # tệp rỗng do bấm nhầm "New > Text Document": không nên thành văn bản
    assert user.docs()["total"] == 0


def test_khong_dung_vao_trung_loi(inbox, user):
    os.makedirs(os.path.join(inbox.dir, "_loi"))
    make_docx(os.path.join(inbox.dir, "_loi", "x.docx"), ["đã lỗi trước đó"])
    assert two_scans(inbox) == 0


def test_mat_thu_muc_inbox(store, user):
    """Người dùng xóa luôn thư mục inbox: không được sập, lần sau tự tạo lại."""
    w = InboxWatcher(store, interval=999)
    import shutil
    shutil.rmtree(w.dir, ignore_errors=True)
    assert w.scan_once() == 0


def test_tep_bi_khoa(inbox, user, monkeypatch):
    p = os.path.join(inbox.dir, "khoa.docx")
    make_docx(p, ["đang bị khóa"])
    monkeypatch.setattr(InboxWatcher, "_unlocked", staticmethod(lambda p: False))
    assert two_scans(inbox) == 0
    assert os.path.exists(p)
