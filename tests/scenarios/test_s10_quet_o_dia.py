"""Nhóm 10 - Quét ổ đĩa cũ: người dùng chọn đủ kiểu thư mục, kể cả chọn nhầm ổ chứa luôn phần mềm."""
import os

import pytest

from helpers import make_docx

from .kit import assert_no_500


def plan(user, path, mode="COPY", exts=None):
    r = user.post("/scan/plan", {"path": str(path), "mode": mode, "exts": exts or []})
    assert r.status_code == 200
    return user.wait(r.json())


def commit(user, job, mode=None):
    r = user.post("/scan/commit", {"job_id": job["result"]["job_id"], "mode": mode})
    return user.wait(r.json())


def test_quet_binh_thuong(user, src):
    for i in range(5):
        make_docx(src / f"{i}.docx", [f"Văn bản cũ {i}"])
    j = plan(user, src)
    assert j["result"]["counts"]["add"] == 5
    assert user.docs()["total"] == 0, "Xem trước không được ghi gì vào kho"
    c = commit(user, j)
    assert c["result"]["added"] == 5


def test_quet_thu_muc_khong_ton_tai(user, src):
    j = plan(user, src / "khong_co")
    assert j["status"] == "FAILED" and j["error"]


@pytest.mark.parametrize("p", ["", "   ", "C:", "\\\\may-chu\\chia-se", "abc"])
def test_quet_duong_dan_la(user, p):
    r = user.post("/scan/plan", {"path": p, "mode": "COPY", "exts": []})
    assert_no_500(r)
    if r.status_code == 200:
        j = user.wait(r.json())
        assert j["status"] in ("FAILED", "DONE")


def test_quet_chinh_kho(user, store):
    j = plan(user, store.vault)
    assert j["status"] == "FAILED"


def test_quet_thu_muc_cha_chua_ca_phan_mem(user, store, tmp_path):
    """Chọn nhầm ổ D:\\ (chứa luôn thư mục QLVB): không được nạp lại tệp của kho, bản sao lưu, sổ đã xuất, nhật ký."""
    from qlvb.services import backup
    make_docx(tmp_path / "tai_lieu_that.docx", ["Tài liệu thật của người dùng"])
    (tmp_path / "src").mkdir()
    p = tmp_path / "src" / "a.docx"
    make_docx(p, ["Văn bản trong kho"])
    user.import_paths(p)
    backup.create_backup(store)
    user.post("/export", {})
    j = plan(user, tmp_path)
    paths = [i["path"] for i in j["result"]["items"] if i["result"] == "ADD"]
    inside = [x for x in paths if os.path.abspath(x).startswith(store.root)]
    assert not inside, f"Quét vào cả thư mục phần mềm: {inside[:3]}"


def test_quet_lai_lan_hai(user, src):
    make_docx(src / "a.docx", ["Văn bản cũ"])
    commit(user, plan(user, src))
    j = plan(user, src)
    assert j["result"]["counts"]["add"] == 0 and j["result"]["counts"]["dup"] == 1


def test_bam_nap_hai_lan(user, src):
    """Bấm nút 'Nạp' hai lần (bấm đúp): lần hai phải bị từ chối, không nạp đôi."""
    make_docx(src / "a.docx", ["Văn bản cũ"])
    j = plan(user, src)
    commit(user, j)
    c2 = commit(user, j)
    assert c2["status"] == "FAILED"
    assert user.docs()["total"] == 1


def test_tep_bi_xoa_giua_xem_truoc_va_nap(user, src):
    make_docx(src / "a.docx", ["Văn bản cũ"])
    make_docx(src / "b.docx", ["Văn bản cũ khác"])
    j = plan(user, src)
    os.remove(src / "a.docx")
    c = commit(user, j)
    assert c["status"] == "DONE" and c["result"]["added"] == 1 and len(c["result"]["errors"]) == 1


def test_loc_duoi_tep(user, src):
    make_docx(src / "a.docx", ["x"])
    (src / "b.pdf").write_bytes(b"%PDF-1.4")
    (src / "c.dwg").write_bytes(b"AC10")
    j = plan(user, src, exts=["pdf", ".DOCX"])
    assert j["result"]["counts"]["add"] == 2


def test_quet_che_do_move(user, src):
    make_docx(src / "a.docx", ["x"])
    commit(user, plan(user, src, mode="MOVE"))
    assert not (src / "a.docx").exists()


def test_bo_qua_thu_muc_he_thong(user, src):
    for d in ("$RECYCLE.BIN", "System Volume Information", ".git", "node_modules"):
        (src / d).mkdir()
        make_docx(src / d / "x.docx", [f"rác {d}"])
    make_docx(src / "that.docx", ["thật"])
    j = plan(user, src)
    assert j["result"]["counts"]["add"] == 1, [i["path"] for i in j["result"]["items"]]


def test_trung_trong_luot_quet(user, src):
    make_docx(src / "a.docx", ["giống nhau"])
    (src / "sub").mkdir()
    (src / "sub" / "a copy.docx").write_bytes((src / "a.docx").read_bytes())
    j = plan(user, src)
    assert j["result"]["counts"]["add"] == 1 and j["result"]["counts"]["dup"] == 1


def test_phien_quet_khong_ton_tai(user):
    j = user.wait(user.post("/scan/commit", {"job_id": 9999}).json())
    assert j["status"] == "FAILED" and j["error"]


@pytest.mark.skipif(os.name != "nt", reason="Chỉ có trên Windows")
def test_khong_quet_ca_o_he_thong(user):
    """Người dùng chọn cả ổ C:\\: phải từ chối ngay, không quét hàng trăm nghìn tệp hệ thống."""
    j = plan(user, os.environ.get("SystemDrive", "C:") + "\\")
    assert j["status"] == "FAILED" and "ổ hệ thống" in j["error"]
