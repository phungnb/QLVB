"""Giao diện web local QLVB. Chỉ nghe 127.0.0.1 (không mở LAN như CTĐ/CTCT)."""
import json, secrets, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .core import Vault, extract_text, suggest

PAGE = """<!doctype html><html lang="vi"><meta charset="utf-8">
<title>QLVB — Quản lý văn bản</title>
<style>body{font-family:system-ui;margin:20px;max-width:1100px}nav button{margin-right:6px}
#drop{border:2px dashed #888;padding:28px;text-align:center;border-radius:10px}
table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccc;padding:6px;text-align:left}
.qua{color:#b00;font-weight:700}input,select{padding:6px;margin:2px}pre{white-space:pre-wrap;background:#f6f6f6;padding:12px}</style>
<h1>QLVB — Quản lý văn bản</h1>
<nav><button onclick="show('nhan')">Nhận văn bản</button><button onclick="show('tim');loadDocs()">Tìm / Kho</button>
<button onclick="show('so');loadSo()">Sổ đi/đến</button><button onclick="show('viec');loadViec()">Việc &amp; hạn</button>
<button onclick="tree()">Tạo cây thư mục chuẩn</button><a href="/api/backup"><button>Sao lưu 1 bấm</button></a></nav>
<section id="nhan"><div id="drop">Thảy cả loạt văn bản (hoặc cả thư mục) vào bể chứa này<br>
<input type="file" id="f" multiple> <input type="file" id="fd" webkitdirectory></div>
<p><button id="luuall" onclick="luuTatCa()" disabled>Lưu tất cả tệp sẵn sàng</button>
<button id="undo" onclick="hoanTac()" hidden>Hoàn tác đợt vừa lưu</button>
<span id="tomtat"></span></p><div id="duyet"></div></section>
<section id="tim" hidden><input id="q" placeholder="Tìm không dấu, vd: bao cao cong tac dang" size="50">
<button onclick="loadDocs()">Tìm</button><div id="docs"></div><pre id="preview"></pre></section>
<section id="so" hidden><select id="chieu"><option value="den">Đến</option><option value="di">Đi</option></select>
<input id="s_so" placeholder="Số hiệu"><input id="s_trich" placeholder="Trích yếu" size="40">
<input id="s_doi" placeholder="Nơi gửi/nhận"><input id="s_han" type="date">
<button onclick="addSo()">Ghi sổ</button><div id="sotbl"></div></section>
<section id="viec" hidden><div id="viectbl"></div></section>
<script>
const $=id=>document.getElementById(id);
function show(id){['nhan','tim','so','viec'].forEach(x=>$(x).hidden=x!=id)}
async function api(u,o){const r=await fetch(u,o);return r.json()}
let pendings=[],dotVuaLuu=null;
async function upload(file){const r=await fetch('/api/upload',{method:'POST',
 headers:{'X-Filename':encodeURIComponent(file.name)},body:await file.arrayBuffer()});
 const s=await r.json();pendings.push(s.pending);
 const tr=document.createElement('tr');
 tr.innerHTML=`<td>${file.name}</td><td>${s.loai}</td><td>${s.so_hieu||''}</td>
 <td>${s.nganh} › ${s.cap} › ${s.loai}<br><small>${s.ly_do}</small></td>
 <td>${s.han||''}</td><td>${s.ten_goi_y}</td>`;
 let tbl=$('bangbe');
 if(!tbl){$('duyet').innerHTML='<table id="bangbe"><tr><th>File gốc</th><th>Loại</th><th>Số hiệu</th><th>Thư mục đích (ngành › cấp › loại)</th><th>Hạn</th><th>Tên mới</th></tr></table>';tbl=$('bangbe')}
 tbl.append(tr);$('luuall').disabled=false;
 $('tomtat').textContent=`Đang chờ duyệt: ${pendings.length} tệp`}
async function luuTatCa(){const k=await api('/api/batch-approve',{method:'POST',
 body:JSON.stringify({pendings})});dotVuaLuu=k.dot;pendings=[];
 $('luuall').disabled=true;$('undo').hidden=false;
 $('tomtat').textContent=`Đã lưu ${k.da_luu}/${k.tong} tệp, tự loại ${k.bi_loai} tệp trùng; đã tự vào sổ đến`;
 $('duyet').innerHTML='<table><tr><th>File gốc</th><th>Kết quả</th><th>Nơi lưu</th></tr>'+
  k.chi_tiet.map(c=>`<tr><td>${c.ten_goc}</td><td>${c.da_luu?'Đã lưu':c.trang_thai}</td><td>${c.duong_dan||''}</td></tr>`).join('')+'</table>'}
async function hoanTac(){const k=await api('/api/undo-batch',{method:'POST',
 body:JSON.stringify({dot:dotVuaLuu})});$('undo').hidden=true;
 $('tomtat').textContent=k.ok?`Đã hoàn tác ${k.da_hoan_tac} tệp của đợt vừa lưu`:'Không hoàn tác được'}
$('drop').ondragover=e=>e.preventDefault();
$('drop').ondrop=e=>{e.preventDefault();[...e.dataTransfer.files].forEach(upload)};
$('f').onchange=e=>[...e.target.files].forEach(upload);
$('fd').onchange=e=>[...e.target.files].forEach(upload);
async function loadDocs(){const rows=await api('/api/search?q='+encodeURIComponent($('q').value));
 $('docs').innerHTML='<table><tr><th>Tên</th><th>Loại</th><th>Số</th><th>Ngày</th><th>Hạn</th></tr>'+
 rows.map(r=>`<tr><td><a href="#" onclick="preview(${r.id});return false">${r.ten}</a></td>
 <td>${r.loai}</td><td>${r.so_hieu}</td><td>${r.ngay}</td><td>${r.han||''}</td></tr>`).join('')+'</table>'}
async function preview(id){const d=await api('/api/doc?id='+id);
 $('preview').textContent=d.ten+'\\n\\n'+(d.noi_dung||'(không trích được chữ)')}
async function loadSo(){const rows=await api('/api/register');
 $('sotbl').innerHTML='<table><tr><th>Chiều</th><th>Số sổ</th><th>Ngày</th><th>Số hiệu</th><th>Trích yếu</th><th>Đối tác</th><th>Hạn</th></tr>'+
 rows.map(r=>`<tr><td>${r.chieu=='den'?'Đến':'Đi'}</td><td>${r.so}</td><td>${r.ngay}</td>
 <td>${r.so_hieu}</td><td>${r.trich_yeu}</td><td>${r.doi_tac}</td><td>${r.han||''}</td></tr>`).join('')+'</table>'}
async function addSo(){await api('/api/register',{method:'POST',body:JSON.stringify({
 chieu:$('chieu').value,so_hieu:$('s_so').value,trich_yeu:$('s_trich').value,
 doi_tac:$('s_doi').value,han:$('s_han').value})});loadSo()}
async function loadViec(){const t=await api('/api/tasks');
 const blk=(ten,rows,cls)=>`<h3 class="${cls}">${ten} (${rows.length})</h3>`+
  rows.map(r=>`<p>${r.han} — ${r.tieu_de}</p>`).join('');
 $('viectbl').innerHTML=blk('Quá hạn',t.qua_han,'qua')+blk('Hôm nay',t.hom_nay,'')+blk('Sắp tới',t.sap_toi,'')}
async function tree(){const r=await api('/api/tree',{method:'POST'});alert('Đã tạo:\\n'+r.join('\\n'))}
</script></html>"""


