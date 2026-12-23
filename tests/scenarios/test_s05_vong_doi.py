"""Nhóm 5 - Xóa/khôi phục, phiên bản, quan hệ, nhãn; thao tác khi tệp đang mở trong Word."""
import os

import pytest

from helpers import make_docx

from .kit import assert_no_500


@pytest.fixture
def two(user, src):
    make_docx(src / "a.docx", ["Số: 10/QĐ-CTY", "QUYẾT ĐỊNH", "Về việc ban hành quy chế cũ"])
    make_docx(src / "b.docx", ["Số: 20/QĐ-CTY", "QUYẾT ĐỊNH", "Về việc ban hành quy chế mới"])
    user.import_paths(src / "a.docx", src / "b.docx")
    rows = {r["doc_number"]: r["id"] for r in user.docs()["rows"]}
    return rows["10/QĐ-CTY"], rows["20/QĐ-CTY"]


# ---------------------------------------------------------------- thùng rác
def test_xoa_roi_khoi_phuc(user, two):
    a, _ = two
    user.post("/docs/trash", {"ids": [a]})
    assert user.docs()["total"] == 1
    user.post("/docs/restore", {"ids": [a]})
    assert user.docs()["total"] == 2


def test_xoa_hai_lan(user, two):
    a, _ = two
    for _ in range(2):
        assert user.post("/docs/trash", {"ids": [a]}).status_code == 200


def test_khoi_phuc_van_ban_chua_xoa(user, two):
    assert_no_500(user.post("/docs/restore", {"ids": [two[0]]}))


def test_khoi_phuc_khi_thu_muc_goc_da_bi_xoa(user, src):
    """Xóa văn bản, xóa luôn thư mục chứa nó (được phép vì...), rồi khôi phục: văn bản phải về được đâu đó."""
    fid = user.new_folder("Tạm").json()["id"]
    make_docx(src / "a.docx", ["x"])
    user.import_paths(src / "a.docx", folder_id=fid)
    did = user.docs()["rows"][0]["id"]
    user.post("/docs/trash", {"ids": [did]})
    user.delete(f"/folders/{fid}")  # bị chặn vì còn văn bản trong thùng rác -> an toàn
    r = user.post("/docs/restore", {"ids": [did]})
    assert r.status_code == 200
    assert user.docs()["total"] == 1


def test_xoa_vinh_vien_chi_khi_trong_thung_rac(user, two):
    a, b = two
    r = user.post("/docs/purge", {"ids": [a]})
    assert r.json()["purged"] == 0  # chưa ở thùng rác thì không xóa vĩnh viễn
    user.post("/docs/trash", {"ids": [a]})
    assert user.post("/docs/purge", {"ids": [a]}).json()["purged"] == 1
    assert user.docs(trash="true")["total"] == 0


def test_xoa_vinh_vien_danh_sach_rong_khong_xoa_ca_kho(user, two):
    """Bấm 'Xóa vĩnh viễn' khi chưa chọn gì: không được xóa nhầm văn bản nào mới vào thùng rác."""
    a, _ = two
    user.post("/docs/trash", {"ids": [a]})
    r = user.post("/docs/purge", {"ids": []})
    assert_no_500(r)
    assert user.docs(trash="true")["total"] == 1


def test_khoi_phuc_khi_tep_trong_thung_rac_bi_xoa_tay(user, store, two):
    """Người dùng vào thư mục .trash xóa tay tệp rồi bấm khôi phục."""
    a, _ = two
    user.post("/docs/trash", {"ids": [a]})
    f = store.q1("SELECT * FROM files WHERE document_id=?", (a,))
    os.remove(store.abs_path(f))
    r = user.post("/docs/restore", {"ids": [a]})
    assert_no_500(r)
    # Kho phải ghi nhận mất tệp thay vì giả vờ bình thường
    from qlvb.services import reconcile
    reconcile.run(store)
    f = store.q1("SELECT * FROM files WHERE document_id=?", (a,))
    assert f["state"] == "MISSING" or not os.path.exists(store.abs_path(f)) is False
    # dọn để kiểm bất biến: đưa văn bản mất tệp vào thùng rác rồi xóa vĩnh viễn
    user.post("/docs/trash", {"ids": [a]}); user.post("/docs/purge", {"ids": [a]})


