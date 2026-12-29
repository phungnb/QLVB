"""Sổ đến/đi tự đánh số: cấp tự động theo chiều + năm, không cấp lại, sửa tay chống trùng."""
import datetime
import sqlite3

import pytest

from qlvb.core.db import MIGRATIONS
from qlvb.errors import QlvbError
from qlvb.services import backup
from qlvb.services.store import Store

N = [0]


def nap(store, src, **meta):
    N[0] += 1
    p = src / f"vb{N[0]}.txt"
    p.write_text(f"Văn bản kiểm thử số {N[0]} về điều động cán bộ", encoding="utf-8")
    r = store.import_file(str(p), meta=meta or None)
    assert r["status"] == "ADDED", r
    return r["document_id"]


def test_den_cap_so_lien_tuc(store, src):
    ids = [nap(store, src, flow="DEN", received_date="2026-01-05") for _ in range(3)]
    assert [store.get_doc(i)["received_no"] for i in ids] == ["1", "2", "3"]


def test_di_dem_rieng_khong_lan_den(store, src):
    nap(store, src, flow="DEN", doc_date="2026-02-01")
    nap(store, src, flow="DEN", doc_date="2026-02-02")
    di = nap(store, src, flow="DI", doc_date="2026-02-03")
    assert store.get_doc(di)["sent_no"] == "1"
    assert store.get_doc(di)["received_no"] in ("", None)


def test_dem_rieng_theo_nam_den_theo_ngay_den(store, src):
    a = nap(store, src, flow="DEN", doc_date="2025-12-30", received_date="2026-01-02")
    b = nap(store, src, flow="DEN", doc_date="2025-12-31", received_date="2025-12-31")
    c = nap(store, src, flow="DEN", received_date="2026-03-01")
    assert store.get_doc(a)["received_no"] == "1"  # sổ 2026
    assert store.get_doc(b)["received_no"] == "1"  # sổ 2025
    assert store.get_doc(c)["received_no"] == "2"


def test_di_theo_ngay_van_ban_thieu_thi_ngay_den(store, src):
    a = nap(store, src, flow="DI", doc_date="2024-05-01", received_date="2026-01-01")
    b = nap(store, src, flow="DI", received_date="2024-06-01")
    c = nap(store, src, flow="DI", doc_date="2026-01-01")
    assert store.get_doc(a)["sent_no"] == "1"
    assert store.get_doc(b)["sent_no"] == "2"  # cùng sổ 2024
    assert store.get_doc(c)["sent_no"] == "1"


def test_den_thieu_ngay_den_lay_ngay_van_ban(store, src):
    a = nap(store, src, flow="DEN", doc_date="2023-04-01")
    b = nap(store, src, flow="DEN", received_date="2023-05-01")
    assert (store.get_doc(a)["received_no"], store.get_doc(b)["received_no"]) == ("1", "2")


def test_khong_ngay_thi_nam_nay(store, src):
    y = datetime.date.today().year
    a = nap(store, src, flow="DEN")
    b = nap(store, src, flow="DEN", received_date=f"{y}-01-01")
    assert (store.get_doc(a)["received_no"], store.get_doc(b)["received_no"]) == ("1", "2")


def test_noi_bo_va_khong_chieu_khong_cap_so(store, src):
    a = nap(store, src, flow="NOI_BO", doc_date="2026-01-01")
    b = nap(store, src)
    for i in (a, b):
        d = store.get_doc(i)
        assert not d["received_no"] and not d["sent_no"]


def test_doi_chieu_cap_so_doi_lai_giu_so_cu(store, src):
    i = nap(store, src, doc_date="2026-01-10")
    store.update_docs([i], {"flow": "DEN"})
    assert store.get_doc(i)["received_no"] == "1"
    store.update_docs([i], {"flow": "DI"})
    d = store.get_doc(i)
    assert d["sent_no"] == "1" and d["received_no"] == "1"
    store.update_docs([i], {"flow": "NOI_BO"})
    store.update_docs([i], {"flow": "DEN"})
    assert store.get_doc(i)["received_no"] == "1"  # không cấp số mới


def test_doi_chieu_hang_loat_cap_so_rieng_tung_van_ban(store, src):
    ids = [nap(store, src, doc_date="2026-01-10") for _ in range(4)]
    store.update_docs(ids, {"flow": "DI"})
    assert [store.get_doc(i)["sent_no"] for i in ids] == ["1", "2", "3", "4"]


