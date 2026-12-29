"""Nhóm 21 - Nhật ký thao tác (mục H): xem/lọc theo văn bản, thao tác, ngày, chữ không dấu;
xuất Excel; nhập sai/trống; phân trang."""
import datetime
import os

import pytest
from openpyxl import load_workbook

from helpers import make_docx

from .kit import assert_no_500


def _import(user, src, name="a.docx", text="Văn bản mẫu"):
    make_docx(src / name, [text])
    user.import_paths(src / name)
    return max(r["id"] for r in user.docs(limit=1000)["rows"])


def _audit(user, **params):
    r = user.get("/audit", params=params)
    assert_no_500(r)
    return r


def _seed(user, src):
    d1 = _import(user, src, "1.docx", "Hợp đồng lao động")
    d2 = _import(user, src, "2.docx", "Quyết định điều động")
    fid = user.new_folder("Hợp đồng").json()["id"]
    user.post("/docs/move", {"ids": [d1], "folder_id": fid})
    user.edit([d2], summary="Điều động cán bộ phòng Kỹ thuật")
    user.post("/docs/trash", {"ids": [d2]})
    return d1, d2, fid


def test_01_xem_nhat_ky_moi_nhat_truoc(user, src):
    _seed(user, src)
    r = _audit(user)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] >= 6
    assert body["rows"][0]["action"] == "TRASH"
    assert body["rows"][0]["action_label"] == "Đưa vào Thùng rác"
    assert body["rows"][0]["stt"] and body["rows"][0]["created_at"]


def test_02_danh_sach_loai_thao_tac_cho_o_chon(user, src):
    _seed(user, src)
    acts = {a["action"]: a for a in _audit(user).json()["actions"]}
    assert acts["IMPORT"]["n"] == 2
    assert acts["IMPORT"]["label"] == "Nạp vào kho"
    assert acts["FOLDER_CREATE"]["label"] == "Tạo thư mục"


def test_03_loc_theo_stt(user, src):
    d1, _, _ = _seed(user, src)
    stt = user.doc(d1)["stt"]
    body = _audit(user, document_id=stt).json()
    assert body["rows"] and all(x["document_id"] == d1 for x in body["rows"])


def test_04_loc_theo_id(user, src):
    _, d2, _ = _seed(user, src)
    body = _audit(user, document_id=d2).json()
    assert {x["action"] for x in body["rows"]} >= {"IMPORT", "UPDATE", "TRASH"}


def test_05_stt_khong_ton_tai_bao_ro(user, src):
    _seed(user, src)
    r = _audit(user, document_id="2026-9999")
    assert r.status_code == 400 and "Không tìm thấy văn bản" in r.json()["error"]


def test_06_loc_theo_thao_tac(user, src):
    _seed(user, src)
    body = _audit(user, action="MOVE").json()
    assert body["total"] == 1 and body["rows"][0]["action_label"] == "Chuyển thư mục"


def test_07_thao_tac_la_thi_trong_khong_loi(user, src):
    _seed(user, src)
    body = _audit(user, action="BAY_LEN_TROI").json()
    assert body["total"] == 0 and body["rows"] == []


def test_08_loc_hom_nay(user, src):
    _seed(user, src)
    today = datetime.date.today().isoformat()
    assert _audit(user, date_from=today, date_to=today).json()["total"] >= 6
    assert _audit(user, date_to="2020-01-01").json()["total"] == 0


def test_09_loc_khoang_ngay_cu(user, src):
    _seed(user, src)
    with user.store.lock, user.store.tx():
        user.store.db.execute(
            "UPDATE audit_logs SET created_at='2026-01-15 09:00:00' WHERE action='IMPORT'")
    assert _audit(user, date_from="2026-01-01", date_to="2026-01-31").json()["total"] == 2
    assert _audit(user, date_from="2026-01-16").json()["total"] >= 4


@pytest.mark.parametrize("params", [{"date_from": "2026-02-31"}, {"date_to": "31/02/2026"},
                                    {"date_from": "hôm qua"}, {"date_from": "2026-12-31", "date_to": "2026-01-01"},
                                    {"date_from": "1800-01-01"}])
def test_10_ngay_sai_bao_ro(user, params):
    r = _audit(user, **params)
    assert r.status_code == 400 and r.json()["error"]


