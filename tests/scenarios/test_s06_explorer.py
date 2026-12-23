"""Nhóm 6 - Người dùng thao tác thẳng trong Explorer với thư mục kho: đổi tên, chuyển, xóa, sửa bằng Word,
chép tệp lạ vào, khôi phục từ Recycle Bin. Lần mở sau (hoặc bấm Đối soát) phần mềm phải nhận ra và không mất gì."""
import os
import shutil
import time

import pytest

from helpers import make_docx

from .kit import assert_no_500


@pytest.fixture
def kho(user, src):
    fid = user.new_folder("Quyết định").json()["id"]
    for i in range(3):
        make_docx(src / f"{i}.docx", [f"Số: {i}/QĐ", "QUYẾT ĐỊNH", f"Về việc số {i}"])
    user.import_paths(src, folder_id=fid)
    user.fid = fid
    return user


def files(store):
    return store.q("SELECT * FROM files ORDER BY id")


def reconcile(user):
    j = user.wait(user.post("/reconcile/run").json())
    assert j["status"] == "DONE", j
    return j["result"], user.get("/reconcile/events").json()


def test_doi_ten_tep_trong_explorer(kho, store):
    f = files(store)[0]
    p = store.abs_path(f)
    os.rename(p, os.path.join(os.path.dirname(p), "ten moi do nguoi dung dat.docx"))
    res, ev = reconcile(kho)
    assert res["summary"].get("RELINKED") == 1 and not ev
    assert os.path.isfile(store.abs_path(files(store)[0]))


def test_chuyen_tep_sang_thu_muc_khac_trong_explorer(kho, store):
    other = kho.new_folder("Khác").json()["id"]
    dst_dir = os.path.join(store.vault, *store.folder(other)["rel_dir"].split("/"))
    f = files(store)[0]
    shutil.move(store.abs_path(f), dst_dir)
    res, ev = reconcile(kho)
    assert res["summary"].get("RELINKED") == 1
    # văn bản nên đi theo thư mục mới mà người dùng đã kéo tệp vào
    d = kho.doc(f["document_id"])
    assert d["folder_id"] == other, "Kéo tệp sang thư mục khác trong Explorer thì văn bản nên chuyển theo"


def test_xoa_tep_trong_explorer_roi_dua_vao_thung_rac(kho, store):
    f = files(store)[0]
    os.remove(store.abs_path(f))
    res, ev = reconcile(kho)
    miss = [e for e in ev if e["kind"] == "MISSING"]
    assert len(miss) == 1
    assert kho.docs(state="MISSING")["total"] == 1
    assert kho.post("/reconcile/resolve", {"id": miss[0]["id"], "action": "TRASH_DOC"}).status_code == 200
    kho.post("/docs/purge", {"ids": [f["document_id"]]})


def test_khoi_phuc_tu_recycle_bin(kho, store):
    """Xóa nhầm trong Explorer, đối soát báo mất, rồi lấy lại từ Recycle Bin: trạng thái phải về bình thường."""
    f = files(store)[0]
    p = store.abs_path(f)
    data = open(p, "rb").read()
    st = os.stat(p)
    os.remove(p)
    reconcile(kho)
    with open(p, "wb") as fh:
        fh.write(data)
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
    res, ev = reconcile(kho)
    assert not ev, ev
    assert files(store)[0]["state"] == "OK"


def test_sua_noi_dung_bang_word(kho, store):
    f = files(store)[0]
    p = store.abs_path(f)
    time.sleep(0.01)
    make_docx(p, ["Số: 0/QĐ", "QUYẾT ĐỊNH", "Nội dung đã sửa bằng Word tuần sau"])
    res, ev = reconcile(kho)
    assert res["summary"].get("MODIFIED") == 1
    assert kho.docs(q="tuan sau")["total"] == 1


def test_chep_tep_la_vao_thu_muc_kho(kho, store, src):
    d = os.path.join(store.vault, *store.folder(kho.fid)["rel_dir"].split("/"))
    make_docx(os.path.join(d, "tep chep tay.docx"), ["Tệp người dùng chép tay vào kho"])
    res, ev = reconcile(kho)
    new = [e for e in ev if e["kind"] in ("NEW", "SUGGEST_LINK")]
    assert len(new) == 1
    r = kho.post("/reconcile/resolve", {"id": new[0]["id"], "action": "NEW_DOC"})
    assert r.status_code == 200
    assert kho.docs(q="chep tay")["total"] == 1


def test_chep_trung_tep_trong_kho(kho, store):
    f = files(store)[0]
    p = store.abs_path(f)
    shutil.copy2(p, p.replace(".docx", " - Copy.docx"))
    res, ev = reconcile(kho)
    dup = [e for e in ev if e["kind"] == "DUPLICATE"]
    assert len(dup) == 1
    assert kho.post("/reconcile/resolve", {"id": dup[0]["id"], "action": "DELETE_FILE"}).status_code == 200


