"""PoC: xem PDF "nhạy cảm" trong WebView2 có để lại bản rõ trên đĩa không.
Máy chủ 127.0.0.1 trả một PDF không nén chứa chuỗi đánh dấu; cửa sổ pywebview mở PDF rồi tự đóng.
Sau đó dò chuỗi đánh dấu trong thư mục dữ liệu WebView (storage_path), %LOCALAPPDATA% và %TEMP%.
Chạy 2 chế độ: no-store (đúng thiết kế) và mặc định (đối chứng)."""
import http.server, json, os, sys, threading, time, uuid

def make_pdf(marker):
    content = f"BT /F1 24 Tf 72 720 Td ({marker}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length " + str(len(content)).encode() + b" >>\nstream\n" + content + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = b"%PDF-1.4\n"; offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out)); out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    x = len(out)
    out += f"xref\n0 {len(objs)+1}\n0000000000 65535 f \n".encode()
    for o in offs: out += f"{o:010d} 00000 n \n".encode()
    out += f"trailer << /Size {len(objs)+1} /Root 1 0 R >>\nstartxref\n{x}\n%%EOF".encode()
    return out

def scan(dirs, marker):
    m = marker.encode(); m16 = marker.encode("utf-16-le"); hits = []
    for d in dirs:
        if not d or not os.path.isdir(d): continue
        for dp, dn, fn in os.walk(d):
            for f in fn:
                p = os.path.join(dp, f)
                try:
                    if os.path.getsize(p) > 50 << 20: continue
                    b = open(p, "rb").read()
                    if m in b or m16 in b: hits.append(p)
                except Exception:
                    pass
    return hits

def run(mode, base):
    import webview
    marker = "QLVBMARK" + uuid.uuid4().hex
    pdf = make_pdf(marker)
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = pdf if self.path.startswith("/doc.pdf") else b"<html><body><iframe src='/doc.pdf' style='width:100%;height:95vh'></iframe></body></html>"
            self.send_response(200)
            self.send_header("Content-Type", "application/pdf" if self.path.startswith("/doc.pdf") else "text/html")
            if mode == "no-store": self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
        def log_message(self, *a): pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    storage = os.path.join(base, "wv_" + mode)
    w = webview.create_window("qlvb", f"http://127.0.0.1:{srv.server_port}/")
    def closer():
        time.sleep(8); w.destroy()
    webview.start(closer, private_mode=False, storage_path=storage)
    srv.shutdown(); time.sleep(2)
    dirs = [storage, os.environ.get("TEMP"), os.environ.get("LOCALAPPDATA")]
    return {"marker_found_in": scan(dirs, marker), "storage_path": storage}

if __name__ == "__main__":
    mode = sys.argv[1]; base = os.path.abspath(sys.argv[2]); out = sys.argv[3]
    try: r = run(mode, base); r["ok"] = True
    except Exception as e: r = {"ok": False, "error": repr(e)}
    r["mode"] = mode
    json.dump(r, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(json.dumps(r, ensure_ascii=False, indent=1))
