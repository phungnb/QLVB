"""Nhóm 12 - Tìm kiếm nâng cao và truy xuất: người dùng lọc theo ngày, loại, nơi gửi, người ký, dạng tệp;
gõ cú pháp loai:/tu:/den: vào ô tìm; xem từ khóa nằm ở trang nào; xuất danh sách kết quả ra Excel."""
import pytest
from openpyxl import load_workbook

from helpers import make_docx, make_pdf

from .kit import assert_no_500

META = [
    # tệp, số, loại, ngày, nơi gửi, người ký, nội dung tệp
    ("qd1.docx", "125/QĐ-CTY", "Quyết định", "2024-03-15", "Ban Giám đốc", "Nguyễn Văn An", ["Điều động cán bộ kỹ thuật"]),
    ("qd2.docx", "07/QĐ-UBND", "Quyết định", "2023-11-02", "UBND Quận 7", "Trần Thị Bình", ["Phê duyệt dự án nhà xưởng"]),
    ("hd1.docx", "12/HĐ-2024", "Hợp đồng", "2024-06-30", "Công ty Thép Việt", "Nguyễn Văn An", ["Hợp đồng gia công thép"]),
    ("cv1.docx", "88/CV-STC", "Công văn", "2024-01-10", "Sở Tài chính", "Lê Văn Cường", ["Đối chiếu công nợ quý IV"]),
    ("bc1.pdf", "08/BC-KT", "Báo cáo", "2022-12-31", "Phòng Kỹ thuật", "Phạm Dũng", None),
    ("tb1.docx", "", "Thông báo", "", "Phòng Nhân sự", "", ["Nghỉ Tết Dương lịch"]),
]

PDF_PAGES = ["Bao cao nghiem thu may CNC\nphan mo dau", "Ket qua do kiem\nsai so 0.02 mm", "Kien nghi bao tri may CNC dinh ky"]


@pytest.fixture
def kho(user, src):
    for name, *_, body in META:
        if name.endswith(".pdf"):
            make_pdf(src / name, PDF_PAGES)
        else:
            make_docx(src / name, body)
    user.import_paths(src)
    rows = user.docs(limit=100)["rows"]
    by_name = {}
    for r in rows:
        d = user.doc(r["id"])
        by_name[d["files"][0]["orig_name"]] = r["id"]
    for name, num, typ, date, issuer, signer, _ in META:
        r = user.edit([by_name[name]], doc_number=num, doc_type=typ, doc_date=date, issuer=issuer, signer=signer)
        assert r.status_code == 200, r.text
    user.ids = by_name
    return user


def found(user, **params):
    r = user.get("/docs", params=params)
    assert_no_500(r)
    assert r.status_code == 200, r.text
    j = r.json()
    inv = {v: k for k, v in user.ids.items()}
    return sorted(inv[x["id"]] for x in j["rows"]), j


# ---------------------------------------------------------------- lọc trên giao diện
@pytest.mark.parametrize("params,expect", [
    ({"date_from": "2024-01-01"}, ["cv1.docx", "hd1.docx", "qd1.docx"]),
    ({"date_from": "01/01/2024"}, ["cv1.docx", "hd1.docx", "qd1.docx"]),
    ({"date_to": "31/12/2023"}, ["bc1.pdf", "qd2.docx"]),
    ({"date_from": "01/03/2024", "date_to": "30/06/2024"}, ["hd1.docx", "qd1.docx"]),
    ({"date_from": "03/2024", "date_to": "03/2024"}, ["qd1.docx"]),
    ({"date_from": "2023", "date_to": "2023"}, ["qd2.docx"]),
    ({"date_from": "15/3/24", "date_to": "15.03.2024"}, ["qd1.docx"]),
    ({"doc_type": "quyet dinh"}, ["qd1.docx", "qd2.docx"]),
    ({"doc_type": "QUYẾT ĐỊNH"}, ["qd1.docx", "qd2.docx"]),
    ({"doc_type": "quyết"}, ["qd1.docx", "qd2.docx"]),
    ({"issuer": "tai chinh"}, ["cv1.docx"]),
    ({"issuer": "phòng"}, ["bc1.pdf", "tb1.docx"]),
    ({"signer": "nguyen van an"}, ["hd1.docx", "qd1.docx"]),
    ({"signer": "An"}, ["hd1.docx", "qd1.docx"]),
    ({"ext": "pdf"}, ["bc1.pdf"]),
    ({"ext": "word"}, ["cv1.docx", "hd1.docx", "qd1.docx", "qd2.docx", "tb1.docx"]),
    ({"ext": ".docx"}, ["cv1.docx", "hd1.docx", "qd1.docx", "qd2.docx", "tb1.docx"]),
    ({"ext": "excel"}, []),
    ({"doc_type": "quyết định", "signer": "an"}, ["qd1.docx"]),
    ({"doc_type": "quyết định", "date_from": "2024"}, ["qd1.docx"]),
    ({"issuer": "%"}, []),
    ({"issuer": "_"}, []),
    ({"signer": "\\"}, []),
], ids=lambda x: str(x) if isinstance(x, dict) else "")
def test_loc_tren_giao_dien(kho, params, expect):
    names, _ = found(kho, **params)
    assert names == expect