def test_xoa_vinh_vien_khong_cap_lai_so(store, src):
    a = nap(store, src, flow="DEN", received_date="2026-01-01")
    nap(store, src, flow="DEN", received_date="2026-01-02")
    store.trash_docs([a])
    c = nap(store, src, flow="DEN", received_date="2026-01-03")
    assert store.get_doc(c)["received_no"] == "3"  # số 1 đang ở thùng rác vẫn không cấp lại
    store.purge_trash(ids=[a])
    d = nap(store, src, flow="DEN", received_date="2026-01-04")
    assert store.get_doc(d)["received_no"] == "4"


def test_sua_tay_trung_bi_chan_va_khong_luu(store, src):
    a = nap(store, src, flow="DEN", received_date="2026-01-01")
    b = nap(store, src, flow="DEN", received_date="2026-01-02")
    with pytest.raises(QlvbError, match="Số đến 1 năm 2026 đã dùng"):
        store.update_docs([b], {"received_no": "1"})
    assert store.get_doc(b)["received_no"] == "2"
    with pytest.raises(QlvbError, match="đã dùng"):
        store.update_docs([b], {"received_no": "001"})  # 001 cũng là số 1
    assert store.get_doc(a)["received_no"] == "1"


def test_sua_tay_so_di_trung_bi_chan(store, src):
    nap(store, src, flow="DI", doc_date="2026-01-01")
    b = nap(store, src, flow="DI", doc_date="2026-01-02")
    with pytest.raises(QlvbError, match="Số đi 1 năm 2026 đã dùng"):
        store.update_docs([b], {"sent_no": "1"})


def test_sua_tay_so_lon_thi_cap_tiep_theo_sau_no(store, src):
    a = nap(store, src, flow="DI", doc_date="2026-01-01")
    store.update_docs([a], {"sent_no": "10"})
    b = nap(store, src, flow="DI", doc_date="2026-01-02")
    assert store.get_doc(b)["sent_no"] == "11"


def test_cung_so_khac_nam_hoac_khac_chieu_thi_duoc(store, src):
    nap(store, src, flow="DEN", received_date="2025-01-01")
    b = nap(store, src, flow="DEN", received_date="2026-01-01")
    store.update_docs([b], {"received_no": "1"})  # trùng số nhưng khác năm: được
    c = nap(store, src, flow="DI", doc_date="2026-01-01")
    assert store.get_doc(c)["sent_no"] == "1"  # sổ đi riêng


def test_nap_voi_so_tay_va_trung_so_tay(store, src):
    a = nap(store, src, flow="DEN", received_date="2026-01-01", received_no="7")
    b = nap(store, src, flow="DEN", received_date="2026-01-02")
    assert (store.get_doc(a)["received_no"], store.get_doc(b)["received_no"]) == ("7", "8")
    with pytest.raises(QlvbError, match="đã dùng"):
        nap(store, src, flow="DEN", received_date="2026-01-03", received_no="7")
    assert store.list_docs(flow="DEN")["total"] == 2  # văn bản trùng số không được nạp


def test_so_cu_nhap_tay_truoc_khi_co_bo_dem(store, src):
    """Dữ liệu cũ: số đến nhập tay, chưa có bộ đếm -> cấp tiếp sau số lớn nhất đang có."""
    old = nap(store, src, doc_date="2026-01-01")
    with store.lock, store.tx():
        store.db.execute("UPDATE documents SET flow='DEN', received_no='9', received_date='2026-01-01' WHERE id=?",
                         (old,))
        store.db.execute("DELETE FROM register_counters")
    new = nap(store, src, flow="DEN", received_date="2026-02-01")
    assert store.get_doc(new)["received_no"] == "10"


def test_xoa_so_roi_dat_lai_chieu_cap_so_moi_khong_trung_so_cu(store, src):
    a = nap(store, src, flow="DEN", received_date="2026-01-01")
    store.update_docs([a], {"received_no": ""})
    assert not store.get_doc(a)["received_no"]
    store.update_docs([a], {"flow": "DEN"})
    assert store.get_doc(a)["received_no"] == "2"


