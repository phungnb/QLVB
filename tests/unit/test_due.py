"""Unit: hạn xử lý (gợi ý từ nội dung, migration, lọc việc, đánh dấu xong)."""
import datetime
import sqlite3

import pytest

from qlvb.core import db as dbm
from qlvb.errors import QlvbError
from qlvb.services.extract import suggest_due
from qlvb.services.query import parse_query

TODAY = datetime.date.today()


def d(days):
    return (TODAY + datetime.timedelta(days=days)).isoformat()


def txt(src, name, body):
    p = src / name
    p.write_text(body, encoding="utf-8")
    return str(p)


@pytest.mark.parametrize("body,base,want", [
    ("Báo cáo trước ngày 15/01/2027", None, "2027-01-15"),
    ("cham nhat ngay 3/2/2027", None, "2027-02-03"),                 # không dấu
    ("Chậm nhất ngày 03-02-27 phải gửi", None, "2027-02-03"),        # năm 2 chữ số
    ("Hạn cuối ngày 01.12.2026", None, "2026-12-01"),
    ("hạn chót 5/3/2027", None, "2027-03-05"),
    ("Hoàn thành trước ngày 5 tháng 3 năm 2027", None, "2027-03-05"),
    ("trong thời hạn 10 ngày kể từ ngày ký", "2027-01-01", "2027-01-11"),
    ("trong vong 5 ngay", "2027-01-01", "2027-01-06"),
    ("thời hạn 30 ngày", datetime.date(2027, 1, 1), "2027-01-31"),
    ("trước ngày 31/02/2027", None, None),                           # ngày không có thật
    ("trước ngày 15/13/2027", None, None),
    ("trong thời hạn 0 ngày", None, None),
    ("trong thời hạn 99999 ngày", None, None),
    ("Nội dung không nhắc hạn", None, None),
    ("", None, None),
    ("Ngày 15/01/2027 tổ chức họp", None, None),                     # ngày họp không phải hạn
])
def test_suggest_due(body, base, want):
    assert suggest_due(body, base=base) == want


def test_suggest_due_uu_tien_ngay_tuyet_doi():
    assert suggest_due("trong thời hạn 10 ngày, chậm nhất ngày 20/01/2027", base="2027-01-01") == "2027-01-20"


@pytest.mark.parametrize("q,want", [
    ("han:qua-han", "overdue"), ("hạn:hôm-nay", "today"), ("han:7-ngay", "week"),
    ("han:da-xong", "done"), ("han:chua-xu-ly", "open"), ("han:15/01/2027", "2027-01-15"),
])
def test_parse_han(q, want):
    _text, filters, errors = parse_query(q)
    assert filters == {"due": want} and not errors


@pytest.mark.parametrize("q", ["han:xyz", "han:31/02/2027", "han:", "han:2027"])
def test_parse_han_sai(q):
    _text, filters, errors = parse_query(q)
    assert "due" not in filters and errors


def test_migration_han_xu_ly_du_lieu_cu(store, tmp_path):
    assert store.q1("SELECT value FROM meta WHERE key='schema_version'")["value"] == str(max(dbm.MIGRATIONS))
    cols = {r[1] for r in store.db.execute("PRAGMA table_info(documents)")}
    assert {"due_date", "task_status", "assignee"} <= cols
    # DB cũ ở phiên bản 2 mở lên được, văn bản cũ mặc định Chưa xử lý
    path = str(tmp_path / "cu.db")
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
    old.execute("INSERT INTO meta VALUES('schema_version','2')")
    old.execute("""CREATE TABLE documents(
        id INTEGER PRIMARY KEY, folder_id INTEGER, stt TEXT, doc_number TEXT DEFAULT '',
        doc_type TEXT DEFAULT '', flow TEXT DEFAULT 'NOI_BO', doc_date TEXT DEFAULT '',
        summary TEXT DEFAULT '', issuer TEXT DEFAULT '', signer TEXT DEFAULT '',
        received_no TEXT DEFAULT '', received_date TEXT DEFAULT '',
        validity TEXT DEFAULT 'CON_HIEU_LUC', notes TEXT DEFAULT '', current_file_id INTEGER,
        is_deleted INTEGER NOT NULL DEFAULT 0, deleted_at TEXT,
        created_at TEXT, updated_at TEXT,
        effective_date TEXT DEFAULT '', expiry_date TEXT DEFAULT '')""")
    old.execute("INSERT INTO documents(id, stt) VALUES(1, '2026-0001')")
    old.commit(); old.close()
    db = dbm.connect(path)
    dbm.init(db)
    row = db.execute("SELECT due_date, task_status, assignee FROM documents WHERE id=1").fetchone()
    assert tuple(row) == ("", "CHUA_XU_LY", "")
    assert db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()[0] == str(max(dbm.MIGRATIONS))
    db.close()


