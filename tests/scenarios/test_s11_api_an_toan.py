"""Nhóm 11 - Độ bền: gọi sai, gọi dồn dập, nhiều việc cùng lúc, bảo mật API cục bộ."""
import os
import threading

import pytest

from helpers import make_docx

from .kit import H, assert_no_500

BAD_CALLS = [
    ("get", "/docs/abc", None), ("get", "/docs/-1", None), ("get", "/docs/0", None), ("get", "/docs/99999999", None),
    ("get", "/files/99999/raw", None), ("get", "/files/99999/text", None), ("post", "/files/99999/open", None),
    ("post", "/files/99999/reveal", None), ("post", "/files/99999/ocr", None), ("get", "/jobs/khongco", None),
    ("patch", "/docs", {"ids": "abc", "fields": {}}), ("patch", "/docs", {}), ("patch", "/docs", None),
    ("post", "/docs/move", {"ids": [1]}), ("post", "/docs/trash", {"ids": ["x"]}), ("post", "/docs/tags", {}),
    ("post", "/relations", {"from_doc": "a"}), ("delete", "/relations/99999", None), ("post", "/folders", {}),
    ("patch", "/folders/99999", {"name": "x"}), ("post", "/rules", {"folder_id": 1}), ("post", "/import", {}),
    ("post", "/import", {"paths": "C:/"}), ("post", "/scan/plan", {}), ("post", "/reconcile/resolve", {}),
    ("post", "/reconcile/relink", {"file_id": 99999, "path": "/x"}), ("post", "/export", {"year": "abc"}),
    ("post", "/reveal_path", {"path": "/etc/passwd"}), ("post", "/reveal_path", {"path": "C:\\Windows"}),
    ("post", "/docs/99999/version", {"path": "/x"}), ("post", "/docs/99999/current/1", None),
    ("get", "/docs/99999/suggest", None), ("post", "/upload", None), ("get", "/khong-co-api", None),
]


@pytest.mark.parametrize("method,url,body", BAD_CALLS, ids=[f"{m}{u}" for m, u, _ in BAD_CALLS])
def test_goi_sai_khong_sap(user, method, url, body):
    fn = getattr(user, method)
    r = fn(url, body) if method in ("post", "patch") else fn(url)
    assert_no_500(r)


def test_khong_token(user):
    assert user.c.get("/api/state").status_code == 401


def test_sai_token(user):
    assert user.c.get("/api/state", headers={"X-QLVB-Token": "sai"}).status_code == 401


def test_host_la_bi_chan(user):
    """Trang web độc hại trỏ tên miền về 127.0.0.1 (DNS rebinding) không đọc được kho."""
    assert user.c.get("/api/state", headers={**H, "Host": "evil.example"}).status_code == 403


def test_khong_luu_cache(user):
    assert user.get("/state").headers["cache-control"].startswith("no-store")


def test_trang_giao_dien_mo_duoc(user):
    r = user.c.get("/")
    assert r.status_code == 200 and "QLVB" in r.text


def test_doc_tep_ngoai_kho_qua_duong_dan(user):
    """Không có API nào đọc được tệp tùy ý trên máy (ví dụ /etc/passwd) qua đường dẫn."""
    for url in ("/files/../../etc/passwd", "/../etc/passwd", "/web/../../etc/passwd"):
        r = user.c.get(url, headers=H)
        assert "root:" not in r.text


def test_nap_dong_thoi_nhieu_luong(user, src):
    """Nạp từ nhiều cửa sổ / kéo nhiều lần liên tiếp: STT không trùng, không lỗi khóa CSDL."""
    for t in range(4):
        d = src / f"t{t}"
        d.mkdir()
        for i in range(25):
            (d / f"{i}.txt").write_text(f"luong {t} tep {i}", encoding="utf-8")
    jobs = [user.post("/import", {"paths": [str(src / f"t{t}")]}).json() for t in range(4)]
    res = [user.wait(j, timeout=60) for j in jobs]
    assert all(r["status"] == "DONE" for r in res)
    assert sum(r["result"]["ADDED"] for r in res) == 100
    assert user.docs(limit=200)["total"] == 100


