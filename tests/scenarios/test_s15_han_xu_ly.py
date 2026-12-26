"""Nhóm 15 - Hạn xử lý: nhóm Quá hạn/Hôm nay/7 ngày tới, gợi ý hạn, đánh dấu xong, cú pháp han:."""
import datetime

import pytest

from .kit import assert_no_500

TODAY = datetime.date.today()


def d(days):
    return (TODAY + datetime.timedelta(days=days)).isoformat()


def nap(user, src, name, body=None, due=None, assignee=None, status=None):
    p = src / name
    p.write_text(body or f"Văn bản {name}", encoding="utf-8")
    r = user.import_paths(p)["result"]
    assert r["ADDED"] == 1
    doc_id = user.store.q1("SELECT id FROM documents ORDER BY id DESC LIMIT 1")["id"]
    fields = {}
    if due is not None:
        fields["due_date"] = due
    if assignee:
        fields["assignee"] = assignee
    if status:
        fields["task_status"] = status
    if fields:
        assert user.edit([doc_id], **fields).status_code == 200
    return doc_id


@pytest.fixture
def viec(user, src):
    return {
        "overdue": nap(user, src, "a.txt", due=d(-1)),
        "today": nap(user, src, "b.txt", due=d(0)),
        "week": nap(user, src, "c.txt", due=d(7)),
        "later": nap(user, src, "e.txt", due=d(8)),
        "done": nap(user, src, "f.txt", due=d(-3), status="DA_XONG"),
        "no_due": nap(user, src, "g.txt"),
    }


def test_nhom_viec_dung_ngay_may(user, viec):
    """Nghiệm thu B: văn bản hiện đúng nhóm theo ngày máy."""
    assert [r["id"] for r in user.docs(due="overdue")["rows"]] == [viec["overdue"]]
    assert [r["id"] for r in user.docs(due="today")["rows"]] == [viec["today"]]
    assert [r["id"] for r in user.docs(due="week")["rows"]] == [viec["today"], viec["week"]]
    assert user.state()["stats"]["tasks"] == {"overdue": 1, "today": 1, "week": 2}


def test_danh_dau_xong_bien_khoi_danh_sach_va_co_nhat_ky(user, viec):
    r = user.post("/docs/done", {"ids": [viec["overdue"]]})
    assert r.status_code == 200 and r.json() == {"done": 1, "skipped": 0}
    assert user.docs(due="overdue")["total"] == 0
    assert user.state()["stats"]["tasks"]["overdue"] == 0
    history = user.doc(viec["overdue"])["history"]
    assert any(h["action"] == "TASK_DONE" for h in history)
    assert user.doc(viec["overdue"])["task_status"] == "DA_XONG"


@pytest.mark.parametrize("q,key", [
    ("han:qua-han", "overdue"), ("hạn:quá-hạn", "overdue"), ("han:hom-nay", "today"),
    ("han:7-ngay", "week"), ("han:da-xong", "done"),
])
def test_cu_phap_han(user, viec, q, key):
    ids = [r["id"] for r in user.docs(q=q)["rows"]]
    if key == "week":
        assert ids == [viec["today"], viec["week"]]
    else:
        assert ids == [viec[key]]


def test_han_theo_ngay_cu_the(user, viec):
    ngay = (TODAY + datetime.timedelta(days=8)).strftime("%d/%m/%Y")
    assert [r["id"] for r in user.docs(q=f"han:{ngay}")["rows"]] == [viec["later"]]


@pytest.mark.parametrize("q", ["han:xyz", "han:31/02/2027", "han:"])
def test_han_go_sai_bao_bang_loi(user, q):
    r = user.docs(q=q)
    assert r["query_errors"]


def test_nap_tu_goi_y_han_tu_noi_dung(user, src):
    doc = nap(user, src, "cv.txt", body="CÔNG VĂN đề nghị các đơn vị báo cáo trước ngày 15/01/2027")
    assert user.doc(doc)["due_date"] == "2027-01-15"
    doc2 = nap(user, src, "cv2.txt", body="De nghi thuc hien cham nhat ngay 20/02/2027")
    assert user.doc(doc2)["due_date"] == "2027-02-20"


def test_goi_y_khong_ghi_de_han_da_sua(user, src):
    doc = nap(user, src, "cv.txt", body="Báo cáo trước ngày 15/01/2027", due="2027-03-01")
    assert user.doc(doc)["due_date"] == "2027-03-01"


def test_sua_han_nguoi_xu_ly_trang_thai(user, src):
    doc = nap(user, src, "a.txt")
    r = user.edit([doc], due_date=d(2), assignee="Anh Ba", task_status="CHUA_XU_LY")
    assert r.status_code == 200
    row = user.docs(due="week")["rows"][0]
    assert (row["due_date"], row["assignee"], row["task_status"]) == (d(2), "Anh Ba", "CHUA_XU_LY")
    assert user.state()["enums"]["task_status"] == {"CHUA_XU_LY": "Chưa xử lý", "DA_XONG": "Đã xong"}


@pytest.mark.parametrize("fields", [
    {"task_status": "XONG"}, {"task_status": ""}, {"due_date": "31/12/2027"},
    {"due_date": "2027-02-31"}, {"due_date": "ngày mai"},
])
def test_sua_sai_bi_chan(user, src, fields):
    doc = nap(user, src, "a.txt")
    r = user.edit([doc], **fields)
    assert_no_500(r)
    assert r.status_code == 400


def test_bo_han_va_mo_lai_viec(user, viec):
    user.post("/docs/done", {"ids": [viec["today"]]})
    assert user.docs(due="today")["total"] == 0
    assert user.edit([viec["today"]], task_status="CHUA_XU_LY").status_code == 200
    assert user.docs(due="today")["total"] == 1
    assert user.edit([viec["today"]], due_date="").status_code == 200
    assert user.docs(due="today")["total"] == 0


def test_danh_dau_xong_hang_loat_va_lan_hai(user, viec):
    r = user.post("/docs/done", {"ids": [viec["overdue"], viec["today"], viec["done"]]})
    assert r.json() == {"done": 2, "skipped": 1}
    r2 = user.post("/docs/done", {"ids": [viec["overdue"]]})
    assert r2.json() == {"done": 0, "skipped": 1}


@pytest.mark.parametrize("ids", [[], [9999], ["sai"]])
def test_danh_dau_xong_nhap_sai(user, ids):
    r = user.post("/docs/done", {"ids": ids})
    assert_no_500(r)
    assert r.status_code >= 400


def test_viec_trong_thung_rac_khong_dem(user, viec):
    user.post("/docs/trash", {"ids": [viec["overdue"]]})
    assert user.docs(due="overdue")["total"] == 0
    assert user.state()["stats"]["tasks"]["overdue"] == 0
    r = user.post("/docs/done", {"ids": [viec["overdue"]]})
    assert r.json() == {"done": 0, "skipped": 1}


def test_loc_due_sai_bao_loi(user):
    r = user.docs(due="khong-ro")
    assert r["query_errors"]


def test_tim_theo_nguoi_xu_ly(user, src):
    doc = nap(user, src, "a.txt", due=d(1), assignee="Nguyễn Văn Ba")
    assert [r["id"] for r in user.docs(q="nguyen van ba")["rows"]] == [doc]
