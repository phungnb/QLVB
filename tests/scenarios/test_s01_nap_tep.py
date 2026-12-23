"""Nhóm 1 - Nạp tệp. Người dùng kéo vào đủ loại tệp lấy từ máy, USB, Zalo, email: tên lạ, nội dung hỏng, trùng lặp."""
import os
import unicodedata

import pytest

from helpers import make_docx

from .kit import assert_no_500

# Tên tệp người dùng thật hay có (tải từ Zalo/email, đặt tên tùy tiện, máy Mac gửi sang ...)
NAMES = {
    "co_dau": "Quyết định điều động.docx",
    "khong_dau": "quyet dinh dieu dong.docx",
    "chu_hoa_duoi": "BAO CAO.DOCX",
    "nfd_tu_mac": unicodedata.normalize("NFD", "Hợp đồng thuê xưởng.docx"),
    "nhieu_dau_cach": "  Công   văn    số 12  .docx",
    "emoji": "Báo cáo tháng 12 ✅🔥.docx",
    "dau_ngoac": "Tờ trình (bản sửa) [lần 2] {final}.docx",
    "ky_tu_dac_biet": "HĐ #12 & phụ lục 100% @Cty $.docx",
    "dau_nhay": "Biên bản 'họp' giao ban.docx",
    "hai_duoi": "scan.pdf.docx",
    "nhieu_dau_cham": "QĐ.số.125.năm.2026.docx",
    "ten_rat_dai": ("Quyết định về việc phê duyệt kế hoạch lựa chọn nhà thầu gói thầu cung cấp lắp đặt thiết bị "
                    "dây chuyền sản xuất khung thép tiền chế cho nhà máy số 2 giai đoạn 2026-2030 bản cuối.docx"),
    "ten_dai_khong_cach": "a" * 200 + ".docx",
    "chu_trung_quoc": "合同 2026.docx",
    "chu_nhat": "見積書.docx",
    "chu_a_rap": "عقد.docx",
    "ten_he_thong_con": "CON.docx",
    "ten_he_thong_nul": "nul.docx",
    "ten_he_thong_com1": "COM1.docx",
    "chi_co_duoi": ".docx",
    "so_thuan": "125.docx",
    "so_ky_hieu_co_gach": "125-QĐ-CTY.docx",
    "dau_gach_duoi": "___bao___cao___.docx",
    "ky_tu_tab": "bao\tcao.docx",
    "dau_cham_cuoi": "bao cao..docx",
    "phan_tram_url": "Bao%20cao%20thang.docx",
    "ten_viet_tat": "V.v xin nghỉ phép.docx",
    "dau_cong_bang": "=SUM(A1) bao cao.docx",
    "duong_dan_nguoc": "..%2F..%2Fetc.docx",
    "chu_d_gach": "Đề nghị đầu tư đường điện.docx",
}


@pytest.mark.parametrize("key", list(NAMES))
def test_nap_ten_tep_la(user, src, key):
    """Nạp tệp tên lạ: phải vào kho, tìm được theo nội dung, tên trên đĩa hợp lệ với Windows."""
    name = NAMES[key]
    p = src / name
    try:
        make_docx(p, ["CÔNG TY ABC", f"Nội dung kiểm thử {key}", "chuoikiemtra" + key.replace("_", "")])
    except OSError:
        pytest.skip("Hệ điều hành không cho tạo tên tệp này (Windows): người dùng cũng không có tệp như vậy")
    j = user.import_paths(p)
    assert j["status"] == "DONE"
    r = j["result"]
    assert r["ADDED"] == 1, r
    found = user.docs(q="chuoikiemtra" + key.replace("_", ""))
    assert found["total"] == 1


