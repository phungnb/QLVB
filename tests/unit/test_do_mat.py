"""Độ mật: cú pháp mat:, kế thừa từ thư mục, lọc, sửa hàng loạt, nhật ký, migration."""
import os

import pytest

from helpers import make_docx
from qlvb.core import db as dbm
from qlvb.errors import QlvbError
from qlvb.services.query import parse_query, secrecy_key


def mk(store, src, name, folder_id=None):
    p = src / name
    make_docx(p, [f"Văn bản {name}", "nội dung kiểm tra độ mật"])
    return store.import_file(str(p), folder_id=folder_id)["document_id"]


@pytest.mark.parametrize("raw,want", [
    ("mat", "MAT"), ("Mật", "MAT"), ("MAT", "MAT"), ("tối mật", "TOI_MAT"), ("toi-mat", "TOI_MAT"),
    ("TOI_MAT", "TOI_MAT"), ("nội bộ", "NOI_BO"), ("noi_bo", "NOI_BO"), ("không mật", "KHONG_MAT"),
    ("khongmat", "KHONG_MAT"), ("  Mật  ", "MAT"),
])
def test_secrecy_key(raw, want):
    assert secrecy_key(raw) == want


@pytest.mark.parametrize("raw", ["", "   ", "rất mật", "bi mat", "123", "mat mat", None])
def test_secrecy_key_sai(raw):
    assert secrecy_key(raw) is None


@pytest.mark.parametrize("q,want", [
    ("mat:mat", "MAT"), ('mat:"tối mật"', "TOI_MAT"), ("mat:noi-bo", "NOI_BO"),
    ("mật:mật", "MAT"), ("domat:khong-mat", "KHONG_MAT"), ('hợp đồng mat:"nội bộ"', "NOI_BO"),
])
def test_parse_query_mat(q, want):
    text, filters, errors = parse_query(q)
    assert filters["secrecy"] == want and not errors
    assert "mat" not in text


def test_parse_query_mat_sai_bao_loi():
    text, filters, errors = parse_query("mat:rat-mat")
    assert errors and "độ mật" in errors[0]
    assert filters["secrecy"] == ""  # đánh dấu lọc rỗng, không hiện tất cả


def test_ke_thua_ba_cap_va_ghi_de(store, src):
    goc = store.create_folder("2026")
    con = store.create_folder("Đảng ủy", goc)
    chau = store.create_folder("Chi bộ", con)
    store.set_folder_secrecy(goc, "NOI_BO")
    store.set_folder_secrecy(con, "MAT")
    d = mk(store, src, "a.docx", chau)
    doc = store.get_doc(d)
    assert doc["secrecy"] == ""
    assert store.effective_secrecy(doc) == "MAT"  # thư mục cha gần nhất có nhãn
    assert store.doc_detail(d)["effective_secrecy"] == "MAT"
    assert store.list_docs()["rows"][0]["effective_secrecy"] == "MAT"
    # gỡ nhãn thư mục con -> theo thư mục gốc
    store.set_folder_secrecy(con, "")
    assert store.effective_secrecy(store.get_doc(d)) == "NOI_BO"
    # gỡ cả gốc -> Không mật
    store.set_folder_secrecy(goc, "")
    assert store.effective_secrecy(store.get_doc(d)) == "KHONG_MAT"
    # nhãn riêng của văn bản ghi đè thư mục
    store.set_folder_secrecy(goc, "TOI_MAT")
    store.update_docs([d], {"secrecy": "KHONG_MAT"})
    assert store.effective_secrecy(store.get_doc(d)) == "KHONG_MAT"
    # bỏ nhãn riêng -> kế thừa lại
    store.update_docs([d], {"secrecy": ""})
    assert store.effective_secrecy(store.get_doc(d)) == "TOI_MAT"


