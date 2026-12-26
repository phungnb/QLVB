"""Nhóm 20 - Hoàn tác thao tác gần nhất (mục G): chuyển thư mục, sửa hàng loạt, Thùng rác,
đổi tên thư mục; bấm nhiều lần lùi dần; tệp đang mở; nhập sai/trống; có dấu và không dấu."""
import os

import pytest

from helpers import make_docx

from .kit import assert_no_500


def _import(user, src, name="a.docx", text="Văn bản mẫu", folder_id=None):
    make_docx(src / name, [text])
    user.import_paths(src / name, folder_id=folder_id)
    rows = user.docs(limit=1000)["rows"]
    return max(r["id"] for r in rows)


def _undo(user):
    return user.post("/undo")


def _info(user):
    r = user.get("/undo")
    assert r.status_code == 200, r.text
    return r.json()["undo"]


def test_01_chua_lam_gi_thi_khong_co_hoan_tac(user):
    assert _info(user) is None
    r = _undo(user)
    assert_no_500(r)
    assert r.status_code == 400 and "Không có thao tác nào" in r.json()["error"]


def test_02_chuyen_thu_muc_roi_hoan_tac(user, src):
    fid = user.new_folder("Hợp đồng").json()["id"]
    did = _import(user, src)
    assert user.post("/docs/move", {"ids": [did], "folder_id": fid}).status_code == 200
    assert user.docs(folder_id=fid)["total"] == 1
    assert "Hợp đồng" in _info(user)["description"]
    r = _undo(user)
    assert r.status_code == 200 and r.json()["kind"] == "move"
    assert user.docs(folder_id=fid)["total"] == 0
    assert user.doc(did)["folder_id"] == user.state()["pool_id"]


def test_03_chuyen_nhieu_van_ban_hoan_tac(user, src):
    fid = user.new_folder("Lưu trữ").json()["id"]
    ids = [_import(user, src, f"{i}.docx", f"Văn bản số {i}") for i in range(3)]
    user.post("/docs/move", {"ids": ids, "folder_id": fid})
    assert user.docs(folder_id=fid)["total"] == 3
    _undo(user)
    assert user.docs(folder_id=fid)["total"] == 0


def test_04_sua_trich_yeu_co_dau_roi_hoan_tac(user, src):
    fid = user.new_folder("Quyết định").json()["id"]
    did = _import(user, src, folder_id=fid)
    cu = user.doc(did)["summary"]
    assert user.edit([did], summary="Về việc điều động cán bộ").status_code == 200
    _undo(user)
    assert user.doc(did)["summary"] == cu
    assert user.docs(q="dieu dong")["total"] == 0  # tìm không dấu không còn thấy trích yếu đã hoàn tác


def test_05_sua_hang_loat_moi_van_ban_gia_tri_cu_rieng(user, src):
    d1 = _import(user, src, "1.docx", "Một")
    d2 = _import(user, src, "2.docx", "Hai")
    user.edit([d1], issuer="Sở Tài chính")
    user.edit([d2], issuer="UBND huyện")
    user.edit([d1, d2], issuer="Nơi gửi chung", doc_type="Công văn")
    _undo(user)
    assert user.doc(d1)["issuer"] == "Sở Tài chính"
    assert user.doc(d2)["issuer"] == "UBND huyện"
    assert user.doc(d1)["doc_type"] != "Công văn"


def test_06_xoa_vao_thung_rac_roi_hoan_tac(user, src):
    did = _import(user, src)
    user.post("/docs/trash", {"ids": [did]})
    assert user.docs(trash=True)["total"] == 1
    r = _undo(user)
    assert r.json()["kind"] == "trash"
    assert user.docs(trash=True)["total"] == 0
    assert user.doc(did)["is_deleted"] == 0


def test_07_xoa_nhieu_roi_hoan_tac(user, src):
    ids = [_import(user, src, f"{i}.docx", f"Văn bản {i}") for i in range(3)]
    user.post("/docs/trash", {"ids": ids})
    assert user.docs(trash=True)["total"] == 3
    _undo(user)
    assert user.docs(trash=True)["total"] == 0


