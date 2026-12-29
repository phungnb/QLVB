"""Khôi phục từ gói sao lưu: kiểm gói rõ tệp hỏng, khôi phục ra thư mục mới, không ghi đè kho đang dùng."""
import hashlib
import json
import os
import zipfile

import pytest

from qlvb.services import backup
from qlvb.services.store import Store

N = [0]


@pytest.fixture
def kho(store, src):
    for _ in range(3):
        N[0] += 1
        p = src / f"vb{N[0]}.txt"
        p.write_text(f"Văn bản sao lưu số {N[0]} về điều động cán bộ", encoding="utf-8")
        assert store.import_file(str(p))["status"] == "ADDED"
    return store


def goi(kho):
    return backup.create_backup(kho)["path"]


def sua_goi(p, tmp_path, name, bien_doi):
    """Tạo gói mới từ gói thật, bien_doi(dict tên->bytes) sửa nội dung trước khi ghi lại."""
    with zipfile.ZipFile(p) as z:
        entries = {i.filename: z.read(i) for i in z.infolist() if not i.is_dir()}
    bien_doi(entries)
    out = tmp_path / name
    with zipfile.ZipFile(out, "w") as z:
        for arc, data in entries.items():
            z.writestr(arc, data)
    return str(out)


def test_liet_ke_goi_trong_va_co_goi(kho):
    assert backup.list_backups(kho) == []
    p = goi(kho)
    lst = backup.list_backups(kho)
    assert len(lst) == 1 and lst[0]["path"] == p and lst[0]["size"] > 0 and lst[0]["modified"]


def test_kiem_goi_tot(kho):
    v = backup.verify_backup(goi(kho))
    assert v["ok"] and v["bad"] == [] and v["files"] >= 4


def test_khoi_phuc_ra_thu_muc_moi_doc_duoc(kho, tmp_path):
    dst = tmp_path / "may_moi" / "QLVB_Data"
    r = backup.restore_backup(goi(kho), str(dst))
    assert r["ok"] and r["target"] == str(dst)
    assert not (dst / "manifest.json").exists()
    s2 = Store(str(dst))
    try:
        assert s2.list_docs()["total"] == 3
        assert s2.list_docs(q="dieu dong can bo")["total"] == 3
    finally:
        s2.close()


def test_khoi_phuc_vao_thu_muc_trong_co_san(kho, tmp_path):
    dst = tmp_path / "trong"
    dst.mkdir()
    backup.restore_backup(goi(kho), str(dst))
    assert (dst / "data" / "vault.db").is_file()


def test_khoi_phuc_ghi_nhat_ky(kho, tmp_path):
    backup.restore_backup_to(kho, goi(kho), str(tmp_path / "dich"))
    rows = kho.q("SELECT * FROM audit_logs WHERE action='RESTORE_BACKUP'")
    assert len(rows) == 1 and "dich" in rows[0]["detail"]


@pytest.mark.parametrize("target_kind", ["co_du_lieu", "la_tep", "trong_kho", "chinh_kho", "chua_kho"])
def test_dich_khong_an_toan_bi_tu_choi(kho, tmp_path, target_kind):
    p = goi(kho)
    if target_kind == "co_du_lieu":
        dst = tmp_path / "da_co"
        dst.mkdir()
        (dst / "quan_trong.txt").write_text("không được mất", encoding="utf-8")
    elif target_kind == "la_tep":
        dst = tmp_path / "tep.txt"
        dst.write_text("x", encoding="utf-8")
    elif target_kind == "trong_kho":
        dst = os.path.join(kho.root, "khoi_phuc")
    elif target_kind == "chinh_kho":
        dst = kho.root
    else:
        dst = os.path.dirname(kho.root)
    with pytest.raises(ValueError):
        backup.restore_backup_to(kho, p, str(dst))
    if target_kind == "co_du_lieu":
        assert (dst / "quan_trong.txt").read_text(encoding="utf-8") == "không được mất"


def test_dich_de_trong(kho):
    with pytest.raises(ValueError, match="thư mục đích"):
        backup.restore_backup(goi(kho), "  ")


def test_thieu_manifest(kho, tmp_path):
    bad = sua_goi(goi(kho), tmp_path, "thieu_manifest.zip", lambda e: e.pop("manifest.json"))
    with pytest.raises(ValueError, match="manifest.json"):
        backup.verify_backup(bad)