# ---------------------------------------------------------------- phiên bản
def test_them_phien_ban(user, src, two):
    a, _ = two
    make_docx(src / "a_v2.docx", ["Số: 10/QĐ-CTY", "QUYẾT ĐỊNH", "Về việc ban hành quy chế cũ (đã ký)"])
    r = user.post(f"/docs/{a}/version", {"path": str(src / "a_v2.docx")})
    assert r.status_code == 200
    d = user.doc(a)
    assert len(d["files"]) == 2 and d["current_file_id"] == r.json()["file_id"]
    assert user.docs(q="da ky")["total"] == 1


def test_them_phien_ban_trung_tep(user, src, two):
    a, _ = two
    r = user.post(f"/docs/{a}/version", {"path": str(src / "a.docx")})
    assert r.status_code == 400 and "STT" in r.json()["error"]


def test_them_phien_ban_khac_duoi(user, src, two):
    """Bản Word sửa xong in ra PDF có chữ ký: thêm làm phiên bản mới."""
    a, _ = two
    pdf = src / "a_signed.pdf"
    pdf.write_bytes(b"%PDF-1.4\n%%EOF")
    r = user.post(f"/docs/{a}/version", {"path": str(pdf)})
    assert r.status_code == 200
    assert user.doc(a)["files"][0]["ext"] == ".pdf"


def test_them_phien_ban_tep_khong_ton_tai(user, src, two):
    r = user.post(f"/docs/{two[0]}/version", {"path": str(src / "khong_co.docx")})
    assert_no_500(r)
    assert r.status_code == 400


def test_them_phien_ban_la_thu_muc(user, src, two):
    r = user.post(f"/docs/{two[0]}/version", {"path": str(src)})
    assert_no_500(r)
    assert r.status_code == 400


def test_chon_lai_phien_ban_cu(user, src, two):
    a, _ = two
    old = user.doc(a)["current_file_id"]
    make_docx(src / "v2.docx", ["phiên bản hai"])
    user.post(f"/docs/{a}/version", {"path": str(src / "v2.docx")})
    assert user.post(f"/docs/{a}/current/{old}").status_code == 200
    assert user.doc(a)["current_file_id"] == old


def test_chon_phien_ban_cua_van_ban_khac(user, two):
    a, b = two
    fb = user.doc(b)["current_file_id"]
    r = user.post(f"/docs/{a}/current/{fb}")
    assert_no_500(r)
    assert r.status_code == 400


def test_them_phien_ban_cho_van_ban_trong_thung_rac(user, src, two):
    a, _ = two
    user.post("/docs/trash", {"ids": [a]})
    make_docx(src / "v2.docx", ["phiên bản hai"])
    r = user.post(f"/docs/{a}/version", {"path": str(src / "v2.docx")})
    assert_no_500(r)


# ---------------------------------------------------------------- quan hệ
def test_thay_the_doi_hieu_luc(user, two):
    a, b = two
    assert user.post("/relations", {"from_doc": b, "to_doc": a, "kind": "THAY_THE"}).status_code == 200
    assert user.doc(a)["validity"] == "BI_THAY_THE"


def test_quan_he_voi_chinh_no(user, two):
    r = user.post("/relations", {"from_doc": two[0], "to_doc": two[0], "kind": "LIEN_QUAN"})
    assert r.status_code == 400


def test_quan_he_trung(user, two):
    a, b = two
    user.post("/relations", {"from_doc": b, "to_doc": a, "kind": "LIEN_QUAN"})
    r = user.post("/relations", {"from_doc": b, "to_doc": a, "kind": "LIEN_QUAN"})
    assert_no_500(r)
    assert len(user.doc(a)["relations"]) == 1


def test_thay_the_vong_tron(user, two):
    """A thay thế B rồi B thay thế A (gõ nhầm chiều): phải chặn để không cả hai cùng 'Bị thay thế'."""
    a, b = two
    user.post("/relations", {"from_doc": b, "to_doc": a, "kind": "THAY_THE"})
    r = user.post("/relations", {"from_doc": a, "to_doc": b, "kind": "THAY_THE"})
    assert r.status_code == 400


def test_xoa_quan_he_thay_the_tra_lai_hieu_luc(user, two):
    """Gỡ quan hệ thay thế làm nhầm: văn bản cũ nên trở lại 'Còn hiệu lực'."""
    a, b = two
    user.post("/relations", {"from_doc": b, "to_doc": a, "kind": "THAY_THE"})
    rid = user.doc(a)["relations"][0]["id"]
    assert user.delete(f"/relations/{rid}").status_code == 200
    assert user.doc(a)["validity"] == "CON_HIEU_LUC"