def test_08_doi_ten_thu_muc_roi_hoan_tac(user, src):
    fid = user.new_folder("Hop dong khong dau").json()["id"]
    did = _import(user, src, folder_id=fid)
    assert user.patch(f"/folders/{fid}", {"name": "Hợp đồng có dấu"}).status_code == 200
    r = _undo(user)
    assert r.json()["kind"] == "rename_folder"
    names = {f["id"]: f["name"] for f in user.state()["folders"]}
    assert names[fid] == "Hop dong khong dau"
    assert user.doc(did)["folder_id"] == fid


def test_09_hoan_tac_hai_lan_lui_dan(user, src):
    fid = user.new_folder("B").json()["id"]
    did = _import(user, src)
    user.post("/docs/move", {"ids": [did], "folder_id": fid})
    user.edit([did], summary="Trích yếu mới")
    _undo(user)  # trả trích yếu
    assert user.doc(did)["summary"] != "Trích yếu mới"
    assert user.doc(did)["folder_id"] == fid
    _undo(user)  # đưa về Bể chứa
    assert user.doc(did)["folder_id"] == user.state()["pool_id"]
    assert _undo(user).status_code == 400  # hết thao tác


def test_10_mo_ta_luon_la_thao_tac_gan_nhat(user, src):
    fid = user.new_folder("B").json()["id"]
    did = _import(user, src)
    user.post("/docs/move", {"ids": [did], "folder_id": fid})
    assert "Chuyển" in _info(user)["description"]
    user.post("/docs/trash", {"ids": [did]})
    assert "Thùng rác" in _info(user)["description"]
    _undo(user)
    assert "Chuyển" in _info(user)["description"]


def test_11_sua_khong_doi_gi_khong_tao_hoan_tac(user, src):
    did = _import(user, src)
    user.edit([did], summary=user.doc(did)["summary"])
    assert _info(user) is None


def test_12_chuyen_vao_chinh_thu_muc_dang_o(user, src):
    fid = user.new_folder("A").json()["id"]
    did = _import(user, src, folder_id=fid)
    user.post("/docs/move", {"ids": [did], "folder_id": fid})
    assert _info(user) is None


def test_13_xoa_lai_van_ban_da_trong_thung_rac(user, src):
    did = _import(user, src)
    user.post("/docs/trash", {"ids": [did]})
    user.post("/docs/trash", {"ids": [did]})  # bấm xóa lần nữa: không sinh mục hoàn tác thừa
    _undo(user)
    assert user.doc(did)["is_deleted"] == 0
    assert _info(user) is None


def test_14_doi_ten_thanh_chinh_ten_cu(user):
    fid = user.new_folder("A").json()["id"]
    user.patch(f"/folders/{fid}", {"name": "A"})
    assert _info(user) is None


def test_15_sua_ngay_sai_khong_tao_hoan_tac(user, src):
    did = _import(user, src)
    r = user.edit([did], doc_date="31/02/2026")
    assert_no_500(r)
    assert r.status_code == 400
    assert _info(user) is None


def test_16_doi_ten_trung_khong_tao_hoan_tac(user):
    user.new_folder("A")
    b = user.new_folder("B").json()["id"]
    assert user.patch(f"/folders/{b}", {"name": "A"}).status_code == 400
    assert _info(user) is None


def test_17_doi_ten_rong_khong_tao_hoan_tac(user):
    b = user.new_folder("B").json()["id"]
    assert user.patch(f"/folders/{b}", {"name": "   "}).status_code == 400
    assert _info(user) is None


def test_18_dinh_tuyen_tu_dong_khong_phai_thao_tac_hoan_tac(user, src):
    fid = user.new_folder("Quyết định").json()["id"]
    assert user.post("/rules", {"folder_id": fid, "kind": "NUMBER_CONTAINS", "pattern": "QĐ"}).status_code == 200
    make_docx(src / "qd.docx", ["Số: 125/QĐ-CTY", "QUYẾT ĐỊNH", "Về việc điều động"])
    user.import_paths(src / "qd.docx")
    assert user.docs(folder_id=fid)["total"] == 1  # đã tự xếp vào thư mục
    assert _info(user) is None  # nhưng không phải thao tác của người dùng để hoàn tác


