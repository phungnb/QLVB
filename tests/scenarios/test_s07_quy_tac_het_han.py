"""Nhóm 7 - Quy tắc tự xếp thư mục, gợi ý thư mục, ngày hết hiệu lực."""
import datetime

import pytest

from helpers import make_docx

from .kit import assert_no_500

TODAY = datetime.date.today()


def d(days):
    return (TODAY + datetime.timedelta(days=days)).isoformat()


@pytest.fixture
def folders(user):
    return {n: user.new_folder(n).json()["id"] for n in ("Hợp đồng", "Quyết định", "Kỹ thuật")}


def nap(user, src, name, lines):
    make_docx(src / name, lines)
    r = user.import_paths(src / name)["result"]
    assert r["ADDED"] == 1
    return user.store.q1("SELECT id, folder_id FROM documents ORDER BY id DESC LIMIT 1")


RULE_CASES = [
    # (kind, pattern, nội dung tệp, có khớp không)
    ("NUMBER_CONTAINS", "HĐ", ["Số: 12/HĐ-CTY", "Hợp đồng"], True),
    ("NUMBER_CONTAINS", "hd", ["Số: 12/HĐ-CTY", "Hợp đồng"], True),
    ("NUMBER_CONTAINS", "HĐ", ["Số: 12/HĐQT-CTY", "Nghị quyết HĐQT"], False),
    ("NUMBER_CONTAINS", "HĐ", ["Không có số", "Hợp đồng"], False),
    ("KEYWORD", "hợp đồng", ["HỢP ĐỒNG KINH TẾ"], True),
    ("KEYWORD", "hop dong", ["HỢP ĐỒNG KINH TẾ"], True),
    ("KEYWORD", "hợp đồng", ["Báo cáo tài chính"], False),
    ("ANY_WORD", "bản vẽ, CNC", ["Báo cáo nghiệm thu máy CNC"], True),
    ("ANY_WORD", "bản vẽ, CNC", ["Bản vẽ khung máy"], True),
    ("ANY_WORD", "hợp đồng, phụ lục", ["Hợp tác đồng hành cùng doanh nghiệp"], False),
    ("ANY_WORD", "hợp đồng, phụ lục", ["Đồng ý hợp tác"], False),
    ("ALL_WORDS", "thép SUS304", ["Mua thép không gỉ SUS304"], True),
    ("ALL_WORDS", "thép SUS304", ["Mua thép tấm"], False),
    ("ALL_WORDS", "báo giá, inox", ["Báo giá vật tư inox 304"], True),
    ("REGEX", r"\d+/HĐ-", ["Số: 5/HĐ-ABC"], True),
    ("REGEX", r"^xyz$", ["abc"], False),
    ("KEYWORD", "  hợp   đồng  ", ["HỢP ĐỒNG"], True),
]


@pytest.mark.parametrize("kind,pattern,lines,hit", RULE_CASES, ids=[f"r{i}" for i in range(len(RULE_CASES))])
def test_quy_tac(user, src, folders, kind, pattern, lines, hit):
    r = user.post("/rules", {"folder_id": folders["Hợp đồng"], "kind": kind, "pattern": pattern})
    assert r.status_code == 200, r.text
    doc = nap(user, src, "x.docx", lines)
    assert (doc["folder_id"] == folders["Hợp đồng"]) == hit


@pytest.mark.parametrize("kind,pattern", [("REGEX", "(["), ("REGEX", "*abc"), ("SAI", "abc"), ("KEYWORD", ""),
                                          ("KEYWORD", "   "), ("ANY_WORD", ",,,")])
def test_quy_tac_sai(user, folders, kind, pattern):
    r = user.post("/rules", {"folder_id": folders["Hợp đồng"], "kind": kind, "pattern": pattern})
    assert_no_500(r)
    assert r.status_code == 400


def test_quy_tac_vao_be_chua(user):
    r = user.post("/rules", {"folder_id": user.state()["pool_id"], "kind": "KEYWORD", "pattern": "x"})
    assert r.status_code == 400


def test_quy_tac_thu_muc_khong_ton_tai(user):
    r = user.post("/rules", {"folder_id": 9999, "kind": "KEYWORD", "pattern": "x"})
    assert_no_500(r)
    assert r.status_code >= 400


def test_quy_tac_trung(user, folders):
    for _ in range(2):
        user.post("/rules", {"folder_id": folders["Hợp đồng"], "kind": "KEYWORD", "pattern": "hợp đồng"})
    assert len(user.state()["rules"]) == 1, "Thêm hai lần cùng quy tắc chỉ nên giữ một"