def make_handler(vault: Vault):
    pending, lock = {}, threading.Lock()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send_json(self, obj, code=200):
            body = json.dumps(obj, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def body(self):
            return self.rfile.read(int(self.headers.get("Content-Length") or 0))

        def do_GET(self):
            u = urlparse(self.path)
            q = parse_qs(u.query)
            if u.path == "/":
                body = PAGE.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif u.path == "/api/search":
                self.send_json(vault.search(q.get("q", [""])[0]))
            elif u.path == "/api/doc":
                self.send_json(vault.preview(int(q["id"][0])) or {}, )
            elif u.path == "/api/batch-approve":
                req = json.loads(self.body() or b"{}")
                items = []
                with lock:
                    for tok in req.get("pendings", []):
                        item = pending.pop(tok, None)
                        if item:
                            items.append(item)
                self.send_json(vault.ingest_batch(items, req.get("chieu", "den")))
            elif u.path == "/api/undo-batch":
                req = json.loads(self.body() or b"{}")
                self.send_json(vault.undo_batch(req.get("dot")))
            elif u.path == "/api/register":
                self.send_json(vault.register(q.get("chieu", [None])[0]))
            elif u.path == "/api/tasks":
                self.send_json(vault.tasks())
            elif u.path == "/api/backup":
                p = vault.backup()
                data = p.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", f'attachment; filename="{p.name}"')
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            else:
                self.send_json({"loi": "khong co"}, 404)

        def do_POST(self):
            u = urlparse(self.path)
            if u.path == "/api/upload":
                from urllib.parse import unquote
                name = unquote(self.headers.get("X-Filename", "van-ban.txt"))
                data = self.body()
                token = secrets.token_hex(8)
                with lock:
                    pending[token] = (name, data)
                self.send_json({"pending": token,
                                **suggest(name, extract_text(name, data))})
            elif u.path == "/api/approve":
                req = json.loads(self.body() or b"{}")
                with lock:
                    item = pending.pop(req.get("pending"), None)
                if not item:
                    return self.send_json({"loi": "het phien duyet"}, 400)
                self.send_json(vault.ingest(item[0], item[1], req.get("fields")))
            elif u.path == "/api/batch-approve":
                req = json.loads(self.body() or b"{}")
                items = []
                with lock:
                    for tok in req.get("pendings", []):
                        item = pending.pop(tok, None)
                        if item:
                            items.append(item)
                self.send_json(vault.ingest_batch(items, req.get("chieu", "den")))
            elif u.path == "/api/undo-batch":
                req = json.loads(self.body() or b"{}")
                self.send_json(vault.undo_batch(req.get("dot")))
            elif u.path == "/api/register":
                req = json.loads(self.body() or b"{}")
                self.send_json(vault.add_register(
                    req.get("chieu", "den"), req.get("so_hieu", ""),
                    req.get("trich_yeu", ""), req.get("doi_tac", ""),
                    han=req.get("han", "")))
            elif u.path == "/api/tree":
                self.send_json(vault.create_tree())
            elif u.path == "/api/done":
                req = json.loads(self.body() or b"{}")
                vault.mark_done(int(req["id"]))
                self.send_json({"ok": True})
            else:
                self.send_json({"loi": "khong co"}, 404)

    return H


def serve(root="kho-qlvb", port=8765):
    vault = Vault(root)
    vault.create_tree()
    print(f"QLVB chạy tại http://127.0.0.1:{port} (kho: {Path(root).resolve()})")
    ThreadingHTTPServer(("127.0.0.1", port), make_handler(vault)).serve_forever()