def test_nap_tu_goi_y_han_va_khong_ghi_de(store, src):
    a = store.import_file(txt(src, "a.txt", "CÔNG VĂN đề nghị báo cáo trước ngày 15/01/2027"))["document_id"]
    assert store.get_doc(a)["due_date"] == "2027-01-15"
    assert store.get_doc(a)["task_status"] == "CHUA_XU_LY"
    b = store.import_file(txt(src, "b.txt", "Báo cáo trước ngày 15/01/2027 khác"),
                          meta={"due_date": "2027-02-01", "assignee": "Anh Ba"})["document_id"]
    assert store.get_doc(b)["due_date"] == "2027-02-01"  # người dùng nhập thắng gợi ý
    assert store.get_doc(b)["assignee"] == "Anh Ba"
    c = store.import_file(txt(src, "c.txt", "Thông báo họp thường kỳ"))["document_id"]
    assert store.get_doc(c)["due_date"] == ""


def test_nap_han_tuong_doi_tu_ngay_van_ban(store, src):
    body = "CÔNG VĂN\nNgày 01 tháng 01 năm 2027\nĐề nghị thực hiện trong thời hạn 10 ngày"
    a = store.import_file(txt(src, "a.txt", body))["document_id"]
    assert store.get_doc(a)["doc_date"] == "2027-01-01"
    assert store.get_doc(a)["due_date"] == "2027-01-11"


def _mk(store, src, name, due=None, status=None, assignee=None):
    i = store.import_file(txt(src, name, f"Văn bản {name}"))["document_id"]
    fields = {}
    if due is not None:
        fields["due_date"] = due
    if status:
        fields["task_status"] = status
    if assignee:
        fields["assignee"] = assignee
    if fields:
        store.update_docs([i], fields)
    return i


def test_loc_viec_va_dem(store, src):
    overdue = _mk(store, src, "a.txt", due=d(-1))
    today = _mk(store, src, "b.txt", due=d(0))
    week = _mk(store, src, "c.txt", due=d(7))
    later = _mk(store, src, "e.txt", due=d(8))
    done = _mk(store, src, "f.txt", due=d(-3), status="DA_XONG")
    _mk(store, src, "g.txt")  # không hạn
    assert [r["id"] for r in store.list_docs(due="overdue")["rows"]] == [overdue]
    assert [r["id"] for r in store.list_docs(due="today")["rows"]] == [today]
    assert [r["id"] for r in store.list_docs(due="week")["rows"]] == [today, week]  # gồm hôm nay, xếp theo hạn
    assert [r["id"] for r in store.list_docs(due="done")["rows"]] == [done]
    assert store.list_docs(due=d(8))["rows"][0]["id"] == later
    assert store.stats()["tasks"] == {"overdue": 1, "today": 1, "week": 2}
    row = store.list_docs(due="overdue")["rows"][0]
    assert row["due_date"] == d(-1) and row["task_status"] == "CHUA_XU_LY" and "assignee" in row


def test_han_qua_cum_tim_kiem(store, src):
    a = _mk(store, src, "a.txt", due=d(-2))
    _mk(store, src, "b.txt", due=d(3))
    r = store.list_docs(q="han:qua-han")
    assert [x["id"] for x in r["rows"]] == [a]
    assert r["filters"] == [{"key": "due", "label": "Hạn xử lý", "value": "Quá hạn"}]
    assert store.list_docs(q="han:sai")["query_errors"]


def test_danh_dau_xong_va_nhat_ky(store, src):
    a = _mk(store, src, "a.txt", due=d(-1))
    assert store.mark_done([a]) == {"done": 1, "skipped": 0}
    assert store.get_doc(a)["task_status"] == "DA_XONG"
    assert store.list_docs(due="overdue")["total"] == 0
    assert store.stats()["tasks"]["overdue"] == 0
    assert store.mark_done([a]) == {"done": 0, "skipped": 1}  # bấm lại không lỗi
    actions = [x["action"] for x in store.q("SELECT action FROM audit_logs WHERE document_id=?", (a,))]
    assert "TASK_DONE" in actions
    with pytest.raises(QlvbError):
        store.mark_done([])
    with pytest.raises(QlvbError):
        store.mark_done([9999])


def test_sua_han_trang_thai_nguoi_xu_ly(store, src):
    a = _mk(store, src, "a.txt")
    store.update_docs([a], {"due_date": d(2), "assignee": "  Chị   Lan ", "task_status": "DA_XONG"})
    doc = store.get_doc(a)
    assert (doc["due_date"], doc["assignee"], doc["task_status"]) == (d(2), "Chị Lan", "DA_XONG")
    store.update_docs([a], {"due_date": "", "task_status": "CHUA_XU_LY"})  # mở lại, bỏ hạn
    assert store.get_doc(a)["due_date"] == ""
    for bad in ({"task_status": "XONG"}, {"task_status": ""}, {"due_date": "31/12/2027"},
                {"due_date": "2027-02-31"}):
        with pytest.raises(QlvbError):
            store.update_docs([a], bad)
