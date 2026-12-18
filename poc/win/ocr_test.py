"""PoC OCR tiếng Việt: dựng ảnh văn bản hành chính, làm xấu giống bản scan (xoay, nhiễu, mờ, JPEG),
chạy Tesseract với gói vie, đo thời gian/trang và tỷ lệ lỗi ký tự (CER) có dấu và sau khi bỏ dấu.
LƯU Ý: ảnh tổng hợp, không thay được 20 trang scan thật. Chạy: python ocr_test.py --tesseract PATH --out r.json"""
import argparse, io, json, os, random, subprocess, sys, tempfile, time
from PIL import Image, ImageDraw, ImageFilter, ImageFont
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from vnnorm import norm, nfc

TEXT = """CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM
Độc lập - Tự do - Hạnh phúc
QUYẾT ĐỊNH
Về việc điều động cán bộ phòng Kỹ thuật
Căn cứ Điều lệ tổ chức và hoạt động của Công ty;
Căn cứ đề nghị của Trưởng phòng Tổ chức - Hành chính,
Điều 1. Điều động ông Nguyễn Văn Bình, kỹ sư cơ khí, đến nhận nhiệm vụ tại xưởng gia công số 2 kể từ ngày 15 tháng 12 năm 2026.
Điều 2. Ông Bình có trách nhiệm bàn giao hồ sơ, tài liệu, thiết bị đang quản lý cho người kế nhiệm trước ngày 14 tháng 12 năm 2026.
Điều 3. Phòng Tổ chức - Hành chính, phòng Kỹ thuật, phòng Kế toán và cá nhân có tên tại Điều 1 chịu trách nhiệm thi hành Quyết định này.
Quyết định có hiệu lực kể từ ngày ký và thay thế Quyết định số 98/QĐ-CTY ngày 02 tháng 3 năm 2025.
Nơi nhận: Như Điều 3; Lưu: VT, TCHC."""

def lev(a, b):
    if len(a) < len(b): a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]

def clean(s):
    return " ".join(nfc(s).split())

def render(font_path, degrade, seed):
    rng = random.Random(seed)
    W, H = 1654, 2339  # A4 @200dpi
    img = Image.new("L", (W, H), 255); d = ImageDraw.Draw(img)
    font = ImageFont.truetype(font_path, 34)
    y = 150
    for para in TEXT.split("\n"):
        line = ""
        for w in para.split():
            test = (line + " " + w).strip()
            if d.textlength(test, font=font) > W - 300:
                d.text((150, y), line, font=font, fill=0); y += 52; line = w
            else:
                line = test
        d.text((150, y), line, font=font, fill=0); y += 62
    if degrade:
        img = img.rotate(rng.uniform(-1.5, 1.5), fillcolor=255, resample=Image.BICUBIC)
        img = img.filter(ImageFilter.GaussianBlur(0.9))
        px = img.load()
        for _ in range(W * H // 120):
            x, yy = rng.randrange(W), rng.randrange(H); px[x, yy] = rng.choice((0, 120, 255))
        b = io.BytesIO(); img.save(b, "JPEG", quality=45); img = Image.open(io.BytesIO(b.getvalue()))
    return img

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--tesseract", default="tesseract")
    ap.add_argument("--tessdata", default=None); ap.add_argument("--out", default="report_ocr.json")
    ap.add_argument("--font", default=r"C:\Windows\Fonts\times.ttf"); a = ap.parse_args()
    tmp = tempfile.mkdtemp(); ref = clean(TEXT); refn = norm(ref)
    rep = {"note": "Ảnh tổng hợp A4 200dpi, không phải scan thật", "runs": {}}
    ver = subprocess.run([a.tesseract, "--version"], capture_output=True, text=True)
    rep["tesseract_version"] = (ver.stdout or ver.stderr).splitlines()[0] if (ver.stdout or ver.stderr) else None
    for name, deg in (("sach", False), ("giong_scan", True)):
        p = os.path.join(tmp, name + ".png"); render(a.font, deg, 7).save(p)
        cmd = [a.tesseract, p, "stdout", "-l", "vie", "--psm", "6"]
        if a.tessdata: cmd += ["--tessdata-dir", a.tessdata]
        t = time.perf_counter(); r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        dt = time.perf_counter() - t
        hyp = clean(r.stdout)
        rep["runs"][name] = {"seconds": round(dt, 2), "rc": r.returncode, "stderr": r.stderr[-300:],
                             "cer_co_dau": round(lev(ref, hyp) / len(ref), 4),
                             "cer_khong_dau": round(lev(refn, norm(hyp)) / len(refn), 4),
                             "sample": hyp[:300]}
    json.dump(rep, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(rep, ensure_ascii=False, indent=1))

if __name__ == "__main__":
    main()