def test_regex_cham_khong_treo(user, src, folders):
    """Regex kiểu (a+)+$ có thể chạy rất lâu: phần mềm không được treo khi nạp tệp."""
    import time
    user.post("/rules", {"folder_id": folders["Hợp đồng"], "kind": "REGEX", "pattern": r"(a+)+$"})
    t = time.time()
    nap(user, src, "a.docx", ["a" * 40 + "b"])
    assert time.time() - t < 5


def test_xoa_quy_tac_khong_ton_tai(user):
    assert_no_500(user.delete("/rules/9999"))


def test_nho_quy_tac_khi_chuyen(user, src, folders):
    doc = nap(user, src, "a.docx", ["Số: 1/QĐ-CTY", "Quyết định"])
    r = user.post("/docs/move", {"ids": [doc["id"]], "folder_id": folders["Quyết định"],
                                 "save_rule": {"kind": "NUMBER_CONTAINS", "pattern": "QĐ"}})
    assert r.status_code == 200
    doc2 = nap(user, src, "b.docx", ["Số: 2/QĐ-CTY", "Quyết định khác"])
    assert doc2["folder_id"] == folders["Quyết định"]


def test_goi_y_khi_kho_trong(user, src):
    doc = nap(user, src, "a.docx", ["Hợp đồng"])
    assert user.get(f"/docs/{doc['id']}/suggest").json() == []


def test_goi_y_van_ban_khong_ton_tai(user):
    assert_no_500(user.get("/docs/9999/suggest"))


def test_goi_y_tep_khong_co_chu(user, src, folders):
    for i in range(9):
        make_docx(src / f"h{i}.docx", [f"Hợp đồng gia công số {i}"])
    user.import_paths(src, folder_id=folders["Hợp đồng"])
    (src / "scan.jpg").write_bytes(b"\xff\xd8\xff")
    user.import_paths(src / "scan.jpg")
    did = user.store.q1("SELECT id FROM documents ORDER BY id DESC LIMIT 1")["id"]
    r = user.get(f"/docs/{did}/suggest")
    assert_no_500(r)


# ---------------------------------------------------------------- hết hiệu lực
@pytest.fixture
def doc_id(user, src):
    return nap(user, src, "tb.docx", ["Số: 9/TB", "Thông báo tạm thời"])["id"]


@pytest.mark.parametrize("days,expect_validity,expect_expiring", [
    (-1, "HET_HIEU_LUC", 0), (0, "CON_HIEU_LUC", 1), (1, "CON_HIEU_LUC", 1), (30, "CON_HIEU_LUC", 1),
    (31, "CON_HIEU_LUC", 0), (3650, "CON_HIEU_LUC", 0),
])
def test_ngay_het_hieu_luc(user, doc_id, days, expect_validity, expect_expiring):
    assert user.edit([doc_id], expiry_date=d(days)).status_code == 200
    assert user.doc(doc_id)["validity"] == expect_validity
    assert user.docs(expiring=30)["total"] == expect_expiring
    assert user.state()["stats"]["expiring"] == expect_expiring


def test_xoa_ngay_het_han(user, doc_id):
    user.edit([doc_id], expiry_date=d(5))
    user.edit([doc_id], expiry_date="")
    assert user.docs(expiring=30)["total"] == 0


def test_tu_dat_lai_con_hieu_luc_sau_khi_het_han(user, doc_id):
    """Người dùng gia hạn bằng cách sửa ngày hết hạn ra tương lai: văn bản phải trở lại 'Còn hiệu lực'."""
    user.edit([doc_id], expiry_date=d(-3))
    assert user.doc(doc_id)["validity"] == "HET_HIEU_LUC"
    user.edit([doc_id], expiry_date=d(60))
    assert user.doc(doc_id)["validity"] == "CON_HIEU_LUC"


def test_van_ban_bi_thay_the_khong_vao_sap_het_han(user, src, doc_id):
    other = nap(user, src, "moi.docx", ["Số: 10/TB", "Thông báo mới"])["id"]
    user.edit([doc_id], expiry_date=d(10))
    user.post("/relations", {"from_doc": other, "to_doc": doc_id, "kind": "THAY_THE"})
    assert user.docs(expiring=30)["total"] == 0


def test_van_ban_trong_thung_rac_khong_vao_sap_het_han(user, doc_id):
    user.edit([doc_id], expiry_date=d(10))
    user.post("/docs/trash", {"ids": [doc_id]})
    assert user.state()["stats"]["expiring"] == 0