def test_doi_ngay_sang_nam_khac_gay_trung_bi_chan(store, src):
    nap(store, src, flow="DEN", received_date="2025-01-01")  # số 1 năm 2025
    b = nap(store, src, flow="DEN", received_date="2026-01-01")  # số 1 năm 2026
    with pytest.raises(QlvbError, match="đã dùng"):
        store.update_docs([b], {"received_date": "2025-06-01"})
    assert store.get_doc(b)["received_date"] == "2026-01-01"


def test_sua_hang_loat_cung_mot_so_bi_chan_ca_dot(store, src):
    ids = [nap(store, src, flow="DEN", received_date="2026-01-01") for _ in range(2)]
    with pytest.raises(QlvbError, match="đã dùng"):
        store.update_docs(ids, {"received_no": "5"})
    assert [store.get_doc(i)["received_no"] for i in ids] == ["1", "2"]


def test_chieu_khong_hop_le_khi_nap(store, src):
    with pytest.raises(QlvbError, match="Luồng văn bản không hợp lệ"):
        nap(store, src, flow="DEN_DI")
    assert store.list_docs()["total"] == 0


def test_tim_theo_so_di(store, src):
    a = nap(store, src, flow="DI", doc_date="2026-01-01", sent_no="777", summary="Công văn gửi huyện")
    assert store.list_docs(q="777")["rows"][0]["id"] == a
    assert store.list_docs(q="cong van gui huyen")["total"] == 1  # không dấu vẫn ra


def test_xuat_so_den_xlsx_doc_lai(store, src, tmp_path):
    nap(store, src, flow="DEN", received_date="2026-02-01", summary="Văn bản đến thứ hai")
    nap(store, src, flow="DEN", received_date="2026-01-01", summary="Văn bản đến thứ nhất")
    nap(store, src, flow="DEN", received_date="2025-01-01", summary="Văn bản năm cũ")
    nap(store, src, flow="DI", doc_date="2026-01-01", summary="Văn bản đi không vào sổ đến")
    out = str(tmp_path / "so_den.xlsx")
    r = backup.export_register(store, out, year=2026, flow="DEN")
    assert r["rows"] == 2
    from openpyxl import load_workbook
    ws = load_workbook(out).active
    rows = list(ws.iter_rows(values_only=True))
    assert "SỔ ĐĂNG KÝ VĂN BẢN ĐẾN NĂM 2026" in rows[0][0]
    assert "Số đến" in rows[2] and "Số đi" in rows[2]
    col = rows[2].index("Số đến")
    assert [row[col] for row in rows[3:]] == ["1", "2"]  # xếp theo số đến


def test_xuat_so_di_xlsx_va_van_ban_khong_ngay(store, src, tmp_path):
    y = datetime.date.today().year
    nap(store, src, flow="DI", summary="Công văn đi không ghi ngày")
    nap(store, src, flow="DI", doc_date="2020-01-01", summary="Công văn đi năm cũ")
    out = str(tmp_path / "so_di.xlsx")
    assert backup.export_register(store, out, year=y, flow="DI")["rows"] == 1
    assert backup.export_register(store, out, year=2020, flow="DI")["rows"] == 1
    from openpyxl import load_workbook
    ws = load_workbook(out).active
    rows = list(ws.iter_rows(values_only=True))
    assert rows[3][rows[2].index("Số đi")] == "1"
    assert "năm cũ" in rows[3][rows[2].index("Trích yếu nội dung")]


def test_migration_tu_ban_cu(store, src, tmp_path):
    i = nap(store, src, summary="Văn bản có từ bản cũ")
    root = store.root
    store.close()
    db = sqlite3.connect(f"{root}/data/vault.db")
    db.execute("DROP TABLE register_counters")
    db.execute("ALTER TABLE documents DROP COLUMN sent_no")
    db.execute("UPDATE meta SET value='2' WHERE key='schema_version'")
    db.commit(); db.close()
    s2 = Store(root)
    try:
        assert s2.get_doc(i)["summary"] == "Văn bản có từ bản cũ"
        assert s2.q1("SELECT value FROM meta WHERE key='schema_version'")["value"] == str(max(MIGRATIONS))
        s2.update_docs([i], {"flow": "DI", "doc_date": "2026-01-01"})
        assert s2.get_doc(i)["sent_no"] == "1"
    finally:
        s2.close()