@pytest.mark.parametrize("kind", ["SAI", "", "thay_the"])
def test_loai_quan_he_sai(user, two, kind):
    r = user.post("/relations", {"from_doc": two[1], "to_doc": two[0], "kind": kind})
    assert_no_500(r)
    assert r.status_code == 400


def test_quan_he_toi_van_ban_khong_ton_tai(user, two):
    r = user.post("/relations", {"from_doc": two[0], "to_doc": 99999, "kind": "LIEN_QUAN"})
    assert_no_500(r)
    assert r.status_code >= 400


# ---------------------------------------------------------------- nhãn
@pytest.mark.parametrize("tag", ["DuAnA", "dự án A", "#hot", "  ", "", "x" * 300, "🔥", "a,b,c", "DuAnA "])
def test_them_nhan(user, two, tag):
    r = user.post("/docs/tags", {"ids": list(two), "add": [tag]})
    assert_no_500(r)
    names = [t["name"] for t in user.state()["tags"]]
    assert all(n.strip() for n in names), "Không được có nhãn rỗng"


def test_nhan_trung_chu_hoa_thuong(user, two):
    user.post("/docs/tags", {"ids": [two[0]], "add": ["DuAnA"]})
    user.post("/docs/tags", {"ids": [two[1]], "add": ["duana"]})
    assert len(user.state()["tags"]) == 1


def test_tim_theo_nhan(user, two):
    user.post("/docs/tags", {"ids": [two[0]], "add": ["DuAnA"]})
    assert user.docs(q="duana")["total"] == 1
    assert user.docs(tag="DuAnA")["total"] == 1


# ---------------------------------------------------------------- tệp đang mở trong Word (Windows khóa tệp)
def test_chuyen_thu_muc_khi_tep_dang_mo(user, monkeypatch, two):
    fid = user.new_folder("A").json()["id"]
    real = os.replace

    def locked(src, dst):
        if src.endswith(".docx"):
            raise PermissionError(32, "The process cannot access the file because it is being used")
        return real(src, dst)
    monkeypatch.setattr(os, "replace", locked)
    r = user.post("/docs/move", {"ids": [two[0]], "folder_id": fid})
    assert_no_500(r)
    assert r.status_code == 400 and "đang mở" in r.json()["error"]
    monkeypatch.setattr(os, "replace", real)


def test_doi_ten_thu_muc_khi_tep_ben_trong_dang_mo(user, monkeypatch, src):
    fid = user.new_folder("A").json()["id"]
    make_docx(src / "x.docx", ["x"])
    user.import_paths(src / "x.docx", folder_id=fid)
    real = os.replace

    def locked(src_, dst):
        raise PermissionError(5, "Access is denied")
    monkeypatch.setattr(os, "replace", locked)
    r = user.patch(f"/folders/{fid}", {"name": "B"})
    assert_no_500(r)
    assert r.status_code == 400
    monkeypatch.setattr(os, "replace", real)


def test_xoa_khi_tep_dang_mo(user, monkeypatch, two):
    real = os.replace
    monkeypatch.setattr(os, "replace", lambda s, d: (_ for _ in ()).throw(PermissionError(32, "in use")))
    r = user.post("/docs/trash", {"ids": [two[0]]})
    assert_no_500(r)
    monkeypatch.setattr(os, "replace", real)


# ---------------------------------------------------------------- tệp đang mở: dữ liệu không được lệch với tệp trên đĩa
# (lỗi lộ ra khi thử QLVB.exe thật trên Windows: báo "đang mở" nhưng văn bản vẫn bị đổi thư mục)
def _lock(monkeypatch, store, doc_id):
    """Khóa đúng tệp của một văn bản, giống Word giữ tệp."""
    with store.lock:
        f = store.q1("SELECT * FROM files WHERE id=(SELECT current_file_id FROM documents WHERE id=?)", (doc_id,))
    victim = os.path.normcase(store.abs_path(f))
    real = os.replace

    def locked(src, dst):
        if os.path.normcase(os.path.abspath(src)) == victim:
            raise PermissionError(32, "The process cannot access the file because it is being used")
        return real(src, dst)
    monkeypatch.setattr(os, "replace", locked)
    return real


