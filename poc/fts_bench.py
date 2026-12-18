"""PoC 2: FTS5 trên N văn bản tiếng Việt độ dài thực tế (~10 KB/văn bản, phân phối log-normal).
Thiết kế: FTS5 contentless chỉ chứa văn bản đã chuẩn hóa (không dấu); văn bản gốc nén zlib ở bảng riêng.
Trích đoạn dựng bằng Python nhờ chuẩn hóa giữ nguyên vị trí ký tự.
Chạy: python -I poc/fts_bench.py --docs 50000 --out report_fts.json"""
import argparse, json, math, os, random, re, sqlite3, statistics, sys, time, zlib
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vnnorm import norm, nfc

WORDS = """quyết định điều động cán bộ công ty phòng kỹ thuật hợp đồng gia công sản phẩm
chất lượng kiểm tra nghiệm thu bàn giao thiết bị máy móc bảo dưỡng định kỳ nhà cung cấp
thanh toán tạm ứng quyết toán dự án hạng mục tiến độ báo cáo tháng quý năm kế hoạch
nhân sự tuyển dụng đào tạo an toàn lao động phòng cháy chữa cháy quy trình quy định
hướng dẫn thực hiện căn cứ theo đề nghị của giám đốc phó trưởng phòng ban hành kèm
thông báo công văn tờ trình biên bản họp cuộc ngày số về việc các đơn vị liên quan
chịu trách nhiệm thi hành kể từ ngày ký hiệu lực thay thế sửa đổi bổ sung bãi bỏ điều
khoản mục nội dung yêu cầu kỹ thuật bản vẽ thiết kế lắp ráp gia công cơ khí hàn cắt
vật tư nguyên liệu kho xuất nhập tồn đơn giá khối lượng tổng cộng thuế giá trị gia tăng
đồng việt nam bằng chữ đại diện bên a bên b cam kết bảo hành sửa chữa thay thế linh kiện
khách hàng đối tác văn phòng xưởng sản xuất ca làm việc tăng ca lương thưởng phụ cấp
hồ sơ tài liệu lưu trữ mật nội bộ phát hành nơi nhận như trên lưu vt tổ chức hành chính
đánh giá rủi ro cải tiến khắc phục phòng ngừa sự cố hỏng hóc dừng máy năng suất""".split()
RARE = ["thép không gỉ SUS304", "máy tiện CNC Mazak", "bu lông M12", "sơn tĩnh điện",
        "khuôn dập liên hoàn", "biến tần Inverter", "băng tải con lăn", "hệ thống khí nén"]
PHRASES = ["phòng cháy chữa cháy", "an toàn lao động", "kể từ ngày ký", "nghiệm thu bàn giao"]
TYPES = ["QĐ", "HĐ", "BC", "TB", "CV", "TTr", "BB", "KH"]

def make_doc(rng, i, zipf_cdf, target_len):
    parts = []
    n = 0
    while n < target_len:
        sent_len = rng.randint(8, 25)
        ws = []
        for _ in range(sent_len):
            r = rng.random()
            k = bisect(zipf_cdf, r)
            ws.append(WORDS[k])
        if rng.random() < 0.01:
            ws.insert(rng.randint(0, len(ws)), PHRASES[rng.randrange(len(PHRASES))])
        if rng.random() < 0.02:
            ws.insert(rng.randint(0, len(ws)), RARE[rng.randrange(len(RARE))])
        s = " ".join(ws).capitalize() + ". "
        parts.append(s); n += len(s)
    t = TYPES[i % len(TYPES)]
    number = f"{(i % 997) + 1}/{t}-{2015 + i % 12}"
    title = " ".join(rng.choice(WORDS) for _ in range(rng.randint(4, 9))).capitalize()
    return number, title, "".join(parts)

def bisect(cdf, x):
    lo, hi = 0, len(cdf) - 1
    while lo < hi:
        m = (lo + hi) // 2
        if cdf[m] < x: lo = m + 1
        else: hi = m
    return lo

def build(path, ndocs, mean_kb, seed=1):
    if os.path.exists(path): os.remove(path)
    for ext in ("-wal", "-shm"):
        if os.path.exists(path + ext): os.remove(path + ext)
    db = sqlite3.connect(path)
    db.executescript("""
    PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;
    CREATE TABLE docs(id INTEGER PRIMARY KEY, doc_number TEXT, title TEXT, body_z BLOB);
    CREATE VIRTUAL TABLE docs_fts USING fts5(meta, body, content='', contentless_delete=1,
        tokenize="unicode61 remove_diacritics 0 tokenchars '/-'");
    """)
    rng = random.Random(seed)
    w = [1 / (k + 1) ** 1.07 for k in range(len(WORDS))]
    s = sum(w); acc = 0; cdf = []
    for x in w: acc += x / s; cdf.append(acc)
    mu = math.log(mean_kb * 1024) - 0.5 * 0.8 ** 2
    t0 = time.perf_counter(); raw_bytes = 0
    batch = []
    for i in range(1, ndocs + 1):
        L = int(min(200_000, max(500, rng.lognormvariate(mu, 0.8))))
        number, title, body = make_doc(rng, i, cdf, L)
        raw_bytes += len(body.encode())
        batch.append((i, number, title, zlib.compress(body.encode(), 6),
                      norm(number + " " + title), norm(body)))
        if len(batch) == 1000:
            flush(db, batch); batch = []
    if batch: flush(db, batch)
    db.execute("INSERT INTO docs_fts(docs_fts) VALUES('optimize')")
    db.commit()
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    build_s = time.perf_counter() - t0
    db.close()
    return {"docs": ndocs, "raw_text_mb": round(raw_bytes / 2**20, 1),
            "build_s": round(build_s, 1), "db_mb": round(os.path.getsize(path) / 2**20, 1)}

