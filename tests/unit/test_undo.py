"""Hoàn tác (mục G): ghi trạng thái cũ trước khi làm, lùi dần, lỗi tệp đang mở không hỏng dữ liệu."""
import os

import pytest

from helpers import make_docx
from qlvb.core.db import MIGRATIONS
from qlvb.errors import QlvbError


def _doc(store, src, name="a.docx", text="Văn bản mẫu", folder_id=None):
    make_docx(src / name, [text])
    return store.import_file(str(src / name), folder_id=folder_id)["document_id"]


def _file(store, doc_id):
    return store.q1("SELECT f.* FROM files f JOIN documents d ON d.current_file_id=f.id WHERE d.id=?", (doc_id,))


def test_chua_co_gi_de_hoan_tac(store):
    assert store.undo_info() is None
    with pytest.raises(QlvbError, match="Không có thao tác nào để hoàn tác"):
        store.undo_last()


def test_hoan_tac_chuyen_thu_muc(store, src):
    fid = store.create_folder("Hợp đồng")
    did = _doc(store, src)
    store.move_docs([did], fid)
    assert store.get_doc(did)["folder_id"] == fid
    info = store.undo_info()
    assert "Hợp đồng" in info["description"]
    r = store.undo_last()
    assert r["kind"] == "move"
    assert store.get_doc(did)["folder_id"] == store.pool_id
    assert os.path.isfile(store.abs_path(_file(store, did)))
    assert store.undo_info() is None  # hoàn tác không tự sinh mục hoàn tác mới


def test_hoan_tac_chuyen_nhieu_tu_nhieu_thu_muc(store, src):
    a = store.create_folder("A"); b = store.create_folder("B"); c = store.create_folder("C")
    d1 = _doc(store, src, "1.docx", "Một", a)
    d2 = _doc(store, src, "2.docx", "Hai", b)
    store.move_docs([d1, d2], c)
    store.undo_last()
    assert store.get_doc(d1)["folder_id"] == a
    assert store.get_doc(d2)["folder_id"] == b


def test_hoan_tac_sua_hang_loat_gia_tri_cu_khac_nhau(store, src):
    fid = store.create_folder("Hợp đồng")
    d1 = _doc(store, src, "1.docx", "Một", fid)
    d2 = _doc(store, src, "2.docx", "Hai", fid)
    store.update_docs([d1], {"summary": "Trích yếu một", "doc_number": "01/HĐ"})
    store.update_docs([d2], {"summary": "Trích yếu hai", "doc_number": "02/HĐ"})
    name1 = _file(store, d1)["rel_path"]
    store.update_docs([d1, d2], {"summary": "Chung một trích yếu", "issuer": "Sở Tài chính"})
    assert _file(store, d1)["rel_path"] != name1  # tên tệp đổi theo trích yếu
    store.undo_last()
    assert store.get_doc(d1)["summary"] == "Trích yếu một"
    assert store.get_doc(d2)["summary"] == "Trích yếu hai"
    assert store.get_doc(d1)["issuer"] == "" and store.get_doc(d2)["issuer"] == ""
    assert _file(store, d1)["rel_path"] == name1  # tên tệp quay lại như cũ
    assert os.path.isfile(store.abs_path(_file(store, d1)))


def test_hoan_tac_thung_rac(store, src):
    did = _doc(store, src)
    store.trash_docs([did])
    assert store.get_doc(did)["is_deleted"] == 1
    store.undo_last()
    assert store.get_doc(did)["is_deleted"] == 0
    assert os.path.isfile(store.abs_path(_file(store, did)))


def test_hoan_tac_doi_ten_thu_muc(store, src):
    fid = store.create_folder("Hop dong")
    did = _doc(store, src, folder_id=fid)
    store.rename_folder(fid, "Hợp đồng kinh tế")
    assert store.folder(fid)["name"] == "Hợp đồng kinh tế"
    store.undo_last()
    assert store.folder(fid)["name"] == "Hop dong"
    assert os.path.isfile(store.abs_path(_file(store, did)))