def test_loc_theo_do_mat_ke_thua(store, src):
    mat = store.create_folder("Mật")
    store.set_folder_secrecy(mat, "MAT")
    a = mk(store, src, "a.docx", mat)          # kế thừa Mật
    b = mk(store, src, "b.docx")               # Bể chứa: Không mật
    c = mk(store, src, "c.docx", mat)
    store.update_docs([c], {"secrecy": "TOI_MAT"})  # ghi đè Tối mật
    assert [r["id"] for r in store.list_docs(secrecy="MAT")["rows"]] == [a]
    assert [r["id"] for r in store.list_docs(secrecy="TOI_MAT")["rows"]] == [c]
    assert [r["id"] for r in store.list_docs(secrecy="KHONG_MAT")["rows"]] == [b]
    assert store.list_docs(secrecy="NOI_BO")["total"] == 0
    assert [r["id"] for r in store.list_docs(q="mat:mat")["rows"]] == [a]
    assert [r["id"] for r in store.list_docs(q='mat:"tối mật"')["rows"]] == [c]
    r = store.list_docs(q="mat:sai-be")
    assert r["total"] == 0 and r["query_errors"]
    r = store.list_docs(secrecy="SAI")
    assert r["total"] == 0 and r["query_errors"]
    # nhãn hiện trên chip lọc bằng tiếng Việt
    assert store.list_docs(q="mat:mat")["filters"] == [{"key": "secrecy", "label": "Độ mật", "value": "Mật"}]


def test_sua_hang_loat_va_nhat_ky(store, src):
    a = mk(store, src, "a.docx")
    b = mk(store, src, "b.docx")
    store.update_docs([a, b], {"secrecy": "MAT"})
    assert store.get_doc(a)["secrecy"] == store.get_doc(b)["secrecy"] == "MAT"
    logs = store.q("SELECT document_id, detail FROM audit_logs WHERE action='SECRECY_CHANGE' ORDER BY document_id")
    assert [x["document_id"] for x in logs] == sorted([a, b])
    assert '"new": "MAT"' in logs[0]["detail"]
    # đặt lại cùng giá trị: không thêm nhật ký đổi độ mật
    store.update_docs([a], {"secrecy": "MAT"})
    assert len(store.q("SELECT id FROM audit_logs WHERE action='SECRECY_CHANGE'")) == 2
    # giá trị sai bị chặn, dữ liệu giữ nguyên
    with pytest.raises(QlvbError):
        store.update_docs([a, b], {"secrecy": "RAT_MAT"})
    assert store.get_doc(a)["secrecy"] == "MAT"


def test_dat_do_mat_thu_muc_sai_va_be_chua(store):
    f = store.create_folder("Hồ sơ")
    with pytest.raises(QlvbError):
        store.set_folder_secrecy(f, "BI_MAT")
    with pytest.raises(QlvbError):
        store.set_folder_secrecy(store.pool_id, "MAT")
    with pytest.raises(QlvbError):
        store.set_folder_secrecy(99999, "MAT")
    store.set_folder_secrecy(f, "NOI_BO")
    assert store.folder(f)["secrecy"] == "NOI_BO"
    logs = store.q("SELECT detail FROM audit_logs WHERE action='SECRECY_CHANGE'")
    assert len(logs) == 1 and '"folder_id"' in logs[0]["detail"]


def test_migration_tu_db_cu(tmp_path):
    """DB bản cũ (chưa có cột secrecy, schema_version=2) mở lên được, dữ liệu cũ giữ nguyên."""
    path = str(tmp_path / "vault.db")
    db = dbm.connect(path)
    dbm.init(db)
    db.execute("INSERT INTO folders(id,name,rel_dir) VALUES(1,'Cũ','01_Cu')")
    db.execute("INSERT INTO documents(id,folder_id,stt) VALUES(1,1,'2026-0001')")
    # giả lập DB trước khi có độ mật
    db.execute("ALTER TABLE documents DROP COLUMN secrecy")
    db.execute("ALTER TABLE folders DROP COLUMN secrecy")
    db.execute("UPDATE meta SET value='2' WHERE key='schema_version'")
    db.close()
    db = dbm.connect(path)
    dbm.init(db)
    assert db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] == str(max(dbm.MIGRATIONS))
    assert db.execute("SELECT secrecy, stt FROM documents WHERE id=1").fetchone()[:] == ("", "2026-0001")
    assert db.execute("SELECT secrecy FROM folders WHERE id=1").fetchone()[0] == ""
    dbm.init(db)  # chạy lại không lỗi
    db.close()
    assert os.path.isfile(path)