def test_sua_va_tim_cung_luc(user, src):
    for i in range(30):
        (src / f"{i}.txt").write_text(f"van ban {i}", encoding="utf-8")
    user.import_paths(src)
    ids = [r["id"] for r in user.docs(limit=100)["rows"]]
    errors = []

    def editor():
        for k, i in enumerate(ids):
            r = user.edit([i], summary=f"sua lan {k}")
            if r.status_code != 200:
                errors.append(r.text)

    def searcher():
        for _ in range(60):
            r = user.get("/docs", params={"q": "sua lan"})
            if r.status_code != 200:
                errors.append(r.text)
    ts = [threading.Thread(target=editor), threading.Thread(target=searcher), threading.Thread(target=searcher)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert not errors, errors[:3]


def test_hoi_trang_thai_lien_tuc_khi_dang_nap(user, src):
    """Giao diện hỏi trạng thái mỗi 3 giây trong lúc nạp lớn: không lỗi."""
    for i in range(80):
        (src / f"{i}.txt").write_text(f"tep {i}", encoding="utf-8")
    job = user.post("/import", {"paths": [str(src)]}).json()
    for _ in range(30):
        assert user.get("/state").status_code == 200
    assert user.wait(job)["status"] == "DONE"


def test_mo_lai_kho_sau_khi_tat_ngang(store, src, tmp_path):
    """Mất điện giữa lúc chuyển tệp: lần mở sau phải hoàn tất hoặc hủy thao tác dở, không mất tệp."""
    from qlvb.services.store import Store
    fid = store.create_folder("A")
    p = src / "a.docx"
    make_docx(p, ["x"])
    did = store.import_file(str(p))["document_id"]
    f = store.q1("SELECT * FROM files WHERE document_id=?", (did,))
    dst_rel = store.folder(fid)["rel_dir"] + "/tam.docx"
    with store.tx():
        store.db.execute("INSERT INTO pending_ops(op,file_id,src,dst) VALUES('MOVE',?,?,?)", (f["id"], f["rel_path"], dst_rel))
    os.replace(store.abs_path(f), os.path.join(store.vault, *dst_rel.split("/")))  # đĩa đã đổi, DB chưa
    root = store.root
    store.close()
    s2 = Store(root)
    try:
        f2 = s2.q1("SELECT * FROM files WHERE id=?", (f["id"],))
        assert os.path.isfile(s2.abs_path(f2))
        assert not s2.q("SELECT * FROM pending_ops")
    finally:
        s2.close()
    store.db = Store(root).db  # để fixture đóng an toàn


def test_thu_muc_du_lieu_co_dau_va_cach(tmp_path, src):
    from qlvb.services.store import Store
    s = Store(str(tmp_path / "Dữ liệu QLVB của tôi" / "Kho văn bản"))
    try:
        p = src / "a.docx"
        make_docx(p, ["có dấu"])
        assert s.import_file(str(p))["status"] == "ADDED"
        assert s.list_docs(q="co dau")["total"] == 1
    finally:
        s.close()


def test_thu_muc_du_lieu_duong_dan_rat_dai(tmp_path, src):
    """Đặt phần mềm sâu trong nhiều cấp thư mục: tên tệp tự rút gọn để vừa 218 ký tự, hoặc báo rõ."""
    from qlvb.errors import QlvbError
    from qlvb.services.store import Store
    deep = tmp_path
    while len(str(deep)) < 150:
        deep = deep / "thu_muc_rat_dai_cua_phong_ke_toan"
    s = Store(str(deep))
    try:
        p = src / "a.docx"
        make_docx(p, ["Quyết định về việc " + "rất dài " * 30])
        try:
            r = s.import_file(str(p))
            f = s.q1("SELECT * FROM files WHERE document_id=?", (r["document_id"],))
            assert len(s.abs_path(f)) <= 218
        except QlvbError as e:
            assert "dài" in str(e)
    finally:
        s.close()
