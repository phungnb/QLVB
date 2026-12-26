"""Nhóm 19 - Cây thư mục mẫu theo năm: tạo, chạy lại, sửa mẫu, năm sai, dòng trống/sai, tên có dấu."""
import datetime

import pytest

from helpers import make_docx

from .kit import H, assert_no_500


def ten_thu_muc(user):
    return sorted(f["name"] for f in user.state()["folders"] if not f["is_pool"])


def test_lay_mau_mac_dinh(user):
    r = user.get("/folder-template")
    assert r.status_code == 200
    lines = r.json()["lines"]
    assert lines and all("{year}" in x for x in lines)


def test_tao_cay_va_chay_lai_khong_trung(user):
    r = user.post("/folders/tree", {"year": "2027"})
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 7 and r.json()["skipped"] == 0
    assert "2027" in ten_thu_muc(user) and "01. Đảng ủy" in ten_thu_muc(user)
    r2 = user.post("/folders/tree", {"year": "2027"})
    assert r2.json()["created"] == 0 and r2.json()["skipped"] == 7
    assert len(ten_thu_muc(user)) == 7


def test_tao_cay_nam_mac_dinh(user):
    r = user.post("/folders/tree", {})
    assert r.status_code == 200
    assert r.json()["year"] == datetime.date.today().year


def test_nam_khac(user):
    user.post("/folders/tree", {"year": 2026})
    r = user.post("/folders/tree", {"year": 2028})
    assert r.json()["created"] == 7
    assert {"2026", "2028"} <= set(ten_thu_muc(user))


@pytest.mark.parametrize("year", ["abc", "27", "", "năm 2027", 1800, 9999])
def test_nam_sai(user, year):
    r = user.post("/folders/tree", {"year": year})
    assert_no_500(r)
    if year == "":
        assert r.status_code == 200  # để trống = năm nay
    else:
        assert r.status_code == 400 and "Năm" in r.json()["error"]
        assert ten_thu_muc(user) == []


def test_sua_mau_bang_textarea(user):
    r = user.c.put("/api/folder-template", headers=H,
                   json={"template": "{year}/Văn thư đến\n{year}/Văn thư đi\n"})
    assert r.status_code == 200, r.text
    assert user.get("/folder-template").json()["lines"] == ["{year}/Văn thư đến", "{year}/Văn thư đi"]
    r = user.post("/folders/tree", {"year": "2027"})
    assert r.json()["created"] == 3
    assert {"Văn thư đến", "Văn thư đi"} <= set(ten_thu_muc(user))


def test_sua_mau_bang_danh_sach(user):
    r = user.c.put("/api/folder-template", headers=H,
                   json={"lines": ["{year}/Hồ sơ Đảng", "{year}/Hồ sơ Đảng/Chi bộ 1"]})
    assert r.status_code == 200
    r = user.post("/folders/tree", {"year": "2027"})
    assert r.json()["created"] == 3
    assert "Chi bộ 1" in ten_thu_muc(user)


@pytest.mark.parametrize("template", [
    "", "   \n\n", "{year}//Văn thư", "{nam}/Văn thư", "a/b/c/d/e", "{year}/../Ngoài kho",
])
def test_mau_sai_bao_loi_ro(user, template):
    r = user.c.put("/api/folder-template", headers=H,
                   json={"template": template})
    assert_no_500(r)
    assert r.status_code == 400 and r.json()["error"]
    assert ten_thu_muc(user) == []


def test_mau_dong_trong_va_ghi_chu(user):
    r = user.c.put("/api/folder-template", headers=H,
                   json={"template": "\n# mẫu của đơn vị\n{year}/Một\n\n{year}/Hai\n"})
    assert r.status_code == 200
    assert r.json()["lines"] == ["{year}/Một", "{year}/Hai"]


def test_thu_muc_da_co_khong_dau(user):
    nam = user.new_folder("2027").json()["id"]
    user.new_folder("01. Dang uy", nam)
    r = user.post("/folders/tree", {"year": "2027"})
    assert r.json()["skipped"] == 2 and r.json()["created"] == 5
    assert ten_thu_muc(user).count("01. Dang uy") == 1


def test_tao_cay_roi_nap_van_ban_vao(user, src):
    user.post("/folders/tree", {"year": "2027"})
    folders = {f["name"]: f["id"] for f in user.state()["folders"]}
    p = src / "a.docx"
    make_docx(p, ["Công văn đến năm 2027"])
    user.import_paths(p, folder_id=folders["06. Hành chính - Văn thư"])
    assert user.docs(folder_id=folders["2027"])["total"] == 1  # xem cả cây con


def test_mau_bon_cap_va_nam_cap(user):
    r = user.c.put("/api/folder-template", headers=H,
                   json={"template": "{year}/a/b/c"})
    assert r.status_code == 200
    assert user.post("/folders/tree", {"year": "2027"}).json()["created"] == 4
    r = user.c.put("/api/folder-template", headers=H,
                   json={"template": "{year}/a/b/c/d"})
    assert r.status_code == 400 and "4" in r.json()["error"]
