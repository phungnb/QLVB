"""Nhóm 4 - Thư mục: đặt tên tùy tiện, trùng tên, lồng sâu, đổi tên, xóa, chuyển văn bản qua lại."""
import os

import pytest

from helpers import make_docx

from .kit import assert_no_500

NAMES_OK = ["Hợp đồng", "HĐ 2026", "Công văn đến", "Phòng Kỹ thuật / Cơ khí", "Q1:2026", "Dự án *A*", 'Báo "giá"',
            "<Nháp>", "a|b", "CON", "nul", "  Có dấu cách  ", "Thư mục ✅", "x" * 100, "..", ".", "Tên.", "LPT1",
            "合同", "Ho\u0323p \u0111o\u0302\u0300ng"]
NAMES_BAD = ["", "   ", "\t", "\n"]


@pytest.mark.parametrize("name", NAMES_OK, ids=[f"ten{i}" for i in range(len(NAMES_OK))])
def test_tao_thu_muc_ten_la(user, src, name):
    r = user.new_folder(name)
    assert_no_500(r)
    assert r.status_code == 200, r.text
    fid = r.json()["id"]
    make_docx(src / "a.docx", ["Văn bản để chuyển vào"])
    user.import_paths(src / "a.docx")
    did = user.docs()["rows"][0]["id"]
    assert user.post("/docs/move", {"ids": [did], "folder_id": fid}).status_code == 200
    assert user.docs(folder_id=fid)["total"] == 1


@pytest.mark.parametrize("name", NAMES_BAD, ids=["rong", "cach", "tab", "xuongdong"])
def test_tao_thu_muc_ten_rong(user, name):
    r = user.new_folder(name)
    assert r.status_code == 400 and r.json()["error"]


def test_trung_ten_cung_cap(user):
    """Bấm tạo hai lần cùng tên (bấm đúp): không nên ra hai thư mục giống hệt nhau."""
    assert user.new_folder("Hợp đồng").status_code == 200
    r = user.new_folder("Hợp đồng")
    assert r.status_code == 400
    r = user.new_folder("hợp ĐỒNG ")
    assert r.status_code == 400


def test_trung_ten_khac_cap_duoc(user):
    a = user.new_folder("2026").json()["id"]
    b = user.new_folder("2025").json()["id"]
    assert user.new_folder("Hợp đồng", a).status_code == 200
    assert user.new_folder("Hợp đồng", b).status_code == 200


def test_long_qua_4_cap(user):
    pid = None
    for i in range(4):
        r = user.new_folder(f"Cấp {i + 1}", pid)
        assert r.status_code == 200
        pid = r.json()["id"]
    r = user.new_folder("Cấp 5", pid)
    assert r.status_code == 400 and "4" in r.json()["error"]


def test_tao_con_trong_be_chua(user):
    r = user.new_folder("Con", user.state()["pool_id"])
    assert r.status_code == 400


def test_tao_con_cua_thu_muc_khong_ton_tai(user):
    r = user.new_folder("Con", 99999)
    assert_no_500(r)
    assert r.status_code in (400, 404)


def test_doi_ten_thu_muc_co_van_ban(user, src):
    fid = user.new_folder("Hop dong").json()["id"]
    make_docx(src / "a.docx", ["Số: 1/HĐ", "Hợp đồng mua bán"])
    user.import_paths(src / "a.docx", folder_id=fid)
    r = user.patch(f"/folders/{fid}", {"name": "Hợp đồng kinh tế"})
    assert r.status_code == 200
    f = user.store.q1("SELECT * FROM files")
    assert os.path.isfile(user.store.abs_path(f))


def test_doi_ten_trung_thu_muc_khac(user):
    user.new_folder("A")
    b = user.new_folder("B").json()["id"]
    r = user.patch(f"/folders/{b}", {"name": "A"})
    assert r.status_code == 400


@pytest.mark.parametrize("name", ["", "   "])
def test_doi_ten_rong(user, name):
    b = user.new_folder("B").json()["id"]
    assert user.patch(f"/folders/{b}", {"name": name}).status_code == 400


def test_doi_ten_be_chua(user):
    r = user.patch(f"/folders/{user.state()['pool_id']}", {"name": "Kho"})
    assert r.status_code == 400


def test_xoa_be_chua(user):
    r = user.delete(f"/folders/{user.state()['pool_id']}")
    assert r.status_code == 400