CONTENTS = {
    "tep_rong_0_byte": (".docx", b""),
    "docx_hong": (".docx", b"PK\x03\x04 day khong phai docx"),
    "pdf_hong": (".pdf", b"%PDF-1.4\n rac rac rac"),
    "pdf_rong": (".pdf", b""),
    "xlsx_hong": (".xlsx", b"not a zip"),
    "anh_hong": (".jpg", b"\xff\xd8\xff rac"),
    "txt_utf8": (".txt", "Thông báo nghỉ Tết dương lịch".encode("utf-8")),
    "txt_utf16": (".txt", "Thông báo nghỉ Tết dương lịch".encode("utf-16")),
    "txt_cp1258": (".txt", "Thong bao nghi Tet".encode("cp1258")),
    "txt_nhi_phan": (".txt", bytes(range(256)) * 10),
    "doc_cu_word97": (".doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600),
    "exe": (".exe", b"MZ\x90\x00"),
    "zip": (".zip", b"PK\x05\x06" + b"\x00" * 18),
    "khong_duoi": ("", b"noi dung khong co duoi"),
    "dwg_ban_ve": (".dwg", b"AC1032" + b"\x00" * 100),
    "mp4": (".mp4", b"\x00\x00\x00\x18ftypmp42"),
    "docx_thieu_document_xml": (".docx", None),
}


@pytest.mark.parametrize("key", list(CONTENTS))
def test_nap_noi_dung_la_hoac_hong(user, src, key):
    """Tệp hỏng/lạ không được làm treo hay sập phần mềm; vẫn lưu được để không mất giấy tờ."""
    ext, data = CONTENTS[key]
    p = src / f"tep_{key}{ext}"
    if data is None:
        import zipfile
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("rac.txt", "x")
    else:
        p.write_bytes(data)
    j = user.import_paths(p)
    assert j["status"] == "DONE"
    assert j["result"]["ADDED"] + j["result"]["ERROR"] == 1
    if j["result"]["ADDED"]:
        d = user.docs()["rows"][0]
        assert_no_500(user.get(f"/docs/{d['id']}"))
        assert_no_500(user.get(f"/files/{user.doc(d['id'])['current_file_id']}/text"))


def test_txt_utf16_tim_duoc(user, src):
    p = src / "u16.txt"
    p.write_bytes("Thông báo nghỉ Tết dương lịch".encode("utf-16"))
    user.import_paths(p)
    assert user.docs(q="nghi tet")["total"] == 1


def test_txt_lon_20mb(user, src):
    """Tệp nhật ký máy CNC 20 MB: nạp được, không treo, chỉ mục phần đầu."""
    p = src / "log_may.txt"
    p.write_bytes(("dong log may cnc tram so 7 " * 40 + "\n").encode() * 20000)
    j = user.import_paths(p)
    assert j["result"]["ADDED"] == 1
    assert user.docs(q="tram so 7")["total"] == 1


# ---------------------------------------------------------------- trùng lặp
def test_nap_lai_cung_tep(user, src):
    p = src / "a.docx"; make_docx(p, ["Quyết định 1"])
    assert user.import_paths(p)["result"]["ADDED"] == 1
    assert user.import_paths(p)["result"]["DUPLICATE"] == 1
    assert user.docs()["total"] == 1


def test_cung_noi_dung_khac_ten(user, src):
    make_docx(src / "a.docx", ["Quyết định 1"])
    (src / "ban sao cua a.docx").write_bytes((src / "a.docx").read_bytes())
    r = user.import_paths(src / "a.docx", src / "ban sao cua a.docx")["result"]
    assert (r["ADDED"], r["DUPLICATE"]) == (1, 1)


def test_cung_ten_khac_noi_dung(user, src):
    (src / "x").mkdir(); (src / "y").mkdir()
    make_docx(src / "x" / "baocao.docx", ["Báo cáo tháng 1"])
    make_docx(src / "y" / "baocao.docx", ["Báo cáo tháng 2"])
    r = user.import_paths(src / "x" / "baocao.docx", src / "y" / "baocao.docx")["result"]
    assert r["ADDED"] == 2


def test_nap_lai_tep_dang_trong_thung_rac(user, src):
    """Người dùng xóa nhầm rồi kéo lại tệp gốc: phải báo đã có (trong thùng rác) thay vì im lặng."""
    p = src / "a.docx"; make_docx(p, ["Quyết định 1"])
    user.import_paths(p)
    did = user.docs()["rows"][0]["id"]
    user.post("/docs/trash", {"ids": [did]})
    r = user.import_paths(p)["result"]
    assert r["DUPLICATE"] == 1


def test_nap_ca_thu_muc_long_nhau(user, src):
    for i, sub in enumerate(["2024", "2024/Q1", "2025/Hợp đồng/NCC A"]):
        d = src / sub; d.mkdir(parents=True, exist_ok=True)
        make_docx(d / f"vb{i}.docx", [f"Văn bản {sub}"])
    (src / "2024" / "Thumbs.db").write_bytes(b"x")
    (src / "2024" / "~$vb0.docx").write_bytes(b"x")
    r = user.import_paths(src)["result"]
    assert r["ADDED"] == 3 and r["JUNK"] == 2


def test_nap_tep_khong_ton_tai(user, src):
    r = user.import_paths(src / "khong_co.docx")["result"]
    assert r["ERROR"] == 1 and r["errors"][0]["message"]


def test_nap_tep_tu_chinh_kho(user, src):
    """Người dùng mở thư mục kho trong Explorer rồi kéo một tệp trong đó vào lại phần mềm."""
    p = src / "a.docx"; make_docx(p, ["Quyết định 1"])
    user.import_paths(p)
    f = user.store.q1("SELECT * FROM files")
    r = user.import_paths(user.store.abs_path(f))["result"]
    assert r["DUPLICATE"] == 1
    assert user.docs()["total"] == 1


def test_nap_che_do_move_xoa_tep_goc(user, src):
    p = src / "a.docx"; make_docx(p, ["Quyết định 1"])
    user.import_paths(p, mode="MOVE")
    assert not p.exists()


def test_nap_che_do_link_khong_chep(user, src):
    p = src / "a.docx"; make_docx(p, ["Quyết định liên kết"])
    user.import_paths(p, mode="LINK")
    assert p.exists() and user.docs(q="lien ket")["total"] == 1


def test_che_do_nap_sai(user, src):
    r = user.post("/import", {"paths": [str(src)], "mode": "XOA"})
    assert r.status_code == 400


def test_tai_len_tu_trinh_duyet(user):
    """Chạy bằng trình duyệt: kéo-thả là tải lên."""
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Tải lên thử</w:t></w:r></w:p></w:body></w:document>')
    j = user.upload("Tai len.docx", buf.getvalue())
    assert j["result"]["ADDED"] == 1


@pytest.mark.parametrize("fname", ["..\\..\\evil.docx", "../../evil.docx", "C:\\Windows\\evil.docx", "   "])
def test_tai_len_ten_nguy_hiem(user, store, fname):
    j = user.upload(fname, b"abc")
    assert j["status"] == "DONE"
    root_parent = os.path.dirname(store.root)
    assert not os.path.exists(os.path.join(root_parent, "evil.docx"))


def test_nap_vao_thu_muc_chi_dinh(user, src):
    fid = user.new_folder("Hợp đồng").json()["id"]
    p = src / "a.docx"; make_docx(p, ["Hợp đồng 1"])
    user.import_paths(p, folder_id=fid)
    assert user.docs(folder_id=fid)["total"] == 1


def test_nap_vao_thu_muc_khong_ton_tai(user, src):
    p = src / "a.docx"; make_docx(p, ["Hợp đồng 1"])
    r = user.import_paths(p, folder_id=99999)["result"]
    assert r["ERROR"] == 1