@pytest.mark.parametrize("q", ["thung rac", "Thùng rác", "THUNG RAC", "dua vao thung rac"])
def test_11_tim_khong_dau(user, src, q):
    _seed(user, src)
    body = _audit(user, q=q).json()
    assert body["total"] == 1 and body["rows"][0]["action"] == "TRASH"


def test_12_tim_trong_chi_tiet_co_dau_va_khong_dau(user, src):
    _seed(user, src)
    for q in ("Kỹ thuật", "ky thuat", "KY THUAT"):
        body = _audit(user, q=q).json()
        assert body["total"] == 1 and body["rows"][0]["action"] == "UPDATE"


def test_13_tim_khong_thay(user, src):
    _seed(user, src)
    assert _audit(user, q="chu nay khong he co").json()["total"] == 0
    assert _audit(user, q="").json()["total"] >= 6  # để trống = xem tất cả


def test_14_ket_hop_nhieu_bo_loc(user, src):
    d1, _, _ = _seed(user, src)
    body = _audit(user, document_id=d1, action="MOVE", q="hop dong").json()
    assert body["total"] == 1
    assert _audit(user, document_id=d1, action="TRASH").json()["total"] == 0


def test_15_phan_trang(user, src):
    _seed(user, src)
    total = _audit(user).json()["total"]
    ids = []
    for off in range(0, total, 2):
        page = _audit(user, limit=2, offset=off).json()
        assert page["total"] == total
        ids += [x["id"] for x in page["rows"]]
    assert len(ids) == total and len(set(ids)) == total
    assert _audit(user, limit=2, offset=total + 5).json()["rows"] == []


def test_16_gioi_han_trang_bi_keo_ve_hop_ly(user, src):
    _seed(user, src)
    assert _audit(user, limit=0).json()["limit"] == 1
    assert _audit(user, limit=99999).json()["limit"] == 1000
    assert _audit(user, offset=-3).json()["offset"] == 0


def test_17_kho_trong_chua_co_nhat_ky(user):
    body = _audit(user).json()
    assert body["total"] == 0 and body["rows"] == [] and body["actions"] == []


def test_18_xuat_excel_tat_ca(user, src):
    _seed(user, src)
    r = user.post("/audit/export", {})
    assert_no_500(r)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["rows"] == body["total"] >= 6
    assert os.path.isfile(body["path"]) and body["path"].endswith(".xlsx")
    assert os.path.basename(os.path.dirname(body["path"])) == "exports"
    ws = load_workbook(body["path"]).active
    assert ws["A1"].value == "NHẬT KÝ THAO TÁC"
    assert ws.max_row == 3 + body["rows"]


def test_19_xuat_excel_theo_bo_loc(user, src):
    _seed(user, src)
    r = user.post("/audit/export", {"action": "IMPORT"})
    assert r.json()["rows"] == 2
    ws = load_workbook(r.json()["path"]).active
    assert ws.cell(row=4, column=2).value == "Nạp vào kho"
    assert ws.cell(row=4, column=3).value  # có STT


def test_20_xuat_khong_co_dong_nao_bao_ro(user, src):
    _seed(user, src)
    r = user.post("/audit/export", {"action": "BAY_LEN_TROI"})
    assert_no_500(r)
    assert r.status_code == 400 and "Không có dòng nhật ký" in r.json()["error"]


def test_21_xuat_ngay_sai_bao_ro(user):
    r = user.post("/audit/export", {"date_from": "2026-02-31"})
    assert_no_500(r)
    assert r.status_code == 400 and r.json()["error"]


def test_22_xuat_theo_stt_va_chu_tim(user, src):
    _, d2, _ = _seed(user, src)
    stt = user.doc(d2)["stt"]
    r = user.post("/audit/export", {"document_id": stt, "q": "ky thuat"})
    assert r.status_code == 200 and r.json()["rows"] == 1
    ws = load_workbook(r.json()["path"]).active
    assert ws.cell(row=4, column=3).value == stt
    assert "Kỹ thuật" in str(ws.cell(row=4, column=5).value)


def test_23_nhat_ky_van_ban_da_xoa_vinh_vien(user, src):
    did = _import(user, src)
    user.post("/docs/trash", {"ids": [did]})
    user.post("/docs/purge", {"ids": [did]})
    body = _audit(user, action="PURGE").json()
    assert body["total"] == 1
    assert body["rows"][0]["action_label"] == "Xóa vĩnh viễn"
    assert body["rows"][0]["stt"] is None  # văn bản đã mất, dòng nhật ký vẫn xem được
