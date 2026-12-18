"""Kiểm các ca Reconciler + kill giữa lúc di chuyển + hiệu năng lượt nhanh.
Chạy: python -I poc/test_reconciler.py [--perf 50000] --out report_reconciler.json"""
import argparse, json, os, shutil, subprocess, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import reconciler as R

def write(p, data):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f: f.write(data)

def fresh(tmp):
    tmp = tempfile.mkdtemp(dir=tmp)  # mỗi ca một thư mục riêng (Windows khóa tệp DB đang mở)
    root = os.path.join(tmp, "vault"); dbp = os.path.join(tmp, "v.db")
    shutil.rmtree(root, ignore_errors=True)
    for e in ("", "-wal", "-shm"):
        if os.path.exists(dbp + e): os.remove(dbp + e)
    files = {
        "01_QD/001_125-QD_Quy_dinh_QC_v1.docx": b"QD125 noi dung goc",
        "01_QD/002_126-QD_Dieu_dong_v1.pdf": b"QD126 pdf",
        "02_HD/001_08-HD_Gia_cong_v1.xlsx": b"HD08 bang gia",
        "02_HD/002_09-HD_Mua_ban_v1.pdf": b"HD09 pdf",
        "03_BC/001_BC_thang_11_v1.docx": b"BC thang 11",
        "03_BC/002_BC_thang_12_v1.docx": b"BC thang 12",
    }
    for rel, d in files.items(): write(os.path.join(root, rel), d)
    db = R.open_db(dbp)
    for rel in files: R.add_file(db, root, rel)
    return db, root, dbp

def case_tests(tmp):
    db, root, dbp = fresh(tmp)
    J = lambda *p: os.path.join(root, *p)
    # 1. Sửa tại chỗ như Office: ghi tệp tạm, xóa gốc, đổi tên tệp tạm thành tên gốc
    tmpf = J("01_QD", "~WRL0001.tmp"); write(tmpf, b"QD125 noi dung DA SUA")
    os.remove(J("01_QD", "001_125-QD_Quy_dinh_QC_v1.docx")); os.replace(tmpf, J("01_QD", "001_125-QD_Quy_dinh_QC_v1.docx"))
    # 2. Đổi tên trong Explorer
    os.replace(J("01_QD", "002_126-QD_Dieu_dong_v1.pdf"), J("01_QD", "QD 126 dieu dong.pdf"))
    # 3. Đổi tên thư mục (kéo theo 2 tệp)
    os.replace(J("02_HD"), J("02_Hop_dong"))
    # 4. Đổi tên + sửa nội dung
    os.remove(J("03_BC", "001_BC_thang_11_v1.docx")); write(J("03_BC", "001_BC_thang_11_v1 (sua).docx"), b"BC thang 11 SUA")
    # 5. Xóa tay
    os.remove(J("03_BC", "002_BC_thang_12_v1.docx"))
    # 6. Copy trùng + tệp rác Office + tệp lạ
    shutil.copy(J("02_Hop_dong", "002_09-HD_Mua_ban_v1.pdf"), J("02_Hop_dong", "002_09-HD_Mua_ban_v1 - Copy.pdf"))
    write(J("01_QD", "~$1_125-QD.docx"), b"lock")
    write(J("01_QD", "tai_lieu_moi.pdf"), b"moi hoan toan")
    r = R.reconcile(db, root)
    kinds = {}
    for k, v in r["events"]: kinds.setdefault(k, []).append(v)
    expect = {"MODIFIED": 1, "RELINKED": 3, "SUGGEST_LINK": 1, "DUPLICATE": 1, "NEW": 1, "MISSING_FILE": 2}
    # MISSING_FILE = 2: tệp bị xóa tay + tệp gốc của ca đổi tên+sửa (chờ người dùng xác nhận gợi ý)
    got = {k: len(v) for k, v in kinds.items()}
    # chạy lại lần 2: không được báo lại MODIFIED/RELINKED và không băm lại tệp đã biết
    r2 = R.reconcile(db, root)
    k2 = {}
    for k, v in r2["events"]: k2[k] = k2.get(k, 0) + 1
    ok = got == expect and "MODIFIED" not in k2 and "RELINKED" not in k2
    db.close()
    return {"pass": ok, "expected": expect, "got": got, "events": kinds,
            "second_run": k2, "second_run_hashed": r2["hashed"]}

def crash_tests(tmp):
    out = {}
    for stage in ("after_log", "after_move", "none"):
        db, root, dbp = fresh(tmp); db.close()
        env = dict(os.environ); env.pop("QLVB_CRASH_AT", None)
        if stage != "none": env["QLVB_CRASH_AT"] = stage
        p = subprocess.run([sys.executable, "-I", os.path.join(HERE, "reconciler.py"), "move", dbp, root, "1",
                            "09_Luu/001_125-QD_Quy_dinh_QC_v1.docx"], env=env)
        db = R.open_db(dbp)
        rec = R.recover(db, root)
        path = db.execute("SELECT rel_path FROM files WHERE id=1").fetchone()[0]
        consistent = os.path.exists(os.path.join(root, path))
        pend = db.execute("SELECT count(*) FROM pending_ops").fetchone()[0]
        r = R.reconcile(db, root)
        bad = [e for e in r["events"] if e[0] in ("MISSING_FILE", "NEW")]
        out[stage] = {"exit": p.returncode, "recover": rec, "db_path": path,
                      "pass": consistent and pend == 0 and not bad}
        db.close()
    return out

def perf(tmp, n):
    root = os.path.join(tmp, "perf"); dbp = os.path.join(tmp, "perf.db")
    shutil.rmtree(root, ignore_errors=True)
    if os.path.exists(dbp): os.remove(dbp)
    for i in range(n):
        write(os.path.join(root, f"{i % 40:02d}_TM", f"{i // 40 % 12:02d}", f"{i:06d}_VB.pdf"), os.urandom(2048))
    db = R.open_db(dbp)
    t = time.perf_counter()
    db.execute("BEGIN")
    for rel, full in R.walk(root): R.add_file(db, root, rel)
    db.execute("COMMIT")
    first = time.perf_counter() - t
    r1 = {"events": []}
    t = time.perf_counter(); r2 = R.reconcile(db, root); second = time.perf_counter() - t
    db.close()
    # băm: đo thông lượng trên 1 tệp 200 MB
    big = os.path.join(tmp, "big.bin")
    with open(big, "wb") as f:
        for _ in range(200): f.write(os.urandom(1 << 20))
    t = time.perf_counter(); R.sha256(big); hs = time.perf_counter() - t
    os.remove(big)
    return {"files": n, "initial_import_hash_s": round(first, 2), 
            "fast_run_s": round(second, 2), "fast_run_hashed": r2["hashed"],
            "sha256_MB_per_s": round(200 / hs, 0)}

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--perf", type=int, default=0)
    ap.add_argument("--out", default="report_reconciler.json"); a = ap.parse_args()
    tmp = tempfile.mkdtemp(prefix="qlvb_rec_")
    rep = {"platform": sys.platform, "cases": case_tests(tmp), "crash": crash_tests(tmp)}
    if a.perf: rep["perf"] = perf(tmp, a.perf)
    shutil.rmtree(tmp, ignore_errors=True)
    json.dump(rep, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps({"cases": rep["cases"]["pass"], "got": rep["cases"]["got"],
                      "crash": {k: v["pass"] for k, v in rep["crash"].items()},
                      "perf": rep.get("perf")}, ensure_ascii=False, indent=1))
    sys.exit(0 if rep["cases"]["pass"] and all(v["pass"] for v in rep["crash"].values()) else 1)
