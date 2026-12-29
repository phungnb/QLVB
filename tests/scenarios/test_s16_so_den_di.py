"""Nhóm 16 - Sổ đến/đi: người dùng đặt chiều, sửa số tay, xuất sổ theo năm qua đúng API giao diện gọi."""
import datetime

import pytest

from .kit import assert_no_500

N = [0]


def nap(user, src, noi_dung="Văn bản về điều động cán bộ"):
    N[0] += 1
    p = src / f"vb{N[0]}.txt"
    p.write_text(f"{noi_dung} (bản {N[0]})", encoding="utf-8")
    job = user.import_paths(p)
    assert job["result"]["ADDED"] == 1, job
    return max(r["id"] for r in user.docs(limit=1000)["rows"])


def test_dat_den_duoc_cap_so_den(user, src):
    i = nap(user, src)
    assert user.edit([i], flow="DEN", received_date="2026-01-05").status_code == 200
    d = user.doc(i)
    assert d["received_no"] == "1" and not d["sent_no"]


def test_den_thu_hai_noi_tiep_so(user, src):
    a, b = nap(user, src), nap(user, src)
    user.edit([a], flow="DEN", received_date="2026-01-05")
    user.edit([b], flow="DEN", received_date="2026-01-06")
    assert (user.doc(a)["received_no"], user.doc(b)["received_no"]) == ("1", "2")


def test_di_dem_rieng(user, src):
    a, b = nap(user, src), nap(user, src)
    user.edit([a], flow="DEN", received_date="2026-01-05")
    user.edit([b], flow="DI", doc_date="2026-01-05")
    assert user.doc(b)["sent_no"] == "1"


def test_chon_nhieu_dat_den_cung_luc(user, src):
    ids = [nap(user, src) for _ in range(3)]
    r = user.edit(ids, flow="DEN", received_date="2026-02-01")
    assert r.status_code == 200
    assert [user.doc(i)["received_no"] for i in ids] == ["1", "2", "3"]


def test_sua_so_tay_duoc(user, src):
    i = nap(user, src)
    user.edit([i], flow="DI", doc_date="2026-01-05")
    assert user.edit([i], sent_no="25").status_code == 200
    assert user.doc(i)["sent_no"] == "25"


def test_sua_so_den_trung_bao_loi_tieng_viet(user, src):
    a, b = nap(user, src), nap(user, src)
    user.edit([a], flow="DEN", received_date="2026-01-05")
    user.edit([b], flow="DEN", received_date="2026-01-06")
    r = user.edit([b], received_no="1")
    assert_no_500(r)
    assert r.status_code == 400 and "Số đến 1 năm 2026 đã dùng" in r.json()["error"]
    assert user.doc(b)["received_no"] == "2"


def test_sua_so_di_trung_bao_loi(user, src):
    a, b = nap(user, src), nap(user, src)
    user.edit([a], flow="DI", doc_date="2026-01-05")
    user.edit([b], flow="DI", doc_date="2026-01-06")
    r = user.edit([b], sent_no="01")
    assert r.status_code == 400 and "Số đi" in r.json()["error"]


def test_cung_so_khac_nam_khong_bao_trung(user, src):
    a, b = nap(user, src), nap(user, src)
    user.edit([a], flow="DEN", received_date="2025-01-05")
    user.edit([b], flow="DEN", received_date="2026-01-05")
    assert user.doc(a)["received_no"] == user.doc(b)["received_no"] == "1"


def test_xoa_vao_thung_rac_khong_cap_lai(user, src):
    a = nap(user, src)
    user.edit([a], flow="DEN", received_date="2026-01-05")
    assert user.post("/docs/trash", {"ids": [a]}).status_code == 200
    b = nap(user, src)
    user.edit([b], flow="DEN", received_date="2026-01-06")
    assert user.doc(b)["received_no"] == "2"


def test_xoa_vinh_vien_khong_cap_lai(user, src):
    a = nap(user, src)
    user.edit([a], flow="DI", doc_date="2026-01-05")
    user.post("/docs/trash", {"ids": [a]})
    assert user.post("/docs/purge", {"ids": [a]}).json()["purged"] == 1
    b = nap(user, src)
    user.edit([b], flow="DI", doc_date="2026-01-06")
    assert user.doc(b)["sent_no"] == "2"