def test_van_ban_chua_co_ngay_khong_lot_vao_loc_ngay(kho):
    names, _ = found(kho, date_to="2100-01-01")
    assert "tb1.docx" not in names


def test_loc_ket_hop_tu_khoa(kho):
    names, j = found(kho, q="thep", signer="an")
    assert names == ["hd1.docx"] and j["text"] == "thep"


# ---------------------------------------------------------------- cú pháp gõ trong ô tìm
@pytest.mark.parametrize("q,expect", [
    ('loai:"quyết định"', ["qd1.docx", "qd2.docx"]),
    ('loại:"quyết định"', ["qd1.docx", "qd2.docx"]),
    ("LOAI:quyet", ["qd1.docx", "qd2.docx"]),
    ("loai: quyet", ["qd1.docx", "qd2.docx"]),
    ("so:125", ["qd1.docx"]),
    ("số:qđ-ubnd", ["qd2.docx"]),
    ('noigui:"sở tài chính"', ["cv1.docx"]),
    ('ky:"trần thị"', ["qd2.docx"]),
    ("tu:2024", ["cv1.docx", "hd1.docx", "qd1.docx"]),
    ("den:2023", ["bc1.pdf", "qd2.docx"]),
    ("tu:01/2024 den:03/2024", ["cv1.docx", "qd1.docx"]),
    ("nam:2024", ["cv1.docx", "hd1.docx", "qd1.docx"]),
    ("duoi:pdf", ["bc1.pdf"]),
    ("dạng:word tu:2024", ["cv1.docx", "hd1.docx", "qd1.docx"]),
    ("thép loai:hợp", ["hd1.docx"]),
    ("loai:hợp thép", ["hd1.docx"]),
    ("cnc duoi:pdf", ["bc1.pdf"]),
    ('"gia công" ky:an', ["hd1.docx"]),
    ('loai:"quyết định" ky:an tu:2024 duoi:word', ["qd1.docx"]),
])
def test_cu_phap_o_tim(kho, q, expect):
    names, j = found(kho, q=q)
    assert names == expect, j.get("query_errors")
    assert not j["query_errors"]


@pytest.mark.parametrize("q,msg", [
    ("tu:32/13/2024", "Không hiểu ngày"),
    ("den:hôm qua", "Không hiểu ngày"),
    ("tu:29/02/2023", "Không hiểu ngày"),
    ("nam:24", "4 chữ số"),
    ("loai:", "Thiếu giá trị"),
    ('loai:""', "Thiếu giá trị"),
    ("duoi:...", "Không hiểu dạng tệp"),
    ("tu:2025 den:2024", "sau “Đến ngày”"),
])
def test_cu_phap_sai_bao_bang_loi(kho, q, msg):
    _, j = found(kho, q=q)
    assert any(msg in e for e in j["query_errors"]), j["query_errors"]