def test_19_hoan_tac_khi_tep_dang_mo(user, src, monkeypatch):
    fid = user.new_folder("B").json()["id"]
    did = _import(user, src)
    user.post("/docs/move", {"ids": [did], "folder_id": fid})
    real = os.replace
    monkeypatch.setattr(os, "replace",
                        lambda s, d: (_ for _ in ()).throw(PermissionError(32, "in use")))
    r = _undo(user)
    assert_no_500(r)
    assert r.status_code == 400 and "đang mở" in r.json()["error"]
    assert user.doc(did)["folder_id"] == fid  # dữ liệu không hỏng
    assert _info(user) is not None  # đóng tệp rồi bấm lại được
    monkeypatch.setattr(os, "replace", real)
    assert _undo(user).status_code == 200
    assert user.doc(did)["folder_id"] == user.state()["pool_id"]


def test_20_chuyen_nhieu_mot_tep_dang_mo_chi_hoan_tac_phan_da_chuyen(user, src, monkeypatch):
    fid = user.new_folder("B").json()["id"]
    d1 = _import(user, src, "1.docx", "Một")
    d2 = _import(user, src, "2.docx", "Hai")
    locked = user.store.abs_path(user.store.q1(
        "SELECT f.* FROM files f JOIN documents d ON d.current_file_id=f.id WHERE d.id=?", (d1,)))
    real = os.replace

    def fake(s, d):
        if os.path.abspath(s) == os.path.abspath(locked):
            raise PermissionError(32, "in use")
        return real(s, d)

    monkeypatch.setattr(os, "replace", fake)
    r = user.post("/docs/move", {"ids": [d1, d2], "folder_id": fid})
    assert r.status_code == 400  # báo rõ: chuyển được 1, chưa chuyển được 1
    monkeypatch.setattr(os, "replace", real)
    assert user.doc(d1)["folder_id"] != fid
    assert user.doc(d2)["folder_id"] == fid
    _undo(user)  # chỉ đưa văn bản đã chuyển về chỗ cũ
    assert user.doc(d2)["folder_id"] == user.state()["pool_id"]
    assert user.doc(d1)["folder_id"] == user.state()["pool_id"]


def test_21_hoan_tac_khong_tao_redo(user, src):
    fid = user.new_folder("B").json()["id"]
    did = _import(user, src)
    user.post("/docs/move", {"ids": [did], "folder_id": fid})
    _undo(user)
    assert _info(user) is None  # không có "hoàn tác của hoàn tác"


def test_22_sua_hieu_luc_va_han_roi_hoan_tac(user, src):
    did = _import(user, src)
    user.edit([did], validity="HET_HIEU_LUC", expiry_date="2020-01-01")
    assert user.doc(did)["validity"] == "HET_HIEU_LUC"
    _undo(user)
    assert user.doc(did)["validity"] == "CON_HIEU_LUC"
    assert not user.doc(did)["expiry_date"]


def test_23_xoa_vinh_vien_roi_khong_ket_hoan_tac(user, src):
    did = _import(user, src)
    user.edit([did], summary="Sắp xóa hẳn")
    user.post("/docs/trash", {"ids": [did]})
    assert user.post("/docs/purge", {"ids": [did]}).status_code == 200
    assert _info(user) is None
    assert _undo(user).status_code == 400


def test_24_xoa_thu_muc_cu_roi_khong_ket_hoan_tac(user, src):
    a = user.new_folder("A").json()["id"]
    b = user.new_folder("B").json()["id"]
    did = _import(user, src, folder_id=a)
    user.post("/docs/move", {"ids": [did], "folder_id": b})
    assert user.delete(f"/folders/{a}").status_code == 200  # thư mục cũ trống, xóa được
    assert _info(user) is None  # mục hoàn tác về thư mục đã xóa được gỡ, không chặn chồng
    assert user.doc(did)["folder_id"] == b


@pytest.mark.parametrize("summary", ["Hợp đồng lao động", "Hop dong lao dong khong dau", "  Dấu   cách thừa  ", ""])
def test_25_sua_trich_yeu_cac_kieu_roi_hoan_tac(user, src, summary):
    did = _import(user, src)
    cu = user.doc(did)["summary"]
    assert user.edit([did], summary=summary).status_code == 200
    if summary.strip() and " ".join(summary.split()) != cu:
        _undo(user)
        assert user.doc(did)["summary"] == cu
