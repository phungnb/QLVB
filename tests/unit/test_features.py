import datetime
import os
import shutil

import pytest

from helpers import make_docx
from qlvb.errors import QlvbError
from qlvb.workers.inbox import InboxWatcher


def mk(src, name, lines):
    p = src / name; make_docx(p, lines); return str(p)

def test_expiry_auto_and_filter(store, src):
    a = store.import_file(mk(src, "a.docx", ["Số: 1/HĐ", "HỢP ĐỒNG", "thuê xưởng"]))["document_id"]
    b = store.import_file(mk(src, "b.docx", ["Số: 2/HĐ", "HỢP ĐỒNG", "bảo trì máy"]))["document_id"]
    today = datetime.date.today()
    store.update_docs([a], {"expiry_date": (today - datetime.timedelta(days=1)).isoformat()})
    store.update_docs([b], {"expiry_date": (today + datetime.timedelta(days=10)).isoformat(), "effective_date": today.isoformat()})
    assert store.get_doc(a)["validity"] == "HET_HIEU_LUC"   # quá hạn -> tự hết hiệu lực
    assert store.get_doc(b)["validity"] == "CON_HIEU_LUC"
    r = store.list_docs(expiring_days=30)
    assert [x["id"] for x in r["rows"]] == [b]
    assert store.stats()["expiring"] == 1
    with pytest.raises(QlvbError):
        store.update_docs([b], {"expiry_date": "31/12/2026"})

def test_rules_any_all_regex(store, src):
    hd = store.create_folder("Hợp đồng"); kt = store.create_folder("Kỹ thuật"); ncc = store.create_folder("NCC")
    store.add_rule(ncc, "ALL_WORDS", "thép SUS304")
    store.add_rule(kt, "ANY_WORD", "bản vẽ, CNC")
    store.add_rule(hd, "REGEX", r"\bHĐ-\d{2}\b")
    with pytest.raises(QlvbError):
        store.add_rule(hd, "REGEX", "([")
    r1 = store.import_file(mk(src, "1.docx", ["Báo giá", "Mua thép không gỉ SUS304 cho khung"]))
    r2 = store.import_file(mk(src, "2.docx", ["Đề nghị", "Sửa máy CNC xưởng 2"]))
    r3 = store.import_file(mk(src, "3.docx", ["Số: 08/HĐ-26", "điều khoản thanh toán"]))
    r4 = store.import_file(mk(src, "4.docx", ["Thông báo nghỉ lễ"]))
    assert (r1["routed_to"], r2["routed_to"], r3["routed_to"], r4["routed_to"]) == (ncc, kt, hd, None)

def test_suggest_folder(store, src):
    hd = store.create_folder("Hợp đồng"); qd = store.create_folder("Quyết định")
    for i in range(10):
        store.import_file(mk(src, f"h{i}.docx", [f"Số: {i}/HĐ", "HỢP ĐỒNG", f"Hợp đồng gia công cơ khí lô {i}", "Bên A Bên B thanh toán bảo hành"]), folder_id=hd)
        store.import_file(mk(src, f"q{i}.docx", [f"Số: {i}/QĐ", "QUYẾT ĐỊNH", f"Về việc điều động nhân sự đợt {i}", "Giám đốc quyết định thi hành"]), folder_id=qd)
    new = store.import_file(mk(src, "new.docx", ["HỢP ĐỒNG", "Hợp đồng gia công khung máy", "Bên A Bên B bảo hành 12 tháng"]))["document_id"]
    s = store.suggest_folders(new)
    assert s and s[0]["folder_id"] == hd
    assert len(s) == 1 or s[0]["score"] > s[1]["score"]
    assert store.get_doc(new)["folder_id"] == store.pool_id  # chỉ gợi ý, không tự chuyển

def test_inbox(store, src):
    w = InboxWatcher(store, interval=999)
    p = os.path.join(w.dir, "scan1.docx"); make_docx(p, ["Số: 5/CV", "CÔNG VĂN", "đề nghị bàn giao"])
    assert w.scan_once() == 0            # lượt đầu: chờ tệp đứng yên
    assert w.scan_once() == 1 and not os.path.exists(p)
    shutil.copy(store.abs_path(store.q1("SELECT * FROM files")), os.path.join(w.dir, "lai.docx"))
    w.scan_once(); w.scan_once()
    assert os.path.exists(os.path.join(w.dir, "_trung", "lai.docx"))
    assert store.stats()["pool"] == 1