def test_manifest_hong(kho, tmp_path):
    bad = sua_goi(goi(kho), tmp_path, "manifest_hong.zip",
                  lambda e: e.update({"manifest.json": b"{khong phai json"}))
    with pytest.raises(ValueError, match="manifest.json"):
        backup.verify_backup(bad)


def test_manifest_khong_co_danh_muc(kho, tmp_path):
    bad = sua_goi(goi(kho), tmp_path, "manifest_rong.zip",
                  lambda e: e.update({"manifest.json": json.dumps({"files": {}}).encode()}))
    with pytest.raises(ValueError, match="manifest.json"):
        backup.verify_backup(bad)


def test_thieu_tep_trong_goi(kho, tmp_path):
    def bo(e):
        arc = next(a for a in e if a.startswith("vault/"))
        bo.arc = arc
        e.pop(arc)
    bad = sua_goi(goi(kho), tmp_path, "thieu_tep.zip", bo)
    with pytest.raises(ValueError) as err:
        backup.verify_backup(bad)
    assert bo.arc in str(err.value)


def test_tep_la_khong_trong_manifest(kho, tmp_path):
    bad = sua_goi(goi(kho), tmp_path, "tep_la.zip", lambda e: e.update({"vault/la.txt": b"la"}))
    with pytest.raises(ValueError, match="vault/la.txt"):
        backup.verify_backup(bad)


def test_checksum_hong_bao_ten_tep_va_khong_khoi_phuc(kho, tmp_path):
    def sua(e):
        arc = next(a for a in e if a.startswith("vault/"))
        sua.arc = arc
        e[arc] = e[arc] + b"x"
    bad = sua_goi(goi(kho), tmp_path, "hong_checksum.zip", sua)
    v = backup.verify_backup(bad)
    assert not v["ok"] and v["bad"] == [sua.arc]
    dst = tmp_path / "khong_duoc_tao"
    with pytest.raises(ValueError) as err:
        backup.restore_backup(bad, str(dst))
    assert sua.arc in str(err.value)
    assert not dst.exists()


@pytest.mark.parametrize("arc", ["../evil.txt", "vault/../../evil.txt", "/evil.txt", "C:/evil.txt", "vault\\evil.txt"])
def test_duong_dan_nguy_hiem_bi_chan(kho, tmp_path, arc):
    content = b"hack"
    man = {"files": {arc: hashlib.sha256(content).hexdigest(),
                     "data/vault.db": hashlib.sha256(b"db").hexdigest()}}
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr(arc, content)
        z.writestr("data/vault.db", b"db")
        z.writestr("manifest.json", json.dumps(man))
    with pytest.raises(ValueError) as err:
        backup.restore_backup(str(evil), str(tmp_path / "dich"))
    assert arc in str(err.value)
    assert not (tmp_path / "evil.txt").exists()


def test_goi_khong_co_vault_db(tmp_path):
    content = b"x"
    man = {"files": {"vault/a.txt": hashlib.sha256(content).hexdigest()}}
    p = tmp_path / "khong_db.zip"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("vault/a.txt", content)
        z.writestr("manifest.json", json.dumps(man))
    with pytest.raises(ValueError, match="data/vault.db"):
        backup.verify_backup(str(p))


@pytest.mark.parametrize("kind", ["khong_ton_tai", "de_trong", "la_thu_muc", "khong_phai_zip", "zip_cat_ngan"])
def test_goi_khong_hop_le(kho, tmp_path, kind):
    if kind == "khong_ton_tai":
        p = str(tmp_path / "khong_co.zip")
    elif kind == "de_trong":
        p = ""
    elif kind == "la_thu_muc":
        p = str(tmp_path)
    elif kind == "khong_phai_zip":
        f = tmp_path / "gia.zip"
        f.write_text("không phải zip", encoding="utf-8")
        p = str(f)
    else:
        data = open(goi(kho), "rb").read()
        f = tmp_path / "cat_ngan.zip"
        f.write_bytes(data[: len(data) // 2])
        p = str(f)
    with pytest.raises(ValueError):
        backup.verify_backup(p)


def test_tep_trung_lap_trong_goi(kho, tmp_path):
    p = goi(kho)
    out = tmp_path / "trung.zip"
    with zipfile.ZipFile(p) as zin, zipfile.ZipFile(out, "w") as zout:
        for i in zin.infolist():
            zout.writestr(i.filename, zin.read(i))
        zout.writestr("manifest.json", zin.read("manifest.json"))
    with pytest.raises(ValueError, match="trùng lặp"):
        backup.verify_backup(str(out))
