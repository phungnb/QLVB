"""Nhật ký thao tác (mục H): lọc theo văn bản/thao tác/ngày/chữ không dấu, phân trang, xuất Excel."""
import os

import pytest
from openpyxl import load_workbook

from helpers import make_docx
from qlvb.errors import QlvbError


def _doc(store, src, name="a.docx", text="Văn bản mẫu"):
    make_docx(src / name, [text])
    return store.import_file(str(src / name))["document_id"]


def _seed(store, src):
    d1 = _doc(store, src, "1.docx", "Hợp đồng lao động")
    d2 = _doc(store, src, "2.docx", "Quyết định điều động")
    fid = store.create_folder("Hợp đồng")
    store.move_docs([d1], fid)
    store.update_docs([d2], {"summary": "Điều động cán bộ phòng Kỹ thuật"})
    store.trash_docs([d2])
    return d1, d2, fid


def test_liet_ke_moi_nhat_truoc_kem_nhan_tieng_viet(store, src):
    _seed(store, src)
    r = store.audit_list()
    assert r["total"] >= 6
    assert r["rows"][0]["action"] == "TRASH"
    assert r["rows"][0]["action_label"] == "Đưa vào Thùng rác"
    assert all(x["action_label"] for x in r["rows"])
    acts = {a["action"]: a for a in r["actions"]}
    assert acts["IMPORT"]["n"] == 2 and acts["IMPORT"]["label"] == "Nạp vào kho"


def test_loc_theo_van_ban_id_va_stt(store, src):
    d1, d2, _ = _seed(store, src)
    stt = store.get_doc(d1)["stt"]
    for key in (d1, str(d1), stt):
        r = store.audit_list(document_id=key)
        assert r["rows"] and all(x["document_id"] == d1 for x in r["rows"])
        assert all(x["stt"] == stt for x in r["rows"])
    with pytest.raises(QlvbError, match="Không tìm thấy văn bản"):
        store.audit_list(document_id="2026-9999")


def test_loc_theo_thao_tac(store, src):
    _seed(store, src)
    r = store.audit_list(action="MOVE")
    assert r["total"] == 1 and r["rows"][0]["action_label"] == "Chuyển thư mục"
    assert store.audit_list(action="KHONG_CO")["total"] == 0  # thao tác lạ: trống, không lỗi


def test_loc_theo_ngay(store, src):
    _seed(store, src)
    with store.lock, store.tx():
        store.db.execute("UPDATE audit_logs SET created_at='2026-01-15 09:00:00' WHERE action='IMPORT'")
    assert store.audit_list(date_from="2026-01-01", date_to="2026-01-31")["total"] == 2
    assert store.audit_list(date_from="2026-01-16")["total"] == store.audit_list()["total"] - 2
    assert store.audit_list(date_to="2025-12-31")["total"] == 0


@pytest.mark.parametrize("kw", [{"date_from": "31/02/2026"}, {"date_from": "2026-02-31"},
                                {"date_to": "hôm qua"}, {"date_from": "2026-12-31", "date_to": "2026-01-01"}])
def test_ngay_sai_bao_ro(store, kw):
    with pytest.raises(QlvbError):
        store.audit_list(**kw)


@pytest.mark.parametrize("q", ["thung rac", "Thùng rác", "THÙNG RÁC", "trash"])
def test_tim_khong_dau_theo_nhan_va_ma(store, src, q):
    _seed(store, src)
    r = store.audit_list(q=q)
    assert r["total"] == 1 and r["rows"][0]["action"] == "TRASH"


def test_tim_trong_chi_tiet(store, src):
    _seed(store, src)
    r = store.audit_list(q="ky thuat")  # chi tiết UPDATE chứa "phòng Kỹ thuật"
    assert r["total"] == 1 and r["rows"][0]["action"] == "UPDATE"
    assert "Kỹ thuật" in r["rows"][0]["detail_text"]
    assert store.audit_list(q="khong co chu nay")["total"] == 0
    assert store.audit_list(q="%_")["total"] == 0  # ký tự đặc biệt không thành mẫu khớp tất cả


def test_phan_trang(store, src):
    _seed(store, src)
    total = store.audit_list()["total"]
    p1 = store.audit_list(limit=2, offset=0)
    p2 = store.audit_list(limit=2, offset=2)
    assert len(p1["rows"]) == 2 and len(p2["rows"]) == 2
    assert not ({x["id"] for x in p1["rows"]} & {x["id"] for x in p2["rows"]})
    assert store.audit_list(limit=2, offset=total + 10)["rows"] == []
    assert store.audit_list(limit=0)["limit"] == 1
    assert store.audit_list(limit=99999)["limit"] == 1000
    assert store.audit_list(offset=-5)["offset"] == 0


def test_trong(store):
    r = store.audit_list()
    assert r["rows"] == [] and r["total"] == 0 and r["actions"] == []


def test_xuat_excel_doc_lai(store, src, tmp_path):
    _seed(store, src)
    out = str(tmp_path / "nhat_ky.xlsx")
    r = store.export_audit_xlsx(out, action="IMPORT")
    assert r["rows"] == 2 and os.path.isfile(out)
    ws = load_workbook(out).active
    assert ws["A1"].value == "NHẬT KÝ THAO TÁC"
    assert [c.value for c in ws[3]] == ["Thời gian", "Thao tác", "STT", "Trích yếu", "Chi tiết"]
    assert ws.cell(row=4, column=2).value == "Nạp vào kho"
    assert ws.max_row == 5  # tiêu đề + dòng phụ + hàng cột + 2 dòng dữ liệu


def test_xuat_trong_bao_ro(store, tmp_path):
    with pytest.raises(QlvbError, match="Không có dòng nhật ký"):
        store.export_audit_xlsx(str(tmp_path / "x.xlsx"), action="IMPORT")


def test_xuat_chu_dau_bang_khong_thanh_cong_thuc(store, src, tmp_path):
    did = _doc(store, src)
    store.update_docs([did], {"summary": "=1+1 nguy hiểm"})
    out = str(tmp_path / "x.xlsx")
    store.export_audit_xlsx(out, action="UPDATE")
    ws = load_workbook(out).active
    vals = [c.value for row in ws.iter_rows(min_row=4) for c in row]
    assert any(isinstance(v, str) and v.startswith("'=") for v in vals)
    assert not any(isinstance(v, str) and v.startswith("=") for v in vals)