@pytest.mark.parametrize("q", ["dieu: 5", "http://abc.vn", "10:30", "Điều 5: thép", "a:b", "x:", ":", "::", "loai:loai:qd",
                               'loai:"chưa đóng', "so:%", "ky:'; DROP TABLE documents; --", "tu:" + "1" * 500,
                               "nhan:", "nhan:#gấp", "duoi:pdf,docx", "loai:" + "a" * 3000, "noigui:\x00"])
def test_cu_phap_la_khong_loi_may_chu(kho, q):
    for sort in ("new", "rel"):
        r = kho.get("/docs", params={"q": q, "sort": sort})
        assert_no_500(r)
        assert r.status_code == 200


def test_khoa_la_giu_lai_lam_tu_khoa(kho):
    _, j = found(kho, q="dieu:dong")
    assert j["text"] == "dieu:dong" and not j["filters"]


def test_bo_loc_hien_lai_de_nguoi_dung_thay(kho):
    _, j = found(kho, q='thép loai:"hợp đồng" tu:01/2024', signer="an")
    keys = {f["key"]: f["value"] for f in j["filters"]}
    assert keys == {"doc_type": "hợp đồng", "date_from": "2024-01-01", "signer": "an"}
    assert all(f["label"] for f in j["filters"])


def test_nhan_trong_o_tim(kho):
    kho.post("/docs/tags", {"ids": [kho.ids["cv1.docx"]], "add": ["Gấp"]})
    names, _ = found(kho, q="nhan:gap")
    assert names == ["cv1.docx"]
    names, _ = found(kho, q="nhan:#Gấp")
    assert names == ["cv1.docx"]


def test_loc_trong_thung_rac(kho):
    kho.post("/docs/trash", {"ids": [kho.ids["qd2.docx"]]})
    names, _ = found(kho, q="loai:quyet")
    assert names == ["qd1.docx"]
    names, _ = found(kho, q="loai:quyet", trash=True)
    assert names == ["qd2.docx"]


def test_loc_trong_thu_muc(kho):
    f = kho.new_folder("Hợp đồng").json()
    kho.post("/docs/move", {"ids": [kho.ids["hd1.docx"], kho.ids["qd1.docx"]], "folder_id": f["id"]})
    names, _ = found(kho, folder_id=f["id"], q="ky:an loai:hop")
    assert names == ["hd1.docx"]


# ---------------------------------------------------------------- vị trí từ khóa, số trang
def test_doan_trich_pdf_co_so_trang(kho):
    _, j = found(kho, q="bao tri")
    (row,) = j["rows"]
    assert row["snippet_page"] == 3 and "[[bao tri]]" in row["snippet"].lower()


def test_doan_trich_word_khong_co_so_trang(kho):
    _, j = found(kho, q="gia công")
    assert j["rows"][0]["snippet_page"] is None and "[[gia công]]" in j["rows"][0]["snippet"]


def test_moi_vi_tri_trong_pdf(kho):
    h = kho.get(f"/docs/{kho.ids['bc1.pdf']}/hits", params={"q": "may cnc"}).json()
    assert h["paged"] and h["total"] == 2
    assert [x["page"] for x in h["hits"]] == [1, 3]


@pytest.mark.parametrize("q,pages", [("cnc", [1, 3]), ("CNC", [1, 3]), ("sai so", [2]), ("0.02", [2]), ('"ket qua do"', [2]),
                                     ("kiem", [2]), ("nghiem thu", [1]), ("mo dau", [1]), ("khong co", []),
                                     ("loai:bao cnc", [1, 3]), ("bao", [1, 3])])
def test_vi_tri_tung_tu_khoa(kho, q, pages):
    h = kho.get(f"/docs/{kho.ids['bc1.pdf']}/hits", params={"q": q}).json()
    assert [x["page"] for x in h["hits"]] == pages


def test_cum_tu_vat_qua_dong_van_tim_ra_vi_tri(kho):
    # "do kiem" (dòng 1 trang 2) + "sai so" (dòng 2): cụm "kiem sai" nằm vắt qua xuống dòng
    h = kho.get(f"/docs/{kho.ids['bc1.pdf']}/hits", params={"q": '"kiem sai"'}).json()
    assert [x["page"] for x in h["hits"]] == [2]