def test_doi_ten_thu_muc_trong_explorer(kho, store):
    """Đổi tên cả thư mục trong Explorer: mọi tệp phải được nối lại, không ra hàng loạt 'mất tệp'."""
    rel = store.folder(kho.fid)["rel_dir"]
    old = os.path.join(store.vault, rel)
    os.rename(old, os.path.join(store.vault, "QD_doi_ten_tay"))
    res, ev = reconcile(kho)
    assert res["summary"].get("RELINKED") == 3, res
    assert not [e for e in ev if e["kind"] == "MISSING"]


def test_tao_thu_muc_moi_trong_explorer_kem_tep(kho, store):
    d = os.path.join(store.vault, "Thu muc tu tao")
    os.makedirs(d)
    for i in range(2):
        make_docx(os.path.join(d, f"t{i}.docx"), [f"Tệp tự tạo {i}"])
    res, ev = reconcile(kho)
    assert len([e for e in ev if e["kind"] in ("NEW", "SUGGEST_LINK")]) == 2
    for e in kho.get("/reconcile/events").json():
        kho.post("/reconcile/resolve", {"id": e["id"], "action": "NEW_DOC"})
    assert kho.docs(q="tu tao")["total"] == 2


def test_tep_rac_office_khong_bao(kho, store):
    d = os.path.join(store.vault, *store.folder(kho.fid)["rel_dir"].split("/"))
    for n in ("~$0_QD.docx", "Thumbs.db", "desktop.ini", ".~lock.x.docx#", "x.tmp"):
        open(os.path.join(d, n), "wb").write(b"x")
    res, ev = reconcile(kho)
    assert not ev, ev


def test_xu_ly_su_kien_da_cu(kho, store):
    """Bấm xử lý một sự kiện khi tệp đã bị xóa tiếp sau lượt đối soát: báo rõ, không sập."""
    d = os.path.join(store.vault, *store.folder(kho.fid)["rel_dir"].split("/"))
    p = os.path.join(d, "la.docx")
    make_docx(p, ["lạ"])
    _, ev = reconcile(kho)
    os.remove(p)
    r = kho.post("/reconcile/resolve", {"id": ev[0]["id"], "action": "NEW_DOC"})
    assert_no_500(r)
    assert r.status_code == 400


@pytest.mark.parametrize("action", ["LINK", "TRASH_DOC", "DELETE_FILE", "XYZ", ""])
def test_thao_tac_khong_hop_su_kien(kho, store, action):
    d = os.path.join(store.vault, *store.folder(kho.fid)["rel_dir"].split("/"))
    make_docx(os.path.join(d, "la.docx"), ["lạ hoàn toàn"])
    _, ev = reconcile(kho)
    e = [x for x in ev if x["kind"] == "NEW"][0]
    r = kho.post("/reconcile/resolve", {"id": e["id"], "action": action})
    assert_no_500(r)
    assert r.status_code == 400
    kho.post("/reconcile/resolve", {"id": e["id"], "action": "NEW_DOC"})


def test_su_kien_khong_ton_tai(kho):
    assert_no_500(kho.post("/reconcile/resolve", {"id": 9999, "action": "IGNORE"}))


def test_noi_lai_tep_mat_bang_tep_khac(kho, store, src):
    f = files(store)[0]
    p = store.abs_path(f)
    backup = src / "ban_luu.docx"
    shutil.copy2(p, backup)
    os.remove(p)
    reconcile(kho)
    r = kho.post("/reconcile/relink", {"file_id": f["id"], "path": str(backup)})
    assert r.status_code == 200
    assert files(store)[0]["state"] == "OK"


def test_noi_lai_bang_tep_khong_ton_tai(kho, store, src):
    f = files(store)[0]
    r = kho.post("/reconcile/relink", {"file_id": f["id"], "path": str(src / "khong_co.docx")})
    assert_no_500(r)
    assert r.status_code == 400


def test_tep_lien_ket_ngoai_bi_xoa(user, store, src):
    p = src / "ngoai.docx"
    make_docx(p, ["tệp liên kết ngoài kho"])
    user.import_paths(p, mode="LINK")
    os.remove(p)
    _, ev = reconcile(user)
    assert [e for e in ev if e["kind"] == "MISSING"]
    did = user.docs()["rows"][0]["id"]
    user.post("/docs/trash", {"ids": [did]}); user.post("/docs/purge", {"ids": [did]})


def test_doi_soat_hai_lan_lien_tiep(kho):
    a, _ = reconcile(kho)
    b, _ = reconcile(kho)
    assert b["hashed"] == 0, "Lượt đối soát thứ hai không có thay đổi thì không cần băm lại tệp nào"
