"""Nhóm 9 - Sao lưu, khôi phục, xuất sổ văn bản Excel."""
import os
import zipfile

import pytest

from helpers import make_docx
from qlvb.services import backup

from .kit import assert_no_500


@pytest.fixture
def kho(user, src):
    for i in range(5):
        make_docx(src / f"{i}.docx", [f"Số: {i}/QĐ", "QUYẾT ĐỊNH", f"Về việc số {i}"])
    user.import_paths(src)
    return user


def test_sao_luu_va_kiem(kho, store):
    j = kho.wait(kho.post("/backup").json())
    assert j["status"] == "DONE"
    assert backup.verify_backup(j["result"]["path"])["ok"]


def test_khoi_phuc_vao_thu_muc_trong(kho, store, tmp_path):
    p = backup.create_backup(store)["path"]
    dst = tmp_path / "khoi_phuc"
    backup.restore_backup(p, str(dst))
    from qlvb.services.store import Store
    s2 = Store(str(dst))
    try:
        assert s2.list_docs()["total"] == 5
        assert s2.list_docs(q="viec so 3")["total"] == 1
    finally:
        s2.close()


def test_khoi_phuc_de_len_kho_dang_dung(kho, store):
    p = backup.create_backup(store)["path"]
    with pytest.raises(ValueError):
        backup.restore_backup(p, store.root)


def test_khoi_phuc_goi_hong(kho, store, tmp_path):
    p = backup.create_backup(store)["path"]
    data = bytearray(open(p, "rb").read())
    bad = tmp_path / "hong.zip"
    bad.write_bytes(data[: len(data) // 2])
    with pytest.raises(Exception) as e:
        backup.restore_backup(str(bad), str(tmp_path / "x"))
    assert not isinstance(e.value, (KeyError, AttributeError, TypeError))


def test_khoi_phuc_goi_bi_sua(kho, store, tmp_path):
    p = backup.create_backup(store)["path"]
    out = tmp_path / "sua.zip"
    with zipfile.ZipFile(p) as zin, zipfile.ZipFile(out, "w") as zout:
        for it in zin.infolist():
            b = zin.read(it)
            if it.filename.endswith(".docx"):
                b = b + b"x"
            zout.writestr(it, b)
    with pytest.raises(ValueError):
        backup.restore_backup(str(out), str(tmp_path / "y"))


def test_khoi_phuc_goi_doc_hai(kho, tmp_path):
    """Gói 'sao lưu' do ai đó gửi có đường dẫn ../ (zip slip): không được ghi ra ngoài thư mục đích."""
    import hashlib
    import json
    evil = tmp_path / "evil.zip"
    content = b"hack"
    man = {"files": {"../../evil.txt": hashlib.sha256(content).hexdigest()}}
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("../../evil.txt", content)
        z.writestr("manifest.json", json.dumps(man))
    with pytest.raises(ValueError):
        backup.restore_backup(str(evil), str(tmp_path / "dst" / "a"))
    assert not (tmp_path / "evil.txt").exists()


def test_xuat_so(kho):
    r = kho.post("/export", {})
    assert r.status_code == 200
    assert os.path.isfile(r.json()["path"]) and r.json()["rows"] == 5


def test_xuat_so_kho_trong(user):
    r = user.post("/export", {})
    assert_no_500(r)
    assert r.json()["rows"] == 0


@pytest.mark.parametrize("params", [{"year": 1990}, {"flow": "DEN"}, {"folder_id": 9999}, {"year": -1}])
def test_xuat_so_loc(kho, params):
    assert_no_500(kho.post("/export", params))


def test_xuat_so_chong_chen_cong_thuc(kho):
    """Trích yếu bắt đầu bằng '=' (dán từ đâu đó) không được thành công thức chạy khi mở Excel."""
    did = kho.docs()["rows"][0]["id"]
    kho.edit([did], summary='=HYPERLINK("http://x.y","Bấm vào")', doc_number="+1-2", issuer="@SUM(1)")
    path = kho.post("/export", {}).json()["path"]
    from openpyxl import load_workbook
    ws = load_workbook(path).active
    for row in ws.iter_rows(values_only=True):
        for v in row:
            if isinstance(v, str):
                assert not v.startswith(("=", "+", "@")) or v.startswith("'"), f"Ô có thể chạy công thức: {v}"
    for row in ws.iter_rows():
        for c in row:
            assert c.data_type != "f", f"Ô {c.coordinate} là công thức"


def test_xuat_so_ky_tu_dieu_khien(kho):
    """Văn bản dán từ PDF có ký tự điều khiển lạ: xuất Excel vẫn phải được."""
    did = kho.docs()["rows"][0]["id"]
    kho.edit([did], notes="dòng\x00có\x07ký tự\x1b lạ")
    r = kho.post("/export", {})
    assert_no_500(r)
    assert r.status_code == 200


def test_sao_luu_tu_dong_khong_lap_lai(kho, store):
    assert backup.auto_backup_if_due(store) is not None
    assert backup.auto_backup_if_due(store) is None


def test_sao_luu_tu_dong_giu_7_ban(kho, store):
    import time
    d = os.path.join(store.root, "backups")
    for _ in range(9):
        backup.create_backup(store)
        time.sleep(1.05)  # tên tệp theo giây
    backup.auto_backup_if_due(store, hours=0)
    assert len([f for f in os.listdir(d) if f.endswith(".zip")]) <= 7