def test_doi_chieu_qua_lai_giu_so(user, src):
    i = nap(user, src)
    user.edit([i], flow="DEN", received_date="2026-01-05")
    user.edit([i], flow="DI", doc_date="2026-01-06")
    user.edit([i], flow="DEN")
    d = user.doc(i)
    assert d["received_no"] == "1" and d["sent_no"] == "1"


def test_noi_bo_khong_co_so(user, src):
    i = nap(user, src)
    user.edit([i], flow="NOI_BO")
    d = user.doc(i)
    assert not d["received_no"] and not d["sent_no"]


def test_chieu_sai_bao_loi(user, src):
    i = nap(user, src)
    r = user.edit([i], flow="DEN_DI")
    assert_no_500(r)
    assert r.status_code == 400


def test_de_trong_so_roi_dat_lai_chieu(user, src):
    i = nap(user, src)
    user.edit([i], flow="DEN", received_date="2026-01-05")
    assert user.edit([i], received_no="").status_code == 200
    assert not user.doc(i)["received_no"]
    user.edit([i], flow="DEN")
    assert user.doc(i)["received_no"] == "2"


def test_so_tay_co_dau_cach_thua(user, src):
    i = nap(user, src)
    user.edit([i], flow="DI", doc_date="2026-01-05")
    user.edit([i], sent_no="  12  ")
    assert user.doc(i)["sent_no"] == "12"


def test_xuat_so_den_theo_nam(user, src):
    for ngay in ("2026-01-05", "2026-02-05", "2025-01-05"):
        i = nap(user, src)
        user.edit([i], flow="DEN", received_date=ngay)
    r = user.post("/export", {"flow": "DEN", "year": 2026})
    assert r.status_code == 200 and r.json()["rows"] == 2
    from openpyxl import load_workbook
    ws = load_workbook(r.json()["path"]).active
    rows = list(ws.iter_rows(values_only=True))
    col = rows[2].index("Số đến")
    assert [row[col] for row in rows[3:]] == ["1", "2"]


def test_xuat_so_di_theo_nam(user, src):
    i = nap(user, src, "Công văn gửi Ủy ban nhân dân huyện")
    user.edit([i], flow="DI", doc_date="2026-03-01")
    r = user.post("/export", {"flow": "DI", "year": 2026})
    assert r.json()["rows"] == 1
    from openpyxl import load_workbook
    ws = load_workbook(r.json()["path"]).active
    rows = list(ws.iter_rows(values_only=True))
    assert rows[3][rows[2].index("Số đi")] == "1"
    assert "SỔ ĐĂNG KÝ VĂN BẢN ĐI NĂM 2026" in rows[0][0]


def test_xuat_so_nam_khong_co_van_ban(user, src):
    i = nap(user, src)
    user.edit([i], flow="DEN", received_date="2026-01-05")
    r = user.post("/export", {"flow": "DEN", "year": 1999})
    assert_no_500(r)
    assert r.json()["rows"] == 0


@pytest.mark.parametrize("params", [{"flow": "DEN", "year": -1}, {"flow": "KHONG_CO", "year": 2026},
                                    {"flow": "DI", "year": 0}, {"flow": "", "year": 2026}])
def test_xuat_so_tham_so_la_khong_loi_500(user, src, params):
    nap(user, src)
    assert_no_500(user.post("/export", params))


def test_van_ban_khong_ngay_vao_so_nam_nay(user, src):
    i = nap(user, src)
    user.edit([i], flow="DI")
    y = datetime.date.today().year
    assert user.doc(i)["sent_no"] == "1"
    assert user.post("/export", {"flow": "DI", "year": y}).json()["rows"] == 1


def test_tim_khong_dau_va_theo_so(user, src):
    i = nap(user, src, "Quyết định điều động cán bộ về xã")
    user.edit([i], flow="DEN", received_date="2026-01-05", received_no="888")
    assert user.docs(q="dieu dong can bo")["total"] >= 1
    assert user.docs(q="888")["rows"][0]["id"] == i


def test_danh_sach_co_so_den_so_di(user, src):
    i = nap(user, src)
    user.edit([i], flow="DI", doc_date="2026-01-05")
    row = [r for r in user.docs(flow="DI")["rows"] if r["id"] == i][0]
    assert row["sent_no"] == "1"