def flush(db, batch):
    db.executemany("INSERT INTO docs(id,doc_number,title,body_z) VALUES(?,?,?,?)",
                   [b[:4] for b in batch])
    db.executemany("INSERT INTO docs_fts(rowid,meta,body) VALUES(?,?,?)",
                   [(b[0], b[4], b[5]) for b in batch])
    db.commit()

def to_match(q):
    """Chuyển truy vấn người dùng sang cú pháp FTS5: chuẩn hóa, mỗi từ là một cụm trong ngoặc kép; giữ '*' tiền tố."""
    toks = re.findall(r'[\w/\-]+\*?', norm(q))
    out = []
    for t in toks:
        star = t.endswith("*"); t = t.rstrip("*")
        out.append(f'"{t}"' + ("*" if star else ""))
    return " ".join(out)

def snippet(body_raw, terms, width=80):
    nb = norm(body_raw)  # cùng độ dài với body_raw (NFC)
    for t in terms:
        m = re.search(r'(?<!\w)' + re.escape(t), nb)
        if m:
            a = max(0, m.start() - width); b = min(len(body_raw), m.end() + width)
            return body_raw[a:m.start()] + "[" + body_raw[m.start():m.end()] + "]" + body_raw[m.end():b]
    return body_raw[:2 * width]

QUERIES = {
    "tu_pho_bien": "quyết định",
    "3_tu_pho_bien": "hợp đồng gia công thanh toán",
    "cum_tu_chinh_xac": '"phòng cháy chữa cháy"',
    "tu_hiem": "Mazak",
    "tien_to": "nghiệm*",
    "so_hieu": "125/TB-2026",
    "khong_dau": "dieu dong can bo",
    "khong_khop": "xyzabc",
}

def bench(path, reps=30):
    db = sqlite3.connect(path)
    db.execute("PRAGMA cache_size=-65536")
    res = {}
    for name, q in QUERIES.items():
        if q.startswith('"'):
            mq = '"' + " ".join(re.findall(r'[\w/\-]+', norm(q))) + '"'
        else:
            mq = to_match(q)
        terms = [t.strip('"*') for t in re.findall(r'"[^"]+"\*?', mq)]
        # lần đầu (lạnh trong tiến trình), rồi các lần nóng
        times, times_cnt = [], []
        nres = None
        for r in range(reps + 1):
            t0 = time.perf_counter()
            rows = db.execute("""SELECT f.rowid, bm25(docs_fts, 5.0, 1.0) s FROM docs_fts f
                                 WHERE docs_fts MATCH ? ORDER BY s LIMIT 20""", (mq,)).fetchall()
            out = []
            for rid, _ in rows:
                num, title, bz = db.execute("SELECT doc_number,title,body_z FROM docs WHERE id=?", (rid,)).fetchone()
                out.append((num, title, snippet(zlib.decompress(bz).decode(), terms)))
            dt = (time.perf_counter() - t0) * 1000
            t1 = time.perf_counter()
            nres = db.execute("SELECT count(*) FROM docs_fts WHERE docs_fts MATCH ?", (mq,)).fetchone()[0]
            dc = (time.perf_counter() - t1) * 1000
            if r == 0:
                first = dt
            else:
                times.append(dt); times_cnt.append(dc)
        times_new = []
        for r in range(reps):
            t0 = time.perf_counter()
            db.execute("SELECT count(*) FROM docs_fts WHERE docs_fts MATCH ?", (mq,)).fetchone()
            rows = db.execute("SELECT rowid FROM docs_fts WHERE docs_fts MATCH ? ORDER BY rowid DESC LIMIT 20", (mq,)).fetchall()
            for (rid,) in rows:
                bz = db.execute("SELECT body_z FROM docs WHERE id=?", (rid,)).fetchone()[0]
                snippet(zlib.decompress(bz).decode()[:20000], terms)
            times_new.append((time.perf_counter() - t0) * 1000)
        times_new.sort()
        times.sort(); times_cnt.sort()
        res[name] = {"query": q, "match": mq, "hits": nres,
                     "first_ms": round(first, 1),
                     "top20_snippet_p50_ms": round(statistics.median(times), 1),
                     "top20_snippet_p95_ms": round(times[int(0.95 * (len(times) - 1))], 1),
                     "count_p50_ms": round(statistics.median(times_cnt), 1),
                     "newest_count_top20_snippet_p50_ms": round(statistics.median(times_new), 1),
                     "newest_count_top20_snippet_p95_ms": round(times_new[int(0.95 * (len(times_new) - 1))], 1),
                     "sample": out[0][2][:200] if out else None}
    db.close()
    return res

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--docs", type=int, default=50000)
    ap.add_argument("--kb", type=float, default=10)
    ap.add_argument("--db", default="bench_fts.db")
    ap.add_argument("--out", default="report_fts.json")
    ap.add_argument("--skip-build", action="store_true")
    a = ap.parse_args()
    rep = {"sqlite": sqlite3.sqlite_version, "python": sys.version.split()[0], "platform": sys.platform}
    if not a.skip_build:
        rep["build"] = build(a.db, a.docs, a.kb)
        print(json.dumps(rep["build"], ensure_ascii=False))
    rep["queries"] = bench(a.db)
    json.dump(rep, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    for k, v in rep["queries"].items():
        print(f"{k:18} hits={v['hits']:>6} first={v['first_ms']:>7}ms p50={v['top20_snippet_p50_ms']:>7}ms p95={v['top20_snippet_p95_ms']:>7}ms count={v['count_p50_ms']}ms | moi_nhat p50={v['newest_count_top20_snippet_p50_ms']}ms p95={v['newest_count_top20_snippet_p95_ms']}ms")