def test_hoan_tac_hai_lan_lui_dan(store, src):
    fid = store.create_folder("Lưu trữ")
    did = _doc(store, src)
    store.move_docs([did], fid)
    store.update_docs([did], {"summary": "Trích yếu mới"})
    store.trash_docs([did])
    store.undo_last()  # gỡ khỏi thùng rác
    assert store.get_doc(did)["is_deleted"] == 0
    assert store.get_doc(did)["summary"] == "Trích yếu mới"
    store.undo_last()  # trả trích yếu cũ
    assert store.get_doc(did)["summary"] != "Trích yếu mới"
    assert store.get_doc(did)["folder_id"] == fid
    store.undo_last()  # đưa về Bể chứa
    assert store.get_doc(did)["folder_id"] == store.pool_id
    with pytest.raises(QlvbError):
        store.undo_last()


def test_khong_ghi_khi_khong_doi_gi(store, src):
    fid = store.create_folder("A")
    did = _doc(store, src, folder_id=fid)
    store.update_docs([did], {"summary": store.get_doc(did)["summary"]})
    store.move_docs([did], fid)
    store.rename_folder(fid, "A")
    assert store.undo_info() is None


def test_dinh_tuyen_tu_dong_khong_ghi_hoan_tac(store, src):
    fid = store.create_folder("Quyết định")
    store.add_rule(fid, "NUMBER_CONTAINS", "QĐ")
    make_docx(src / "qd.docx", ["Số: 125/QĐ-CTY", "QUYẾT ĐỊNH", "Về việc điều động"])
    r = store.import_file(str(src / "qd.docx"))
    assert r["routed_to"] == fid
    assert store.undo_info() is None


def test_sua_hong_khong_de_lai_muc_hoan_tac(store, src):
    did = _doc(store, src)
    with pytest.raises(QlvbError):
        store.update_docs([did], {"effective_date": "2026-12-31", "expiry_date": "2026-01-01"})
    assert store.undo_info() is None


def test_hoan_tac_khi_tep_dang_mo_bao_ro_va_thu_lai_duoc(store, src, monkeypatch):
    fid = store.create_folder("B")
    did = _doc(store, src)
    store.move_docs([did], fid)
    real = os.replace
    monkeypatch.setattr(os, "replace",
                        lambda s, d: (_ for _ in ()).throw(PermissionError(32, "in use")))
    with pytest.raises(QlvbError, match="đang mở"):
        store.undo_last()
    # dữ liệu nguyên vẹn, mục hoàn tác còn đó để đóng tệp rồi bấm lại
    assert store.get_doc(did)["folder_id"] == fid
    assert store.undo_info() is not None
    monkeypatch.setattr(os, "replace", real)
    store.undo_last()
    assert store.get_doc(did)["folder_id"] == store.pool_id


def test_xoa_vinh_vien_go_muc_hoan_tac_lien_quan(store, src):
    did = _doc(store, src)
    store.update_docs([did], {"summary": "Sẽ xóa"})
    store.trash_docs([did])
    store.purge_trash(ids=[did])
    assert store.undo_info() is None


def test_ghi_nhat_ky_undo(store, src):
    fid = store.create_folder("B")
    did = _doc(store, src)
    store.move_docs([did], fid)
    store.undo_last()
    rows = store.q("SELECT * FROM audit_logs WHERE action='UNDO'")
    assert len(rows) == 1 and "Chuyển" in rows[0]["detail"]


def test_migration_3_tao_bang_undo_ops(store):
    assert store.q1("SELECT name FROM sqlite_master WHERE type='table' AND name='undo_ops'")
    assert store.q1("SELECT value FROM meta WHERE key='schema_version'")["value"] == str(max(MIGRATIONS))


def test_hoan_tac_doi_chieu_tra_ca_so_tu_cap(store, src):
    """Gộp G với C: đổi Nội bộ sang Đi tự cấp số đi; hoàn tác trả chiều và số về như cũ, không cấp số mới."""
    did = _doc(store, src)
    store.update_docs([did], {"flow": "DEN", "doc_date": "2026-03-01"})
    so_den = store.get_doc(did)["received_no"]
    assert so_den
    store.update_docs([did], {"flow": "DI"})
    assert store.get_doc(did)["sent_no"]
    store.undo_last()
    d = store.get_doc(did)
    assert (d["flow"], d["received_no"], d["sent_no"]) == ("DEN", so_den, "")
    store.undo_last()
    d = store.get_doc(did)
    assert d["flow"] != "DEN" and d["received_no"] == ""
