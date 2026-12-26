"""Nhóm 2 - Sửa thông tin văn bản: gõ ngày đủ kiểu, dán chữ có xuống dòng, ký tự lạ, trích yếu rất dài, sửa hàng loạt."""
import json
import os
import re
import shutil
import subprocess

import pytest

from helpers import make_docx

from .kit import assert_no_500

APP_JS = os.path.join(os.path.dirname(__file__), "..", "..", "src", "qlvb", "web", "app.js")


def js_parse_date(inputs):
    """Chạy đúng hàm parseDate của giao diện bằng Node để kiểm cách hiểu ngày người dùng gõ."""
    node = shutil.which("node")
    if not node:
        pytest.skip("Máy không có Node.js")
    src = open(APP_JS, encoding="utf-8").read()
    fn = re.search(r"function parseDate\(s\) \{.*?\n\}\n", src, re.S).group(0)
    code = fn + f"""
const out = {{}};
for (const s of {json.dumps(inputs, ensure_ascii=False)}) {{
  try {{ out[s] = parseDate(s); }} catch (e) {{ out[s] = "LOI"; }}
}}
console.log(JSON.stringify(out));"""
    r = subprocess.run([node, "-e", code], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


DATE_CASES = {
    "05/03/2026": "2026-03-05", "5/3/2026": "2026-03-05", "05-03-2026": "2026-03-05", "5.3.2026": "2026-03-05",
    "05/03/26": "2026-03-05", "5/3/26": "2026-03-05", " 05/03/2026 ": "2026-03-05", "05 / 03 / 2026": "2026-03-05",
    "2026-03-05": "2026-03-05", "2026-3-5": "2026-03-05", "05032026": "2026-03-05", "29/02/2024": "2024-02-29",
    "31/12/2026": "2026-12-31", "01/01/2000": "2000-01-01", "": "",
    "31/02/2026": "LOI", "29/02/2025": "LOI", "32/01/2026": "LOI", "12/13/2026": "LOI", "00/01/2026": "LOI",
    "hôm nay": "LOI", "5 tháng 3 2026": "LOI", "2026": "LOI", "5/3": "LOI", "05/03/1800": "LOI", "abc/de/fghi": "LOI",
    "05/03/202": "LOI", "5//3/2026": "LOI",
}


@pytest.mark.parametrize("typed", list(DATE_CASES))
def test_go_ngay_tren_giao_dien(typed):
    assert js_parse_date([typed])[typed] == DATE_CASES[typed]


@pytest.fixture
def doc_id(user, src):
    p = src / "qd.docx"
    make_docx(p, ["Số: 125/QĐ-CTY", "QUYẾT ĐỊNH", "Về việc điều động cán bộ"])
    user.import_paths(p)
    return user.docs()["rows"][0]["id"]


@pytest.mark.parametrize("value,ok", [
    ("2026-03-05", True), ("2026-02-31", False), ("2026-13-01", False), ("05/03/2026", False), ("hôm qua", False),
    ("1800-01-01", False), ("2026-3-5", False), ("", True), ("  2026-03-05  ", True),
])
def test_api_kiem_ngay(user, doc_id, value, ok):
    r = user.edit([doc_id], doc_date=value)
    assert_no_500(r)
    assert (r.status_code == 200) == ok, r.text


@pytest.mark.parametrize("field,value", [
    ("summary", "Về việc\nđiều động\r\ncán bộ"),
    ("summary", "x" * 5000),
    ("summary", "Báo cáo ✅🔥 tháng 12"),
    ("summary", 'Tên có ký tự cấm \\ / : * ? " < > |'),
    ("summary", "   "),
    ("summary", "CON"),
    ("summary", "=HYPERLINK(\"http://x\",\"bam\")"),
    ("summary", "<script>alert(1)</script>"),
    ("doc_number", "125/QĐ-CTY"),
    ("doc_number", "125 / QĐ - CTY\n"),
    ("doc_number", "../../../etc"),
    ("doc_number", "Số 01/2026/HĐMB-ABC/XYZ/PL01/BS02/" * 6),
    ("issuer", "Sở Kế hoạch và Đầu tư TP. Hồ Chí Minh"),
    ("signer", "Nguyễn Văn A\t"),
    ("notes", "Dòng 1\nDòng 2\nDòng 3"),
    ("doc_type", "Quyết định"),
])
def test_sua_truong_chu(user, doc_id, field, value):
    """Sửa trường chữ (kể cả dán từ Word/Excel) không làm hỏng tên tệp hay tìm kiếm."""
    fid = user.new_folder("Quyết định").json()["id"]
    user.post("/docs/move", {"ids": [doc_id], "folder_id": fid})  # trong thư mục thì tên tệp đổi theo
    r = user.edit([doc_id], **{field: value})
    assert_no_500(r)
    assert r.status_code == 200
    d = user.doc(doc_id)
    if field != "notes":
        assert "\n" not in (d[field] or "")
    assert user.get(f"/files/{d['current_file_id']}/raw").status_code == 200


def test_trich_yeu_html_khong_chay_script(user, doc_id):
    """Chữ người dùng gõ phải hiện nguyên văn, không thành mã chạy trên giao diện (giao diện dùng esc())."""
    user.edit([doc_id], summary="<img src=x onerror=alert(1)>")
    assert user.doc(doc_id)["summary"] == "<img src=x onerror=alert(1)>"
    js = open(APP_JS, encoding="utf-8").read()
    assert "esc(r.summary)" in js or "esc(d.summary)" in js


@pytest.mark.parametrize("field,value", [("validity", "SAI"), ("flow", "LEN"), ("validity", ""), ("flow", None)])
def test_gia_tri_danh_muc_sai(user, doc_id, field, value):
    r = user.edit([doc_id], **{field: value})
    assert_no_500(r)
    assert r.status_code == 400


def test_sua_truong_khong_cho_phep(user, doc_id):
    """Gửi trường lạ (stt, id) phải bị bỏ qua: STT bất biến."""
    stt = user.doc(doc_id)["stt"]
    user.edit([doc_id], stt="9999-0001", id=5, folder_id=1)
    assert user.doc(doc_id)["stt"] == stt


def test_sua_hang_loat_100_van_ban(user, src):
    for i in range(100):
        (src / f"{i}.txt").write_text(f"van ban so {i}", encoding="utf-8")
    user.import_paths(src)
    ids = [r["id"] for r in user.docs(limit=200)["rows"]]
    assert len(ids) == 100
    r = user.edit(ids, flow="DEN", validity="HET_HIEU_LUC")
    assert r.status_code == 200
    assert user.docs(flow="DEN")["total"] == 100


def test_sua_van_ban_khong_ton_tai(user):
    r = user.edit([987654], summary="x")
    assert_no_500(r)
    assert r.status_code in (400, 404)


def test_sua_danh_sach_rong(user):
    assert_no_500(user.edit([], summary="x"))


def test_het_han_truoc_ngay_hieu_luc(user, doc_id):
    """Gõ nhầm ngày hết hiệu lực trước ngày có hiệu lực: phải báo, không lưu."""
    assert user.edit([doc_id], effective_date="2026-06-01").status_code == 200
    r = user.edit([doc_id], expiry_date="2026-01-01")
    assert r.status_code == 400


def test_trung_so_ky_hieu_canh_bao(user, src):
    """Hai văn bản cùng số ký hiệu (thường do gõ nhầm): vẫn cho lưu, nhưng chi tiết phải cảnh báo."""
    for i in range(2):
        make_docx(src / f"{i}.docx", [f"Nội dung {i}"])
    user.import_paths(src)
    a, b = [r["id"] for r in user.docs()["rows"]]
    user.edit([a], doc_number="12/QĐ-CTY")
    assert user.edit([b], doc_number="12/QĐ-CTY").status_code == 200
    assert user.doc(b).get("same_number"), "Chi tiết văn bản nên cho biết số ký hiệu đã dùng cho văn bản khác"
