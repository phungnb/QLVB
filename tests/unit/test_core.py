import os
import shutil
import time

import pytest

from helpers import make_docx
from qlvb.constants import TRASH_DIR
from qlvb.errors import QlvbError
from qlvb.services import backup, reconcile


def qd(src, name="QD.docx", num="125/QĐ-CTY", summary="Về việc điều động cán bộ phòng Kỹ thuật", extra=""):
    p = src / name
    make_docx(p, ["CÔNG TY ABC", f"Số: {num}", "Hà Nội, ngày 15 tháng 12 năm 2026", "QUYẾT ĐỊNH", summary, "Điều 1. " + extra])
    return str(p)

def test_import_suggest_and_stt(store, src):
    r = store.import_file(qd(src))
    assert r["status"] == "ADDED" and r["stt"].endswith("-0001")
    d = store.get_doc(r["document_id"])
    assert d["doc_number"] == "125/QĐ-CTY" and d["doc_date"] == "2026-12-15" and d["doc_type"] == "Quyết định"
    assert d["folder_id"] == store.pool_id
    f = store.q1("SELECT * FROM files WHERE id=?", (d["current_file_id"],))
    assert f["rel_path"].startswith("_00_BE_CHUA/") and os.path.isfile(store.abs_path(f))
    # trùng nội dung bị chặn
    shutil.copy(qd(src), src / "copy.docx")
    assert store.import_file(str(src / "copy.docx"))["status"] == "DUPLICATE"
    # tệp rác
    (src / "~$QD.docx").write_bytes(b"x")
    assert store.import_file(str(src / "~$QD.docx"))["status"] == "JUNK"

def test_route_rule_and_stt_immutable(store, src):
    fid = store.create_folder("Quyết định")
    store.add_rule(fid, "NUMBER_CONTAINS", "QĐ")
    r = store.import_file(qd(src))
    assert r["routed_to"] == fid
    d = store.get_doc(r["document_id"])
    stt = d["stt"]
    f = store.q1("SELECT * FROM files WHERE id=?", (d["current_file_id"],))
    assert f["rel_path"].startswith(store.folder(fid)["rel_dir"] + "/" + stt)
    fid2 = store.create_folder("Lưu trữ")
    store.move_docs([d["id"]], fid2)
    assert store.get_doc(d["id"])["stt"] == stt  # STT không đổi khi chuyển thư mục
    f = store.q1("SELECT * FROM files WHERE id=?", (d["current_file_id"],))
    assert os.path.isfile(store.abs_path(f)) and "Luu_tru" in f["rel_path"]

def test_edit_renames_file_and_path_limit(store, src):
    fid = store.create_folder("Hợp đồng")
    r = store.import_file(qd(src, num="08/HĐ-26"), folder_id=fid)
    store.update_docs([r["document_id"]], {"summary": "Hợp đồng gia công " + "rất dài " * 40})
    f = store.q1("SELECT f.* FROM files f JOIN documents d ON d.current_file_id=f.id WHERE d.id=?", (r["document_id"],))
    assert os.path.isfile(store.abs_path(f))
    assert len(store.abs_path(f)) <= 218
    with pytest.raises(QlvbError):
        store.update_docs([r["document_id"]], {"doc_date": "15/12/2026"})

def test_folder_rename_depth_delete(store, src):
    a = store.create_folder("A"); b = store.create_folder("B", a); c = store.create_folder("C", b); d = store.create_folder("D", c)
    with pytest.raises(QlvbError):
        store.create_folder("E", d)
    r = store.import_file(qd(src), folder_id=c)
    store.rename_folder(a, "Anpha")
    f = store.q1("SELECT f.* FROM files f JOIN documents d ON d.current_file_id=f.id WHERE d.id=?", (r["document_id"],))
    assert f["rel_path"].startswith(store.folder(a)["rel_dir"] + "/") and os.path.isfile(store.abs_path(f))
    with pytest.raises(QlvbError):
        store.delete_folder(c)
    with pytest.raises(QlvbError):
        store.delete_folder(store.pool_id)

def test_trash_restore_purge(store, src):
    r = store.import_file(qd(src)); i = r["document_id"]
    store.trash_docs([i])
    f = store.q1("SELECT f.* FROM files f JOIN documents d ON d.current_file_id=f.id WHERE d.id=?", (i,))
    assert f["rel_path"].startswith(TRASH_DIR + "/") and os.path.isfile(store.abs_path(f))
    assert store.list_docs(q="dieu dong")["total"] == 0
    assert store.list_docs(trash=True)["total"] == 1
    store.restore_docs([i])
    assert store.list_docs(q="dieu dong")["total"] == 1
    store.trash_docs([i])
    assert store.purge_trash() == 0  # chưa đủ 30 ngày
    assert store.purge_trash(ids=[i]) == 1
    assert not os.path.exists(store.abs_path(f))

def test_search_vietnamese(store, src):
    store.import_file(qd(src, "a.docx", "125/QĐ-CTY", "Về việc điều động cán bộ", "Đơn vị Đà Nẵng"))
    store.import_file(qd(src, "b.docx", "08/HĐ-26", "Hợp đồng gia công khung máy", "thép SUS304"))
    # không dấu khớp cả "Điều 1 ... Hợp đồng" -> 2; cụm từ chính xác -> 1
    assert store.list_docs(q="dieu dong")["total"] == 2
    assert store.list_docs(q='"Điều Động"')["total"] == 1
    assert store.list_docs(q="da nang")["total"] == 1
    assert store.list_docs(q="08/HĐ-26")["total"] == 1
    assert store.list_docs(q="sus304")["total"] == 1
    assert store.list_docs(q='"gia cong khung"')["total"] == 1
    assert store.list_docs(q="gia*")["total"] == 1
    r = store.list_docs(q='"dieu dong"', sort="rel")
    assert r["sort_used"] == "rel" and "[[" in r["rows"][0]["snippet"]

