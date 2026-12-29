"""Nhóm 18 - Nhãn độ mật: đặt cho văn bản/thư mục, kế thừa, lọc, gõ mat:, nhập sai, để trống."""
import pytest

from helpers import make_docx

from .kit import assert_no_500


def nap(user, src, name, folder_id=None):
    p = src / name
    make_docx(p, [f"Văn bản {name}", "nội dung kiểm tra độ mật"])
    user.import_paths(p, folder_id=folder_id)
    rows = user.docs(limit=1000)["rows"]
    return max(r["id"] for r in rows)


def test_mac_dinh_khong_mat(user, src):
    did = nap(user, src, "a.docx")
    d = user.doc(did)
    assert d["secrecy"] == "" and d["effective_secrecy"] == "KHONG_MAT"
    assert user.state()["enums"]["secrecy"] == {
        "KHONG_MAT": "Không mật", "NOI_BO": "Nội bộ", "MAT": "Mật", "TOI_MAT": "Tối mật"}


def test_dat_do_mat_van_ban(user, src):
    did = nap(user, src, "a.docx")
    assert user.edit([did], secrecy="MAT").status_code == 200
    d = user.doc(did)
    assert d["secrecy"] == "MAT" and d["effective_secrecy"] == "MAT"
    assert any(h["action"] == "SECRECY_CHANGE" for h in d["history"])


@pytest.mark.parametrize("value", ["KHONG_MAT", "NOI_BO", "MAT", "TOI_MAT", ""])
def test_moi_cap_do_mat(user, src, value):
    did = nap(user, src, "a.docx")
    assert user.edit([did], secrecy=value).status_code == 200
    assert user.doc(did)["secrecy"] == value


@pytest.mark.parametrize("value", ["RAT_MAT", "mat", "Mật", "123", " ", "TOI MAT"])
def test_do_mat_sai_bi_chan(user, src, value):
    did = nap(user, src, "a.docx")
    r = user.edit([did], secrecy=value)
    assert_no_500(r)
    if value.strip():
        assert r.status_code == 400 and "Độ mật" in r.json()["error"]
        assert user.doc(did)["secrecy"] == ""


def test_thu_muc_ke_thua_va_ghi_de(user, src):
    goc = user.new_folder("2026").json()["id"]
    con = user.new_folder("Đảng ủy", goc).json()["id"]
    chau = user.new_folder("Chi bộ", con).json()["id"]
    assert user.patch(f"/folders/{goc}/secrecy", {"secrecy": "NOI_BO"}).status_code == 200
    assert user.patch(f"/folders/{con}/secrecy", {"secrecy": "MAT"}).status_code == 200
    did = nap(user, src, "a.docx", chau)
    assert user.doc(did)["effective_secrecy"] == "MAT"
    # văn bản đặt riêng ghi đè thư mục
    user.edit([did], secrecy="KHONG_MAT")
    assert user.doc(did)["effective_secrecy"] == "KHONG_MAT"
    # bỏ nhãn riêng: kế thừa lại
    user.edit([did], secrecy="")
    assert user.doc(did)["effective_secrecy"] == "MAT"
    # gỡ nhãn thư mục con: theo thư mục gốc
    user.patch(f"/folders/{con}/secrecy", {"secrecy": ""})
    assert user.doc(did)["effective_secrecy"] == "NOI_BO"


@pytest.mark.parametrize("value", ["BI_MAT", "mat", "123"])
def test_do_mat_thu_muc_sai(user, value):
    fid = user.new_folder("Hồ sơ").json()["id"]
    r = user.patch(f"/folders/{fid}/secrecy", {"secrecy": value})
    assert_no_500(r)
    assert r.status_code == 400


def test_do_mat_thu_muc_khong_ton_tai_va_be_chua(user):
    r = user.patch("/folders/99999/secrecy", {"secrecy": "MAT"})
    assert_no_500(r)
    assert r.status_code in (400, 404)
    r = user.patch(f"/folders/{user.state()['pool_id']}/secrecy", {"secrecy": "MAT"})
    assert r.status_code == 400


def test_loc_do_mat(user, src):
    fid = user.new_folder("Mật").json()["id"]
    user.patch(f"/folders/{fid}/secrecy", {"secrecy": "MAT"})
    a = nap(user, src, "a.docx", fid)
    b = nap(user, src, "b.docx")
    user.edit([b], secrecy="TOI_MAT")
    assert [r["id"] for r in user.docs(secrecy="MAT")["rows"]] == [a]
    assert [r["id"] for r in user.docs(secrecy="TOI_MAT")["rows"]] == [b]
    assert user.docs(secrecy="NOI_BO")["total"] == 0
    assert user.docs(secrecy="KHONG_MAT")["total"] == 0
    r = user.docs(secrecy="SAI")
    assert r["total"] == 0 and r["query_errors"]


@pytest.mark.parametrize("q,want", [
    ("mat:mat", "MAT"), ("mat:Mật", "MAT"), ('mat:"tối mật"', "TOI_MAT"), ("mat:toi-mat", "TOI_MAT"),
    ("mat:noi-bo", "NOI_BO"), ('mat:"nội bộ"', "NOI_BO"), ("mat:khong-mat", "KHONG_MAT"),
    ("mật:mật", "MAT"), ("domat:mat", "MAT"),
])
def test_go_mat_trong_o_tim(user, src, q, want):
    did = nap(user, src, "a.docx")
    user.edit([did], secrecy=want)
    other = nap(user, src, "b.docx")
    user.edit([other], secrecy="TOI_MAT" if want != "TOI_MAT" else "MAT")
    r = user.docs(q=q)
    assert [x["id"] for x in r["rows"]] == [did], q
    assert not r["query_errors"]


@pytest.mark.parametrize("q", ["mat:rat-mat", "mat:123", "mat:", "mat:bi-mat"])
def test_go_mat_sai(user, src, q):
    nap(user, src, "a.docx")
    r = user.docs(q=q)
    assert r["query_errors"], q
    assert r["total"] == 0, q  # gõ sai không được hiện tất cả như chưa lọc


def test_sua_hang_loat_do_mat(user, src):
    a = nap(user, src, "a.docx")
    b = nap(user, src, "b.docx")
    c = nap(user, src, "c.docx")
    assert user.edit([a, b], secrecy="NOI_BO").status_code == 200
    assert user.doc(a)["secrecy"] == user.doc(b)["secrecy"] == "NOI_BO"
    assert user.doc(c)["secrecy"] == ""
    # đặt hàng loạt về kế thừa
    assert user.edit([a, b], secrecy="").status_code == 200
    assert user.doc(a)["effective_secrecy"] == "KHONG_MAT"


def test_do_mat_kem_trich_yeu_va_tim_kiem(user, src):
    did = nap(user, src, "a.docx")
    r = user.edit([did], secrecy="MAT", summary="Kế hoạch mật năm 2027")
    assert r.status_code == 200
    assert user.docs(q="ke hoach mat:mat")["total"] == 1
    assert user.docs(q="ke hoach mat:noi-bo")["total"] == 0


def test_chuyen_thu_muc_doi_do_mat_ke_thua(user, src):
    fid = user.new_folder("Tối mật").json()["id"]
    user.patch(f"/folders/{fid}/secrecy", {"secrecy": "TOI_MAT"})
    did = nap(user, src, "a.docx")
    assert user.doc(did)["effective_secrecy"] == "KHONG_MAT"
    assert user.post("/docs/move", {"ids": [did], "folder_id": fid}).status_code == 200
    assert user.doc(did)["effective_secrecy"] == "TOI_MAT"
    assert user.docs(secrecy="TOI_MAT")["total"] == 1
