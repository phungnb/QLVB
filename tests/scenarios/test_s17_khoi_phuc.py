"""Nhóm 17 - Khôi phục từ sao lưu qua API giao diện: chọn gói, kiểm tra, khôi phục ra thư mục mới."""
import hashlib
import json
import os
import zipfile

import pytest

from qlvb.services.store import Store

from .kit import assert_no_500

N = [0]


@pytest.fixture
def kho(user, src):
    for _ in range(3):
        N[0] += 1
        p = src / f"vb{N[0]}.txt"
        p.write_text(f"Quyết định điều động cán bộ đợt {N[0]}", encoding="utf-8")
        user.import_paths(p)
    return user


def sao_luu(user):
    j = user.wait(user.post("/backup").json())
    assert j["status"] == "DONE", j
    return j["result"]["path"]


def sua_goi(p, tmp_path, name, bien_doi):
    with zipfile.ZipFile(p) as z:
        entries = {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
    bien_doi(entries)
    out = tmp_path / name
    with zipfile.ZipFile(out, "w") as z:
        for arc, data in entries.items():
            z.writestr(arc, data)
    return str(out)


def test_danh_sach_goi_trong(user):
    r = user.get("/backups")
    assert r.status_code == 200 and r.json()["backups"] == []


def test_sao_luu_roi_thay_trong_danh_sach(kho):
    p = sao_luu(kho)
    lst = kho.get("/backups").json()["backups"]
    assert [b["path"] for b in lst] == [p]
    assert lst[0]["name"].endswith(".zip") and lst[0]["size"] > 0


def test_danh_sach_moi_nhat_truoc(kho):
    import shutil
    p1 = sao_luu(kho)
    p2 = os.path.join(os.path.dirname(p1), "QLVB_backup_20990101_000000.zip")
    shutil.copy2(p1, p2)
    os.utime(p1, (1000000000, 1000000000))
    os.utime(p2, (2000000000, 2000000000))
    lst = kho.get("/backups").json()["backups"]
    assert lst[0]["path"] == p2


def test_kiem_goi_tot(kho):
    r = kho.post("/backup/verify", {"path": sao_luu(kho)})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["bad"] == []


def test_khoi_phuc_ra_thu_muc_moi(kho, store, tmp_path):
    p = sao_luu(kho)
    dst = tmp_path / "khoi_phuc"
    r = kho.post("/backup/restore", {"path": p, "target": str(dst)})
    assert_no_500(r)
    assert r.status_code == 200 and r.json()["target"] == str(dst)
    s2 = Store(str(dst))
    try:
        assert s2.list_docs()["total"] == 3
        assert s2.list_docs(q="dieu dong can bo")["total"] == 3  # tìm không dấu ở bản khôi phục
    finally:
        s2.close()
    assert store.list_docs()["total"] == 3  # kho đang dùng nguyên vẹn
    assert store.q("SELECT * FROM audit_logs WHERE action='RESTORE_BACKUP'")


@pytest.mark.parametrize("body", [{"path": ""}, {"path": "   "}, {"path": "goi.zip"},
                                  {"path": "/khong/co/goi.zip"}, {}])
def test_kiem_goi_nhap_sai(kho, body):
    r = kho.post("/backup/verify", body)
    assert_no_500(r)
    assert r.status_code in (400, 422) and r.json()["error"]


@pytest.mark.parametrize("target", ["", "   ", "thu_muc_tuong_doi"])
def test_khoi_phuc_dich_nhap_sai(kho, target):
    r = kho.post("/backup/restore", {"path": sao_luu(kho), "target": target})
    assert_no_500(r)
    assert r.status_code == 400 and r.json()["error"]


def test_khoi_phuc_dich_da_co_du_lieu(kho, tmp_path):
    dst = tmp_path / "da_co"
    dst.mkdir()
    (dst / "giu_nguyen.txt").write_text("dữ liệu cũ", encoding="utf-8")
    r = kho.post("/backup/restore", {"path": sao_luu(kho), "target": str(dst)})
    assert r.status_code == 400 and "đã có dữ liệu" in r.json()["error"]
    assert (dst / "giu_nguyen.txt").read_text(encoding="utf-8") == "dữ liệu cũ"


def test_khoi_phuc_vao_trong_kho_dang_dung(kho, store):
    dst = os.path.join(store.root, "khoi_phuc")
    r = kho.post("/backup/restore", {"path": sao_luu(kho), "target": dst})
    assert r.status_code == 400 and "kho đang dùng" in r.json()["error"]
    assert not os.path.exists(dst)


def test_khoi_phuc_de_len_chinh_kho(kho, store):
    r = kho.post("/backup/restore", {"path": sao_luu(kho), "target": store.root})
    assert_no_500(r)
    assert r.status_code == 400


def test_goi_hong_checksum_bao_ten_tep(kho, tmp_path):
    def sua(e):
        arc = next(a for a in e if a.startswith("vault/"))
        sua.arc = arc
        e[arc] = e[arc] + b"x"
    bad = sua_goi(sao_luu(kho), tmp_path, "hong.zip", sua)
    v = kho.post("/backup/verify", {"path": bad})
    assert v.status_code == 200 and not v.json()["ok"] and v.json()["bad"] == [sua.arc]
    r = kho.post("/backup/restore", {"path": bad, "target": str(tmp_path / "dich")})
    assert r.status_code == 400 and sua.arc in r.json()["error"]
    assert not (tmp_path / "dich").exists()


def test_goi_thieu_manifest(kho, tmp_path):
    bad = sua_goi(sao_luu(kho), tmp_path, "thieu.zip", lambda e: e.pop("manifest.json"))
    r = kho.post("/backup/verify", {"path": bad})
    assert_no_500(r)
    assert r.status_code == 400 and "manifest.json" in r.json()["error"]


def test_goi_thieu_tep_trong_goi(kho, tmp_path):
    def bo(e):
        arc = next(a for a in e if a.startswith("vault/"))
        bo.arc = arc
        e.pop(arc)
    bad = sua_goi(sao_luu(kho), tmp_path, "thieu_tep.zip", bo)
    r = kho.post("/backup/restore", {"path": bad, "target": str(tmp_path / "dich")})
    assert r.status_code == 400 and bo.arc in r.json()["error"]


def test_goi_chua_duong_dan_doc_hai(kho, tmp_path):
    content = b"hack"
    man = {"files": {"../../evil.txt": hashlib.sha256(content).hexdigest(),
                     "data/vault.db": hashlib.sha256(b"db").hexdigest()}}
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("../../evil.txt", content)
        z.writestr("data/vault.db", b"db")
        z.writestr("manifest.json", json.dumps(man))
    r = kho.post("/backup/restore", {"path": str(evil), "target": str(tmp_path / "dich")})
    assert_no_500(r)
    assert r.status_code == 400 and "evil.txt" in r.json()["error"]
    assert not (tmp_path / "evil.txt").exists()


def test_goi_khong_phai_zip(kho, tmp_path):
    f = tmp_path / "gia.zip"
    f.write_text("đây không phải gói sao lưu", encoding="utf-8")
    r = kho.post("/backup/verify", {"path": str(f)})
    assert_no_500(r)
    assert r.status_code == 400 and "gia.zip" in r.json()["error"]
