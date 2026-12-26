"""Nhóm 3 - Tìm kiếm: người dùng gõ đủ kiểu vào ô tìm (có dấu, không dấu, ký tự đặc biệt, dán cả đoạn văn)."""
import pytest

from helpers import make_docx

from .kit import assert_no_500

DOCS = [
    ("125/QĐ-CTY", "QUYẾT ĐỊNH", "Về việc điều động cán bộ phòng kỹ thuật"),
    ("12/HĐ-2026", "HỢP ĐỒNG", "Hợp đồng gia công khung thép SUS304"),
    ("08/BC-KT", "BÁO CÁO", "Báo cáo nghiệm thu máy CNC 5 trục"),
    ("45/TB-NS", "THÔNG BÁO", "Thông báo nghỉ Tết Dương lịch 2027"),
    ("", "CÔNG VĂN", "Đề nghị đối chiếu công nợ quý IV"),
]


@pytest.fixture
def kho(user, src):
    for i, (num, typ, summ) in enumerate(DOCS):
        lines = ([f"Số: {num}"] if num else []) + [typ, summ]
        make_docx(src / f"{i}.docx", lines)
    user.import_paths(src)
    return user


WEIRD = ['"', '""', '"dieu', "dieu\"", "*", "-", "--", "+", "OR", "AND", "NOT", "NEAR", "(", ")", "()", ":", "^",
         "dieu OR", "OR dieu", "-dieu", "dieu*", "*dieu", "a:b", "col:dieu", "'; DROP TABLE documents; --", "%", "_",
         "\\", "/", "//", "[", "]", "{", "}", "<", ">", "&", "|", "~", "`", "!", "?", "@", "#", "$", "=", ".", ",",
         "🔥", "✅ hợp đồng", "\t", "\n", "   ", "đ", "Đ", "a" * 2000, "hợp đồng " * 200, "\u200b", "\x00",
         "NEAR(dieu dong)", "dieu NEAR dong", "{dieu}", "dieu^2"]


@pytest.mark.parametrize("q", WEIRD, ids=[f"q{i}" for i in range(len(WEIRD))])
def test_go_ky_tu_la_vao_o_tim(kho, q):
    for sort in ("new", "rel"):
        r = kho.get("/docs", params={"q": q, "sort": sort})
        assert_no_500(r)
        assert r.status_code == 200, f"Gõ {q!r} phải ra danh sách (có thể rỗng), không báo lỗi: {r.text[:200]}"


EXPECT = {
    "dieu dong": 1, "điều động": 1, "ĐIỀU ĐỘNG": 1, "Dieu Dong": 1, "dIềU đỘnG": 1,
    "125/QĐ-CTY": 1, "125/qd-cty": 1, "125": 1, "QĐ-CTY": 1,
    "hop dong": 1, "SUS304": 1, "sus304": 1, "cnc": 1, "5 truc": 1, "tet duong lich": 1,
    "doi chieu cong no": 1, "khong co tu nay": 0, '"gia cong khung"': 1, '"khung gia cong"': 0,
    "nghiem thu may": 1, "2027": 1, "12/HĐ-2026": 1,
}


@pytest.mark.parametrize("q", list(EXPECT))
def test_tim_ra_dung(kho, q):
    assert kho.docs(q=q)["total"] == EXPECT[q]


def test_tim_tien_to_khi_dang_go(kho):
    """Đang gõ dở 'nghiem th' cũng nên ra kết quả (tìm theo tiền tố)."""
    assert kho.docs(q="nghiem th")["total"] == 1


def test_tim_trong_thung_rac_khong_lan(kho):
    did = kho.docs(q="dieu dong")["rows"][0]["id"]
    kho.post("/docs/trash", {"ids": [did]})
    assert kho.docs(q="dieu dong")["total"] == 0
    assert kho.docs(q="dieu dong", trash="true")["total"] == 1


def test_tim_sau_khi_sua_trich_yeu(kho):
    did = kho.docs(q="dieu dong")["rows"][0]["id"]
    kho.edit([did], summary="Về việc luân chuyển nhân sự")
    assert kho.docs(q="luan chuyen")["total"] == 1


@pytest.mark.parametrize("params", [
    {"limit": -1}, {"limit": 0}, {"limit": 10**9}, {"offset": -5}, {"offset": 10**9}, {"sort": "abc"},
    {"year": 0}, {"year": 99999}, {"validity": "SAI"}, {"flow": "SAI"}, {"tag": "khong_co"}, {"folder_id": -1},
    {"folder_id": 999999}, {"expiring": -10}, {"expiring": 100000}, {"state": "SAI"},
])
def test_tham_so_loc_la(kho, params):
    r = kho.get("/docs", params=params)
    assert_no_500(r)


def test_highlight_snippet_co_dau(kho):
    r = kho.docs(q="dieu dong")["rows"][0]
    assert "điều" in r["snippet"].lower() and "[[" in r["snippet"]