def test_relations_versions_tags(store, src):
    old = store.import_file(qd(src, "old.docx", "98/QĐ-CTY"))["document_id"]
    new = store.import_file(qd(src, "new.docx", "131/QĐ-CTY"))["document_id"]
    store.add_relation(new, old, "THAY_THE")
    assert store.get_doc(old)["validity"] == "BI_THAY_THE"
    assert store.list_docs(validity="CON_HIEU_LUC")["total"] == 1
    v2 = qd(src, "new_signed.docx", "131/QĐ-CTY", extra="bản đã ký đóng dấu")
    fid = store.add_version(new, v2)
    det = store.doc_detail(new)
    assert det["current_file_id"] == fid and len(det["files"]) == 2
    assert store.list_docs(q="dong dau")["total"] == 1
    store.set_tags([new], add=["DuAnA"])
    assert store.list_docs(q="duana")["total"] == 1 and store.list_docs(tag="DuAnA")["total"] == 1

def test_scan_dry_run_and_commit(store, src, tmp_path):
    d = tmp_path / "old"; (d / "sub").mkdir(parents=True)
    make_docx(d / "a.docx", ["Số: 1/QĐ", "QUYẾT ĐỊNH", "Về việc A"])
    shutil.copy(d / "a.docx", d / "sub" / "a (1).docx")
    make_docx(d / "b.docx", ["BÁO CÁO", "Tình hình tháng 11"])
    (d / "~$a.docx").write_bytes(b"x"); (d / "Thumbs.db").write_bytes(b"x")
    plan = store.scan_plan(str(d))
    assert plan["counts"] == {"add": 2, "dup": 1, "junk": 2, "error": 0}
    assert store.list_docs()["total"] == 0  # dry-run không ghi gì
    res = store.scan_commit(plan["job_id"], mode="LINK")
    assert res["added"] == 2
    ext = store.q("SELECT ext_path FROM files")
    assert all(r["ext_path"] for r in ext)
    with pytest.raises(QlvbError):
        store.scan_commit(plan["job_id"])

def test_reconcile(store, src):
    fid = store.create_folder("BC")
    ids = [store.import_file(qd(src, f"{n}.docx", f"{n}/BC", f"Báo cáo {n}"), folder_id=fid)["document_id"] for n in (1, 2, 3)]
    paths = [store.abs_path(store.q1("SELECT f.* FROM files f JOIN documents d ON d.current_file_id=f.id WHERE d.id=?", (i,))) for i in ids]
    time.sleep(0.01)
    make_docx(paths[0] + ".tmp", ["Số: 1/BC", "BÁO CÁO", "đã sửa bằng Office"]); os.replace(paths[0] + ".tmp", paths[0])
    os.replace(paths[1], os.path.join(os.path.dirname(paths[1]), "doi ten.docx"))
    os.remove(paths[2])
    r = reconcile.run(store)
    assert r["summary"] == {"MODIFIED": 1, "RELINKED": 1, "MISSING": 1}
    assert store.list_docs(q="sua bang office")["total"] == 1
    ev = reconcile.list_events(store)
    assert [e["kind"] for e in ev] == ["MISSING"]
    reconcile.resolve(store, ev[0]["id"], "TRASH_DOC")
    assert store.list_docs(trash=True)["total"] == 1
    r2 = reconcile.run(store)
    assert r2["hashed"] == 0 and r2["summary"] == {}

def test_recover_pending_after_crash(store, src):
    fid = store.create_folder("X")
    i = store.import_file(qd(src), folder_id=fid)["document_id"]
    f = store.q1("SELECT f.* FROM files f JOIN documents d ON d.current_file_id=f.id WHERE d.id=?", (i,))
    # giả lập: đã ghi ý định + đã di chuyển tệp, chưa kịp cập nhật DB
    dst = "X_moi/" + os.path.basename(f["rel_path"])
    with store.tx():
        store.db.execute("INSERT INTO pending_ops(op,file_id,src,dst) VALUES('MOVE',?,?,?)", (f["id"], f["rel_path"], dst))
    os.makedirs(os.path.join(store.vault, "X_moi"))
    os.replace(store.abs_path(f), os.path.join(store.vault, "X_moi", os.path.basename(f["rel_path"])))
    out = store.recover_pending()
    assert out[0][0] == "ROLL_FORWARD"
    assert store.q1("SELECT rel_path FROM files WHERE id=?", (f["id"],))["rel_path"] == dst

def test_backup_restore_export(store, src, tmp_path):
    store.import_file(qd(src))
    b = backup.create_backup(store)
    assert backup.verify_backup(b["path"])["ok"]
    target = tmp_path / "newpc"
    backup.restore_backup(b["path"], str(target))
    from qlvb.services.store import Store
    s2 = Store(str(target))
    assert s2.list_docs(q="dieu dong")["total"] == 1
    f = s2.q1("SELECT * FROM files")
    assert os.path.isfile(s2.abs_path(f))
    s2.close()
    x = backup.export_register(store, str(tmp_path / "so.xlsx"))
    assert x["rows"] == 1 and os.path.getsize(x["path"]) > 0