def test_xoa_thu_muc_con_van_ban(user, src):
    fid = user.new_folder("A").json()["id"]
    make_docx(src / "a.docx", ["x"])
    user.import_paths(src / "a.docx", folder_id=fid)
    r = user.delete(f"/folders/{fid}")
    assert r.status_code == 400 and r.json()["error"]


def test_xoa_thu_muc_chi_co_van_ban_trong_thung_rac(user, src):
    """Thư mục trống trên giao diện nhưng còn văn bản trong thùng rác: báo rõ lý do không xóa được."""
    fid = user.new_folder("A").json()["id"]
    make_docx(src / "a.docx", ["x"])
    user.import_paths(src / "a.docx", folder_id=fid)
    did = user.docs()["rows"][0]["id"]
    user.post("/docs/trash", {"ids": [did]})
    r = user.delete(f"/folders/{fid}")
    assert_no_500(r)
    if r.status_code == 400:
        assert "thùng rác" in r.json()["error"].lower()


def test_xoa_thu_muc_co_thu_muc_con(user):
    a = user.new_folder("A").json()["id"]
    user.new_folder("A1", a)
    r = user.delete(f"/folders/{a}")
    assert r.status_code == 400


def test_xoa_thu_muc_co_quy_tac(user):
    a = user.new_folder("A").json()["id"]
    user.post("/rules", {"folder_id": a, "kind": "KEYWORD", "pattern": "abc"})
    assert user.delete(f"/folders/{a}").status_code == 200
    assert user.state()["rules"] == []


def test_xoa_thu_muc_khong_ton_tai(user):
    assert_no_500(user.delete("/folders/99999"))


def test_chuyen_vao_chinh_thu_muc_dang_o(user, src):
    fid = user.new_folder("A").json()["id"]
    make_docx(src / "a.docx", ["x"])
    user.import_paths(src / "a.docx", folder_id=fid)
    did = user.docs()["rows"][0]["id"]
    assert user.post("/docs/move", {"ids": [did], "folder_id": fid}).status_code == 200


def test_chuyen_qua_lai_nhieu_lan(user, src):
    a = user.new_folder("A").json()["id"]
    b = user.new_folder("B").json()["id"]
    make_docx(src / "a.docx", ["Số: 5/TB", "Thông báo"])
    user.import_paths(src / "a.docx")
    did = user.docs()["rows"][0]["id"]
    stt = user.doc(did)["stt"]
    for fid in [a, b, a, b, user.state()["pool_id"], a] * 3:
        assert user.post("/docs/move", {"ids": [did], "folder_id": fid}).status_code == 200
    assert user.doc(did)["stt"] == stt


def test_chuyen_vao_thu_muc_khong_ton_tai(user, src):
    make_docx(src / "a.docx", ["x"])
    user.import_paths(src / "a.docx")
    did = user.docs()["rows"][0]["id"]
    r = user.post("/docs/move", {"ids": [did], "folder_id": 99999})
    assert_no_500(r)
    assert r.status_code >= 400


def test_chuyen_van_ban_khong_ton_tai(user):
    fid = user.new_folder("A").json()["id"]
    assert_no_500(user.post("/docs/move", {"ids": [99999], "folder_id": fid}))


def test_chuyen_van_ban_dang_trong_thung_rac(user, src):
    fid = user.new_folder("A").json()["id"]
    make_docx(src / "a.docx", ["x"])
    user.import_paths(src / "a.docx")
    did = user.docs()["rows"][0]["id"]
    user.post("/docs/trash", {"ids": [did]})
    r = user.post("/docs/move", {"ids": [did], "folder_id": fid})
    assert_no_500(r)


def test_dem_so_van_ban_thu_muc_cha(user, src):
    a = user.new_folder("A").json()["id"]
    a1 = user.new_folder("A1", a).json()["id"]
    make_docx(src / "a.docx", ["x"])
    user.import_paths(src / "a.docx", folder_id=a1)
    assert user.docs(folder_id=a)["total"] == 1  # xem thư mục cha thấy cả văn bản thư mục con


def test_doi_ten_thu_muc_cha_giu_tep_con(user, src):
    a = user.new_folder("A").json()["id"]
    a1 = user.new_folder("A1", a).json()["id"]
    make_docx(src / "a.docx", ["x"])
    user.import_paths(src / "a.docx", folder_id=a1)
    assert user.patch(f"/folders/{a}", {"name": "A mới"}).status_code == 200
    f = user.store.q1("SELECT * FROM files")
    assert os.path.isfile(user.store.abs_path(f))
