"""Ứng dụng tự kiểm đóng gói bằng PyInstaller. Chạy: selftest.exe --out report_selftest.json
Kiểm: SQLCipher có FTS5 và mã hóa thật, Argon2id, AES-256-GCM, PyMuPDF dựng trang, chuẩn hóa tiếng Việt."""
import json, os, sys, tempfile, time, sqlite3

def t(fn):
    s = time.perf_counter(); r = fn(); return r, round((time.perf_counter() - s) * 1000, 2)

def check_sqlcipher(tmp):
    out = {}
    for modname in ("sqlcipher3",):
        try:
            mod = __import__(modname + ".dbapi2", fromlist=["dbapi2"])
        except Exception as e:
            out[modname] = {"ok": False, "error": repr(e)}; continue
        p = os.path.join(tmp, modname + ".db")
        db = mod.connect(p)
        db.execute("PRAGMA key = 'x''2DD29CA851E7B56E4697B0E1F08507293D761A05CE4D1B628663F411A8086D99'")
        ver = db.execute("PRAGMA cipher_version").fetchone()
        try:
            db.execute("CREATE VIRTUAL TABLE f USING fts5(body, tokenize=\"unicode61 remove_diacritics 0\")")
            db.execute("INSERT INTO f VALUES('quyet dinh dieu dong QLVB_SECRET_MARKER')"); db.commit()
            hit = db.execute("SELECT count(*) FROM f WHERE f MATCH 'dieu'").fetchone()[0]
            fts5 = hit == 1
        except Exception as e:
            fts5 = repr(e)
        db.close()
        raw = open(p, "rb").read()
        plain_fail = False
        try:
            sqlite3.connect(p).execute("SELECT * FROM sqlite_master").fetchall()
        except Exception:
            plain_fail = True
        out[modname] = {"ok": fts5 is True and plain_fail and b"QLVB_SECRET_MARKER" not in raw,
                        "cipher_version": ver[0] if ver else None, "fts5": fts5,
                        "plain_sqlite_cannot_open": plain_fail,
                        "marker_absent_on_disk": b"QLVB_SECRET_MARKER" not in raw}
    return out

def check_crypto():
    from argon2.low_level import hash_secret_raw, Type
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    key, ms_kdf = t(lambda: hash_secret_raw(b"mat khau rat dai", os.urandom(16), time_cost=3,
                                            memory_cost=64 * 1024, parallelism=4, hash_len=32, type=Type.ID))
    data = os.urandom(5 << 20); n = os.urandom(12); a = AESGCM(key)
    ct, ms_enc = t(lambda: a.encrypt(n, data, None))
    pt, ms_dec = t(lambda: a.decrypt(n, ct, None))
    return {"ok": pt == data, "argon2id_64MB_t3_ms": ms_kdf, "aesgcm_5MB_enc_ms": ms_enc, "aesgcm_5MB_dec_ms": ms_dec}

def check_pdf(tmp):
    import pymupdf as fitz
    doc = fitz.open(); page = doc.new_page()
    page.insert_text((72, 72), "Quyet dinh so 125/QD", fontsize=14)
    p = os.path.join(tmp, "a.pdf"); doc.save(p)
    d = fitz.open(p)
    pix, ms = t(lambda: d[0].get_pixmap(dpi=110))
    txt = d[0].get_text()
    return {"ok": "125/QD" in txt, "render_page_110dpi_ms": ms, "pymupdf": fitz.VersionBind}

def check_vn():
    here = getattr(sys, "_MEIPASS", os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    sys.path.insert(0, here); sys.path.insert(0, os.path.join(here, ".."))
    from vnnorm import norm
    return {"ok": norm("Quyết định ĐIỀU ĐỘNG") == "quyet dinh dieu dong"}

def main():
    out = sys.argv[sys.argv.index("--out") + 1] if "--out" in sys.argv else "report_selftest.json"
    tmp = tempfile.mkdtemp(prefix="qlvb_st_")
    rep = {"frozen": getattr(sys, "frozen", False), "python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version}
    for name, fn in (("sqlcipher", lambda: check_sqlcipher(tmp)), ("crypto", check_crypto),
                     ("pdf", lambda: check_pdf(tmp)), ("vnnorm", check_vn)):
        try: rep[name] = fn()
        except Exception as e: rep[name] = {"ok": False, "error": repr(e)}
    json.dump(rep, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(rep, ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