def test_tu_khoa_chi_o_thong_tin_van_ban(kho):
    h = kho.get(f"/docs/{kho.ids['cv1.docx']}/hits", params={"q": "stc"}).json()
    assert h["total"] == 0 and h["terms"] == ["stc"]


def test_vi_tri_khong_co_tu_khoa(kho):
    h = kho.get(f"/docs/{kho.ids['cv1.docx']}/hits", params={"q": ""}).json()
    assert h["total"] == 0


@pytest.mark.parametrize("q", ['"', "*", "OR", "(", "\x00", "a" * 5000, "loai:", "🔥", "[[", "]]", "\\"])
def test_vi_tri_go_ky_tu_la(kho, q):
    r = kho.get(f"/docs/{kho.ids['bc1.pdf']}/hits", params={"q": q})
    assert_no_500(r)
    assert r.status_code == 200


def test_vi_tri_van_ban_khong_ton_tai(kho):
    r = kho.get("/docs/999999/hits", params={"q": "cnc"})
    assert_no_500(r)
    assert r.status_code in (400, 404)


def test_vi_tri_gioi_han_100_nhung_dem_du(user, src):
    make_docx(src / "dai.docx", ["thép"] * 350)
    user.import_paths(src)
    did = user.docs()["rows"][0]["id"]
    h = user.get(f"/docs/{did}/hits", params={"q": "thep"}).json()
    assert h["total"] == 350 and len(h["hits"]) == 100


def test_pdf_nap_tu_ban_cu_van_co_so_trang(kho):
    """Bản trước lưu chữ PDF nối bằng xuống dòng (không có dấu ngắt trang): vẫn tính được trang từ tệp."""
    s = kho.store
    did = kho.ids["bc1.pdf"]
    with s.lock, s.tx():
        fid = s.get_doc(did)["current_file_id"]
        s._store_text(fid, "\n".join(PDF_PAGES))
    h = kho.get(f"/docs/{did}/hits", params={"q": "bao tri"}).json()
    assert [x["page"] for x in h["hits"]] == [3]


def test_tep_bi_xoa_khoi_dia_van_tra_vi_tri_tu_chu_da_luu(kho):
    import os
    s = kho.store
    did = kho.ids["bc1.pdf"]
    with s.lock:
        f = s.q1("SELECT * FROM files WHERE id=?", (s.get_doc(did)["current_file_id"],))
    p = s.abs_path(f)
    os.replace(p, p + ".bak")
    try:
        h = kho.get(f"/docs/{did}/hits", params={"q": "bao tri"}).json()
        assert h["total"] == 1
    finally:
        os.replace(p + ".bak", p)


def test_van_ban_unicode_to_hop_van_dung_vi_tri(user, src):
    import unicodedata
    make_docx(src / "nfd.docx", [unicodedata.normalize("NFD", "Biên bản nghiệm thu công trình")])
    user.import_paths(src)
    did = user.docs()["rows"][0]["id"]
    h = user.get(f"/docs/{did}/hits", params={"q": "nghiệm thu"}).json()
    assert h["total"] == 1 and "[[nghiệm thu]]" in h["hits"][0]["text"]
    _, = user.docs(q="nghiem thu")["rows"]


# ---------------------------------------------------------------- xuất kết quả ra Excel
def _xlsx(path):
    ws = load_workbook(path).active
    return [[c.value for c in r] for r in ws.iter_rows()]


def test_xuat_ket_qua_tim(kho):
    r = kho.post("/export/search", {"q": 'loai:"quyết định"'})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["rows"] == 2 and j["total"] == 2
    rows = _xlsx(j["path"])
    assert rows[0][0] == "KẾT QUẢ TÌM VĂN BẢN"
    assert "Loại: quyết định" in rows[1][0]
    assert sorted(x[1] for x in rows[3:]) == ["07/QĐ-UBND", "125/QĐ-CTY"]