def test_chuyen_thu_muc_tep_dang_mo_van_ban_giu_thu_muc_cu(user, monkeypatch, two):
    fid = user.new_folder("A").json()["id"]
    before = user.doc(two[0])["folder_id"]
    real = _lock(monkeypatch, user.store, two[0])
    r = user.post("/docs/move", {"ids": [two[0]], "folder_id": fid})
    assert r.status_code == 400 and "đang mở" in r.json()["error"]
    assert user.doc(two[0])["folder_id"] == before
    monkeypatch.setattr(os, "replace", real)
    assert user.post("/docs/move", {"ids": [two[0]], "folder_id": fid}).status_code == 200
    assert user.doc(two[0])["folder_id"] == fid


def test_chuyen_nhieu_van_ban_mot_tep_dang_mo(user, monkeypatch, two):
    fid = user.new_folder("A").json()["id"]
    real = _lock(monkeypatch, user.store, two[0])
    r = user.post("/docs/move", {"ids": list(two), "folder_id": fid})
    assert r.status_code == 400
    msg = r.json()["error"]
    assert "Đã chuyển 1 văn bản" in msg and "Chưa chuyển được 1" in msg
    assert user.doc(two[0])["folder_id"] != fid and user.doc(two[1])["folder_id"] == fid
    monkeypatch.setattr(os, "replace", real)


def test_xoa_tep_dang_mo_van_ban_khong_vao_thung_rac(user, monkeypatch, two):
    real = _lock(monkeypatch, user.store, two[0])
    r = user.post("/docs/trash", {"ids": [two[0]]})
    assert r.status_code == 400 and "đang mở" in r.json()["error"]
    assert not user.doc(two[0])["is_deleted"]
    assert user.docs()["total"] == 2
    monkeypatch.setattr(os, "replace", real)


def test_khoi_phuc_tep_dang_mo_van_ban_o_lai_thung_rac(user, monkeypatch, two):
    user.post("/docs/trash", {"ids": [two[0]]})
    real = _lock(monkeypatch, user.store, two[0])
    r = user.post("/docs/restore", {"ids": [two[0]]})
    assert r.status_code == 400
    assert user.doc(two[0])["is_deleted"]
    monkeypatch.setattr(os, "replace", real)
    assert user.post("/docs/restore", {"ids": [two[0]]}).status_code == 200
    assert not user.doc(two[0])["is_deleted"]


def test_van_ban_nhieu_phien_ban_mot_ban_dang_mo_tra_cac_ban_khac_ve(user, monkeypatch, two, src):
    fid = user.new_folder("A").json()["id"]
    user.post("/docs/move", {"ids": [two[0]], "folder_id": fid})
    make_docx(src / "v2.docx", ["Bản sửa lần 2"])
    assert user.post(f"/docs/{two[0]}/version", {"path": str(src / "v2.docx")}).status_code == 200
    fid2 = user.new_folder("B").json()["id"]
    paths_before = {f["id"]: f["rel_path"] for f in user.doc(two[0])["files"]}
    real = _lock(monkeypatch, user.store, two[0])  # khóa bản hiện hành (v2), bản v1 chuyển được
    r = user.post("/docs/move", {"ids": [two[0]], "folder_id": fid2})
    assert r.status_code == 400
    d = user.doc(two[0])
    assert d["folder_id"] == fid
    assert {f["id"]: f["rel_path"] for f in d["files"]} == paths_before
    for f in d["files"]:
        assert os.path.isfile(user.store.abs_path(f))
    monkeypatch.setattr(os, "replace", real)


def test_sua_so_ky_hieu_khi_tep_dang_mo_van_luu_thong_tin(user, monkeypatch, two):
    fid = user.new_folder("A").json()["id"]
    user.post("/docs/move", {"ids": [two[0]], "folder_id": fid})
    real = _lock(monkeypatch, user.store, two[0])
    r = user.edit([two[0]], doc_number="99/QĐ-MOI")
    assert r.status_code == 200, "Sửa thông tin phải lưu được dù tệp đang mở (chỉ tên tệp đổi sau)"
    assert user.doc(two[0])["doc_number"] == "99/QĐ-MOI"
    monkeypatch.setattr(os, "replace", real)
    user.edit([two[0]], doc_number="99/QĐ-MOI2")
    cur = next(f for f in user.doc(two[0])["files"] if f["id"] == user.doc(two[0])["current_file_id"])
    assert "99" in cur["rel_path"]