def test_xuat_ket_qua_co_trang_va_doan_trich(kho):
    j = kho.post("/export/search", {"q": "bao tri"}).json()
    rows = _xlsx(j["path"])
    head = rows[2]
    assert head[-2:] == ["Trang", "Đoạn có từ khóa"]
    assert rows[3][-2] == 3 and "bao tri" in rows[3][-1].lower() and "[[" not in rows[3][-1]


def test_xuat_ket_qua_chi_loc_khong_co_cot_trich_doan(kho):
    j = kho.post("/export/search", {"q": "", "doc_type": "quyết"}).json()
    assert _xlsx(j["path"])[2][-1] == "Ghi chú"


def test_xuat_giu_thu_tu_dang_xem(kho):
    j = kho.post("/export/search", {"q": "", "ext": "word"}).json()
    rows = _xlsx(j["path"])[3:]
    dates = [x[2] or "" for x in rows]
    seen = [x["doc_number"] for x in kho.docs(ext="word")["rows"]]
    assert [x[1] or "" for x in rows] == [s or "" for s in seen]
    assert len(dates) == 5


def test_xuat_ngay_dinh_dang_viet_nam(kho):
    j = kho.post("/export/search", {"q": "", "date_from": "15/03/2024", "date_to": "15/03/2024"}).json()
    rows = _xlsx(j["path"])
    assert "Từ ngày: 15/03/2024" in rows[1][0] and rows[3][2] == "15/03/2024"


def test_xuat_khong_co_ket_qua_bao_loi_de_hieu(kho):
    r = kho.post("/export/search", {"q": "khongtontaiaaaa"})
    assert r.status_code == 400 and "Không có văn bản" in r.json()["error"]


def test_xuat_cu_phap_sai_bao_loi(kho):
    r = kho.post("/export/search", {"q": "tu:99/99/2024"})
    assert r.status_code == 400 and "Không hiểu ngày" in r.json()["error"]


def test_xuat_chong_cong_thuc_excel_trong_doan_trich(user, src):
    make_docx(src / "x.docx", ["=HYPERLINK(\"http://x\") congthuc"])
    user.import_paths(src)
    j = user.post("/export/search", {"q": "congthuc"}).json()
    snip = _xlsx(j["path"])[3][-1]
    assert not str(snip).startswith("=")


def test_xuat_trong_thung_rac(kho):
    kho.post("/docs/trash", {"ids": [kho.ids["tb1.docx"]]})
    j = kho.post("/export/search", {"q": "", "trash": True}).json()
    assert j["rows"] == 1


@pytest.mark.parametrize("body", [{}, {"q": None}, {"q": 5}, {"year": "abc"}, {"folder_id": "x"}, {"trash": "maybe"},
                                  {"q": "\x00"}, {"ext": "exe"}, {"expiring": -5}, {"q": "a" * 10000}])
def test_xuat_tham_so_la(kho, body):
    r = kho.post("/export/search", body)
    assert_no_500(r)


# ---------------------------------------------------------------- gợi ý cho ô lọc
def test_goi_y_gia_tri_cho_o_loc(kho):
    from qlvb.api.routes import state as st
    st._COMMON.clear()
    c = kho.state()["common"]
    assert c["doc_type"][0] == "Quyết định"
    assert "Nguyễn Văn An" == c["signer"][0]
    assert "Sở Tài chính" in c["issuer"]


@pytest.mark.parametrize("params", [{"date_from": "x"}, {"date_to": "31/02/2024"}, {"ext": "..."}, {"doc_type": "\x00"},
                                    {"issuer": "a" * 5000}, {"signer": "🔥"}, {"date_from": "", "date_to": ""}])
def test_tham_so_loc_la_khong_loi_may_chu(kho, params):
    r = kho.get("/docs", params=params)
    assert_no_500(r)
    assert r.status_code == 200


def test_doan_trich_khong_lan_sang_trang_khac(kho):
    h = kho.get(f"/docs/{kho.ids['bc1.pdf']}/hits", params={"q": "may cnc"}).json()
    p1, p3 = h["hits"]
    assert "Kien nghi" not in p1["text"] and "phan mo dau" in p1["text"]
    assert "do kiem" not in p3["text"] and p3["text"].startswith("Kien nghi")
