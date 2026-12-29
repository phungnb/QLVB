"use strict";
// QLVB - giao diện 3 cột. Không thư viện ngoài.
const TOKEN = new URLSearchParams(location.hash.slice(1)).get("t") || sessionStorage.getItem("qlvb_t") || "";
if (TOKEN) { sessionStorage.setItem("qlvb_t", TOKEN); history.replaceState(null, "", location.pathname); }
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const isNative = () => !!(window.pywebview && window.pywebview.api);

async function api(path, opt = {}) {
  const init = { method: opt.method || "GET", headers: { "X-QLVB-Token": TOKEN } };
  if (opt.body !== undefined) {
    if (opt.body instanceof FormData) init.body = opt.body;
    else { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opt.body); }
  }
  const r = await fetch("/api" + path, init);
  let data = null;
  try { data = await r.json(); } catch (e) { /* trống */ }
  if (r.status === 401) throw new Error("Phiên làm việc không hợp lệ. Hãy đóng và mở lại phần mềm.");
  if (!r.ok) throw new Error((data && (data.error || (typeof data.detail === "string" && data.detail))) || `Lỗi ${r.status}`);
  return data;
}
const post = (p, body) => api(p, { method: "POST", body: body ?? {} });

function toast(msg, err = false) {
  const t = $("#toast"); t.textContent = msg; t.className = "toast" + (err ? " err" : ""); t.hidden = false;
  clearTimeout(toast._t); toast._t = setTimeout(() => (t.hidden = true), err ? 6000 : 3000);
}
async function guard(fn) { try { return await fn(); } catch (e) { toast(e.message, true); } }
const fmtDate = (d) => (d && d.length === 10 ? `${d.slice(8, 10)}/${d.slice(5, 7)}/${d.slice(0, 4)}` : d || "");
function parseDate(s) {
  // Người dùng gõ: 5/3/2026, 05-03-26, 5.3.2026, 05032026 hoặc 2026-03-05. Năm 2 chữ số hiểu là 20xx.
  s = (s || "").trim(); if (!s) return "";
  let d, mo, y, m = s.match(/^(\d{1,2})\s*[\/.\-]\s*(\d{1,2})\s*[\/.\-]\s*(\d{2}|\d{4})$/);
  if (m) [, d, mo, y] = m;
  else if ((m = s.match(/^(\d{4})-(\d{1,2})-(\d{1,2})$/))) [, y, mo, d] = m;
  else if ((m = s.match(/^(\d{2})(\d{2})(\d{4})$/))) [, d, mo, y] = m;
  else throw new Error("Ngày phải có dạng ngày/tháng/năm, ví dụ 05/03/2026");
  if (y.length === 2) y = "20" + y;
  const dt = new Date(Date.UTC(+y, +mo - 1, +d));
  if (dt.getUTCFullYear() !== +y || dt.getUTCMonth() !== +mo - 1 || dt.getUTCDate() !== +d || +y < 1900 || +y > 2100)
    throw new Error(`Ngày ${s} không có thật`);
  return `${y}-${String(mo).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}
const fileState = (r) => {
  if (r.file_state === "MISSING") return ["Mất tệp", true];
  if (r.file_state === "MODIFIED_EXT") return ["Sửa ngoài ứng dụng", true];
  if (r.ocr_status === "RUNNING") return [`Đang OCR ${r.ocr_progress || ""}`, false];
  if (r.ocr_status === "PENDING") return ["Chờ OCR", false];
  if (r.ocr_status === "FAILED") return ["OCR lỗi", true];
  if (r.ocr_status === "NO_ENGINE") return ["Chưa có OCR", false];
  if (r.is_external) return ["Ngoài kho", false];
  return [(r.ext || "").replace(".", "").toUpperCase(), false];
};

// ------------------------------------------------------------------ trạng thái
const S = {
  state: null, view: { kind: "all", folder_id: null, trash: false, unclassified: false, tag: null },
  q: "", sort: "new", rows: [], total: 0, sel: new Set(), cur: null, expanded: new Set(JSON.parse(localStorage.getItem("qlvb_exp") || "[]")),
  offset: 0, jobs: new Set(),
};

async function loadState() {
  const st = await api("/state");
  S.state = st;
  $("#poolBadge").textContent = st.stats.pool;
  $("#poolBadge").style.visibility = st.stats.pool ? "visible" : "hidden";
  $("#trashBadge").textContent = st.stats.trash;
  $("#reconBadge").textContent = st.stats.reconcile;
  $("#expBadge").textContent = st.stats.expiring || 0;
  const tasks = st.stats.tasks || {};
  $("#dueOverdueBadge").textContent = tasks.overdue || 0;
  $("#dueTodayBadge").textContent = tasks.today || 0;
  $("#dueWeekBadge").textContent = tasks.week || 0;
  $("#navExp").hidden = !st.stats.expiring && S.view.kind !== "expiring";
  $("#navRecon").hidden = !st.stats.reconcile;
  const b = $("#banner");
  if (st.stats.location_warning) { b.textContent = st.stats.location_warning; b.hidden = false; } else b.hidden = true;
  const o = st.stats.ocr_running;
  $("#ocrStatus").textContent = !st.ocr_engine && st.stats.ocr_pending ? "Chưa cài OCR: tệp scan chưa tìm được theo nội dung"
    : st.stats.ocr_pending ? `OCR nền: ${st.stats.ocr_pending} tệp chờ${o ? ` · đang chạy trang ${o.ocr_progress || "…"}` : ""}` : "";
  renderTree(); renderTags(); fillSelects(); refreshUndo();
  for (const [id, k] of [["#dlType", "doc_type"], ["#dlIssuer", "issuer"], ["#dlSigner", "signer"]])
    if ($(id)) $(id).innerHTML = ((st.common || {})[k] || []).map((v) => `<option value="${esc(v)}">`).join("");
  const dlA = $("#dlAssignee"); if (dlA) dlA.innerHTML = ((st.common || {}).assignee || []).map((v) => `<option value="${esc(v)}">`).join("");
  // tác vụ nền xong thì tải lại danh sách
  for (const j of st.jobs) {
    if (S.jobs.has(j.id) && j.status !== "RUNNING") { S.jobs.delete(j.id); onJobDone(j); }
  }
}

async function refreshUndo() {
  try {
    const r = await api("/undo"), b = $("#btnUndo");
    b.disabled = !r.undo;
    b.title = r.undo ? `Hoàn tác: ${r.undo.description} (Ctrl+Z)` : "Chưa có thao tác nào để hoàn tác";
  } catch { /* hỏi lại ở lượt tải trạng thái sau */ }
}
async function doUndo() {
  const r = await post("/undo");
  toast(`Đã hoàn tác: ${r.description}`);
  S.sel.clear();
  await loadState(); await loadRows();
  if (S.cur) showDetail(S.cur).catch(() => {});
}

function onJobDone(j) {
  if (j.status === "FAILED") return toast(`Lỗi: ${j.error}`, true);
  if (j.kind === "import") {
    const r = j.result;
    toast(`Đã nạp ${r.ADDED} tệp${r.DUPLICATE ? `, bỏ qua ${r.DUPLICATE} tệp trùng` : ""}${r.JUNK ? `, ${r.JUNK} tệp rác` : ""}${r.ERROR ? `, ${r.ERROR} lỗi` : ""}`, r.ERROR > 0);
    loadRows();
  } else if (j.kind === "backup") {
    toast(`Đã sao lưu ${j.result.files} tệp vào ${j.result.path}`);
  } else if (j.kind === "reconcile") {
    const s = j.result.summary, n = Object.values(s).reduce((a, b) => a + b, 0);
    toast(n ? `Đối soát xong: ${Object.entries(s).map(([k, v]) => `${RECON_LABEL[k] || k} ${v}`).join(", ")}` : "Đối soát xong: kho và đĩa khớp nhau");
    loadRows();
  }
}

function folderMap() { const m = new Map(); (S.state?.folders || []).forEach((f) => m.set(f.id, f)); return m; }

function renderTree() {
  const fs = S.state.folders.filter((f) => !f.is_pool);
  const kids = new Map();
  fs.forEach((f) => { const k = f.parent_id || 0; if (!kids.has(k)) kids.set(k, []); kids.get(k).push(f); });
  const out = [];
  const walk = (pid, depth) => {
    for (const f of kids.get(pid) || []) {
      const has = kids.has(f.id), open = S.expanded.has(f.id);
      const active = S.view.kind === "folder" && S.view.folder_id === f.id;
      out.push(`<div class="tree-row${active ? " active" : ""}" style="padding-left:${depth * 14}px" data-id="${f.id}">
        <button class="tw" data-tw="${f.id}" aria-label="${open ? "Thu gọn" : "Mở rộng"}" ${has ? "" : "disabled style='visibility:hidden'"}>${open ? "▾" : "▸"}</button>
        <button class="nm" data-open="${f.id}" title="${esc(f.name)}">${esc(f.name)}</button>
        <span class="n">${f.n || ""}</span>
        <button class="act" data-fmenu="${f.id}" aria-label="Thao tác thư mục">⋯</button></div>`);
      if (has && open) walk(f.id, depth + 1);
    }
  };
  walk(0, 0);
  $("#tree").innerHTML = out.join("") || `<div class="muted" style="padding:4px 8px">Chưa có thư mục</div>`;
  $("#navPool").classList.toggle("active", S.view.kind === "pool");
  $("#navTrash").classList.toggle("active", S.view.kind === "trash");
  $("#navExp").classList.toggle("active", S.view.kind === "expiring");
  $("#navDueOverdue").classList.toggle("active", S.view.kind === "due" && S.view.due === "overdue");
  $("#navDueToday").classList.toggle("active", S.view.kind === "due" && S.view.due === "today");
  $("#navDueWeek").classList.toggle("active", S.view.kind === "due" && S.view.due === "week");
}

function renderTags() {
  $("#tags").innerHTML = (S.state.tags || []).filter((t) => t.n).map((t) =>
    `<button class="tag${S.view.tag === t.name ? " on" : ""}" data-tag="${esc(t.name)}">#${esc(t.name)} <span class="muted">${t.n}</span></button>`).join("")
    || `<span class="muted" style="font-size:12px">Chưa có nhãn</span>`;
}

function folderOptions(includePool = false) {
  const fs = S.state.folders; const m = folderMap();
  const depth = (f) => { let d = 0; while (f.parent_id) { f = m.get(f.parent_id); d++; } return d; };
  const kids = new Map(); fs.forEach((f) => { const k = f.parent_id || 0; if (!kids.has(k)) kids.set(k, []); kids.get(k).push(f); });
  const out = [];
  const walk = (pid) => (kids.get(pid) || []).forEach((f) => {
    if (!f.is_pool || includePool) out.push(`<option value="${f.id}">${"  ".repeat(depth(f))}${esc(f.name)}</option>`);
    walk(f.id);
  });
  walk(0);
  return out.join("");
}

function fillSelects() {
  const E = S.state.enums;
  const opts = (o) => Object.entries(o).map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
  for (const [id, head, en] of [["#fValidity", "Mọi hiệu lực", E.validity], ["#fFlow", "Đến/Đi/Nội bộ", E.flow],
                                ["#bValidity", "Đặt hiệu lực…", E.validity], ["#bFlow", "Đặt Đến/Đi…", E.flow],
                                ["#fSecrecy", "Mọi độ mật", E.secrecy]]) {
    const el = $(id), v = el.value; el.innerHTML = `<option value="">${head}</option>` + opts(en); el.value = v;
  }
  const bs = $("#bSecrecy"), bv = bs.value;
  bs.innerHTML = `<option value="">Đặt độ mật…</option><option value="__inherit__">Kế thừa từ thư mục</option>` + opts(E.secrecy);
  bs.value = bv;
  const bm = $("#bMove"), v = bm.value;
  bm.innerHTML = `<option value="">Chuyển vào thư mục…</option>` + folderOptions(true); bm.value = v;
}

// ------------------------------------------------------------------ danh sách
function viewTitle() {
  const v = S.view;
  if (v.kind === "pool") return "Bể chứa";
  if (v.kind === "trash") return "Thùng rác";
  if (v.kind === "folder") return folderMap().get(v.folder_id)?.name || "Thư mục";
  if (v.kind === "tag") return "#" + v.tag;
  if (v.kind === "expiring") return "Sắp hết hiệu lực trong 30 ngày";
  if (v.kind === "due") return { overdue: "Việc quá hạn", today: "Việc đến hạn hôm nay", week: "Việc đến hạn trong 7 ngày tới" }[v.due] || "Việc cần xử lý";
  return S.q ? "Kết quả tìm trong toàn kho" : "Tất cả văn bản";
}

const ADV = [["date_from", "#fFrom"], ["date_to", "#fTo"], ["doc_type", "#fType"], ["issuer", "#fIssuer"], ["signer", "#fSigner"], ["ext", "#fExt"], ["secrecy", "#fSecrecy"]];
const advActive = () => ADV.some(([, id]) => $(id).value.trim());

// tham số tìm/lọc hiện tại, dùng chung cho danh sách và cho "Xuất kết quả"
function queryParams() {
  const v = S.view, p = { q: S.q };
  if (v.kind === "folder") p.folder_id = v.folder_id;
  if (v.kind === "pool") p.folder_id = S.state.pool_id;
  if (v.kind === "trash") p.trash = true;
  if (v.kind === "expiring") p.expiring = 30;
  if (v.kind === "due") p.due = v.due;
  if (v.tag) p.tag = v.tag;
  for (const [k, id] of [["validity", "#fValidity"], ["flow", "#fFlow"], ["year", "#fYear"], ...ADV]) {
    let val = $(id).value.trim();
    if (!val) continue;
    if (k === "date_from" || k === "date_to") { try { val = parseDate(val); } catch { /* để máy chủ báo lỗi bằng lời */ } }
    p[k] = val;
  }
  return p;
}

function renderChips(r) {
  const el = $("#chips");
  const chips = (r.filters || []).filter((f) => f.key !== "tag" || !S.view.tag).map((f) => {
    let v = f.value; if (/^\d{4}-\d{2}-\d{2}$/.test(v)) v = fmtDate(v);
    return `<span class="chip">${esc(f.label)}: ${esc(v)}</span>`;
  });
  if (r.text && (r.filters || []).length) chips.unshift(`<span class="chip">Từ khóa: ${esc(r.text)}</span>`);
  chips.push(...(r.query_errors || []).map((e) => `<span class="chip err">${esc(e)}</span>`));
  const show = !!(S.q || advActive());
  el.hidden = !show;
  if (show) el.innerHTML = chips.join("") + `<span class="grow"></span>` +
    (r.total ? `<button id="btnExportHits" class="link">Xuất ${r.total.toLocaleString("vi-VN")} kết quả ra Excel</button>` : "");
}

async function loadRows(append = false) {
  const p = new URLSearchParams({ ...queryParams(), sort: S.sort, offset: append ? S.offset : 0, limit: 200 });
  const r = await api("/docs?" + p);
  S.text = r.text || "";
  renderChips(r);
  S.rows = append ? S.rows.concat(r.rows) : r.rows;
  S.total = r.total; S.offset = S.rows.length;
  if (!append) S.sel = new Set([...S.sel].filter((id) => S.rows.some((x) => x.id === id)));
  $("#title").textContent = viewTitle();
  let c = `${r.total.toLocaleString("vi-VN")} văn bản`;
  if (S.q) c += ` · ${r.ms} ms · xếp theo ${r.sort_used === "rel" ? "mức liên quan" : "ngày mới nhất"}`;
  if (r.relevance_disabled) c += " (quá nhiều kết quả để xếp theo liên quan, hãy thêm từ khóa)";
  $("#count").textContent = c;
  renderRows();
}

function duePill(r) {
  if (!r.due_date) return "";
  if (r.task_status === "DA_XONG") return ` <span class="pill v-CON_HIEU_LUC">Đã xong · hạn ${fmtDate(r.due_date)}</span>`;
  const today = new Date(); const t = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  const cls = r.due_date < t ? "pill due-over" : r.due_date === t ? "pill due-today" : "pill";
  const label = r.due_date < t ? `Quá hạn ${fmtDate(r.due_date)}` : `Hạn ${fmtDate(r.due_date)}`;
  return ` <span class="${cls}">${label}${r.assignee ? " · " + esc(r.assignee) : ""}</span>`;
}

function renderRows() {
  const E = S.state.enums;
  const tb = $("#rows");
  tb.innerHTML = S.rows.map((r) => {
    const [st, warn] = fileState(r);
    const snip = r.snippet ? `<span class="snip">${r.snippet_page ? `<span class="pg">Tr. ${r.snippet_page}</span>` : ""}${esc(r.snippet).replace(/\[\[/g, "<b>").replace(/\]\]/g, "</b>")}</span>` : "";
    return `<tr data-id="${r.id}" class="${S.sel.has(r.id) ? "sel" : ""}${S.cur === r.id ? " cur" : ""}${snip ? " has-snip" : ""}">
      <td class="c-chk"><input type="checkbox" data-chk="${r.id}" ${S.sel.has(r.id) ? "checked" : ""} aria-label="Chọn ${esc(r.stt)}"></td>
      <td class="muted">${esc(r.stt)}</td>
      <td class="ed" data-f="doc_number" style="font-weight:600">${esc(r.doc_number)}</td>
      <td class="ed" data-f="doc_date">${esc(fmtDate(r.doc_date))}</td>
      <td class="ed" data-f="summary" title="${esc(r.summary)}">${esc(r.summary)}${duePill(r)}${snip}</td>
      <td class="ed" data-f="doc_type">${esc(r.doc_type)}</td>
      <td class="ed" data-f="validity"><span class="pill v-${r.validity}" ${r.expiry_date ? `title="Hết hiệu lực ngày ${fmtDate(r.expiry_date)}"` : ""}>${r.expiry_date && r.validity === "CON_HIEU_LUC" ? `Đến ${fmtDate(r.expiry_date).slice(0, 5)}` : esc(E.validity[r.validity] || r.validity)}</span></td>
      <td class="c-st"><div class="st-cell"><span class="${warn ? "st-warn" : "muted"}" title="${esc(st)}">${esc(st)}</span>${r.file_id && r.file_state !== "MISSING" ? ` <button class="open-btn" data-open="${r.file_id}" data-page="${r.snippet_page || ""}" title="Mở bằng phần mềm có sẵn trên máy${r.snippet_page ? ", tới trang " + r.snippet_page : ""}">Mở</button>` : ""}</div></td></tr>`;
  }).join("");
  const emptyMsg = S.view.kind === "pool" ? "Bể chứa trống. Kéo-thả tệp vào đây hoặc bấm “+ Nạp tệp”."
    : S.q ? "Không tìm thấy văn bản phù hợp." : S.view.kind === "trash" ? "Thùng rác trống." : "Chưa có văn bản. Kéo-thả tệp vào đây hoặc bấm “+ Nạp tệp”.";
  $("#empty").hidden = S.rows.length > 0; $("#empty").textContent = emptyMsg;
  $("#more").hidden = S.rows.length >= S.total;
  $("#chkAll").checked = S.rows.length > 0 && S.rows.every((r) => S.sel.has(r.id));
  renderBatch();
}

function renderBatch() {
  const n = S.sel.size, trash = S.view.kind === "trash";
  $("#batch").hidden = n === 0;
  $("#batchN").textContent = `Đã chọn ${n}`;
  for (const id of ["#bMove", "#bNewFolder", "#bValidity", "#bFlow", "#bSecrecy", "#bType", "#bTag", "#bTrash", "#bDone"]) $(id).hidden = trash;
  $("#bRestore").hidden = !trash; $("#bPurge").hidden = !trash;
}

// ------------------------------------------------------------------ sửa trực tiếp trong bảng
const EDIT_ORDER = ["doc_number", "doc_date", "summary", "doc_type", "validity"];
function startEdit(td) {
  if (S.view.kind === "trash" || td.classList.contains("editing")) return;
  const tr = td.closest("tr"), id = +tr.dataset.id, f = td.dataset.f;
  const row = S.rows.find((r) => r.id === id);
  let input;
  if (f === "validity") {
    input = document.createElement("select");
    input.innerHTML = Object.entries(S.state.enums.validity).map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
    input.value = row.validity;
  } else {
    input = document.createElement("input");
    input.value = f === "doc_date" ? fmtDate(row[f]) : row[f] || "";
    if (f === "doc_date") input.placeholder = "dd/mm/yyyy";
  }
  td.classList.add("editing"); td.textContent = ""; td.appendChild(input); input.focus();
  if (input.select) input.select();
  let done = false;
  const finish = async (save, move) => {
    if (done) return; done = true;
    if (save) {
      let val = input.value.trim();
      try {
        if (f === "doc_date") val = parseDate(val);
        if (val !== (row[f] || "")) {
          await api("/docs", { method: "PATCH", body: { ids: [id], fields: { [f]: val } } });
          row[f] = val;
          if (S.cur === id) showDetail(id);
        }
      } catch (e) { toast(e.message, true); }
    }
    renderRows();
    if (move) {
      const [dr, dc] = move;
      const ri = S.rows.findIndex((r) => r.id === id) + dr;
      let ci = EDIT_ORDER.indexOf(f) + dc, r2 = ri;
      if (ci >= EDIT_ORDER.length) { ci = 0; r2++; } if (ci < 0) { ci = EDIT_ORDER.length - 1; r2--; }
      const next = $(`#rows tr[data-id="${S.rows[r2]?.id}"] td[data-f="${EDIT_ORDER[ci]}"]`);
      if (next) { selectCur(S.rows[r2].id); startEdit(next); }
    }
  };
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); finish(true, [1, 0]); }
    else if (e.key === "Tab") { e.preventDefault(); finish(true, [0, e.shiftKey ? -1 : 1]); }
    else if (e.key === "Escape") { e.preventDefault(); finish(false); }
  });
  input.addEventListener("blur", () => finish(true));
  if (f === "validity") input.addEventListener("change", () => finish(true));
}

// ------------------------------------------------------------------ vị trí từ khóa trong tệp
// bỏ dấu giữ nguyên độ dài (giống vnnorm.fold phía máy chủ) để vị trí khớp trên chữ gốc
const foldVN = (s) => s.normalize("NFC").replace(/[đĐ]/g, "d").split("").map((c) => {
  const b = c.normalize("NFD")[0]; return b.toLowerCase().length === 1 ? b.toLowerCase() : c;
}).join("");

function termRegex(terms) {
  const esc2 = (t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const parts = [...new Set(terms)].filter(Boolean).sort((a, b) => b.length - a.length).map((t) => t.split(/\s+/).map(esc2).join("\\s+"));
  return parts.length ? new RegExp("(?<![a-z0-9])(?:" + parts.join("|") + ")", "g") : null;
}

function markText(el, text, terms) {
  const rx = termRegex(terms); if (!rx) return;
  const src = text.normalize("NFC"), folded = foldVN(src);
  let html = "", last = 0, m, n = 0;
  while ((m = rx.exec(folded)) && n < 2000) {
    html += esc(src.slice(last, m.index)) + `<mark>${esc(src.slice(m.index, m.index + m[0].length))}</mark>`;
    last = m.index + m[0].length; n++;
  }
  if (!n) return;
  el.innerHTML = html + esc(src.slice(last));
}

function renderHits(h, f, raw) {
  S.curHits = { ...h, docId: f.document_id };
  const sec = $("#hitsSec"); if (!sec) return;
  if (!h.total) { sec.innerHTML = `<h3>Vị trí có từ khóa</h3><div class="muted">Từ khóa nằm ở thông tin văn bản (số, trích yếu, nhãn…), không có trong nội dung tệp.</div>`; return; }
  const more = h.total > h.hits.length ? ` (hiện ${h.hits.length} vị trí đầu)` : "";
  sec.innerHTML = `<h3>Từ khóa xuất hiện ${h.total} lần${more}</h3>${h.paged ? `<div class="muted" style="font-size:12px">Bấm một dòng để mở tệp đúng trang đó bằng phần mềm có sẵn trên máy.</div>` : ""}<div class="hits">` + h.hits.map((x, i) =>
    `<button data-hit="${i}" ${x.page ? `data-page="${x.page}"` : ""}>${x.page ? `<b style="background:none">Trang ${x.page}:</b> ` : ""}${esc(x.text).replace(/\[\[/g, "<b>").replace(/\]\]/g, "</b>")}</button>`).join("") + `</div>` +
    (f.ext === ".pdf" && !h.paged ? `<div class="muted" style="font-size:12px">Tệp scan nạp trước bản này chưa có số trang. Bấm “Chạy lại OCR” để có.</div>` : "");
  sec.querySelectorAll("[data-hit]").forEach((b) => b.onclick = () => {
    sec.querySelectorAll(".on").forEach((x) => x.classList.remove("on")); b.classList.add("on");
    const ifr = $("#detail .preview iframe");
    if (b.dataset.page) guard(() => openExternal(f.id, b.dataset.page, h.terms[0] || ""));
    if (ifr && b.dataset.page) { ifr.src = `${raw}&p=${b.dataset.page}#page=${b.dataset.page}&toolbar=1&view=FitH&search=${encodeURIComponent(h.terms[0] || "")}`; return; }
    const marks = $$("#pvText mark"), mk = marks[+b.dataset.hit];
    if (mk) { marks.forEach((x) => x.classList.remove("on")); mk.classList.add("on"); mk.scrollIntoView({ block: "center" }); }
  });
}

const SYNTAX = `<h2>Mẹo tìm nhanh</h2><div class="body">
  <p>Gõ thẳng vào ô tìm kiếm, kết hợp được với từ khóa thường. Gõ có dấu hay không dấu đều được.</p>
  <table class="syntax">
    <tr><td><code>"hợp đồng lao động"</code></td><td>Tìm đúng cụm từ, các chữ đứng liền nhau</td></tr>
    <tr><td><code>loai:"quyết định"</code></td><td>Loại văn bản có chứa “quyết định”</td></tr>
    <tr><td><code>so:125</code></td><td>Số, ký hiệu có chứa 125</td></tr>
    <tr><td><code>noigui:"sở tài chính"</code></td><td>Nơi gửi/nhận</td></tr>
    <tr><td><code>ky:"nguyễn văn a"</code></td><td>Người ký</td></tr>
    <tr><td><code>tu:01/2024 den:06/2024</code></td><td>Ngày văn bản từ 01/01/2024 đến 30/06/2024 (gõ 15/03/2024, 03/2024 hoặc 2024)</td></tr>
    <tr><td><code>nam:2024</code></td><td>Năm của ngày văn bản</td></tr>
    <tr><td><code>duoi:pdf</code></td><td>Dạng tệp: pdf, word, excel, anh</td></tr>
    <tr><td><code>nhan:gấp</code></td><td>Có nhãn #gấp</td></tr>
    <tr><td><code>mat:mat</code> <code>mat:"tối mật"</code> <code>mat:noi-bo</code></td><td>Độ mật: Không mật, Nội bộ, Mật, Tối mật (gõ không dấu được)</td></tr>
    <tr><td><code>han:qua-han</code></td><td>Hạn xử lý: han:qua-han, han:hom-nay, han:7-ngay, han:da-xong, han:15/01/2027</td></tr>
  </table>
  <p>Ví dụ: <code>thanh lý loai:"hợp đồng" tu:2023 duoi:pdf</code></p>
  <p class="muted">Bấm vào một văn bản trong kết quả: ô “Vị trí có từ khóa” liệt kê từng chỗ xuất hiện. Với PDF, bấm để nhảy tới đúng trang.</p>
</div><div class="actions"><button id="sxClose" class="primary">Đóng</button></div>`;

async function exportHits() {
  const r = await post("/export/search", queryParams());
  toast(`Đã xuất ${r.rows.toLocaleString("vi-VN")} văn bản ra ${r.path}` + (r.total > r.rows ? ` (giới hạn ${r.rows.toLocaleString("vi-VN")} dòng)` : ""));
  await post("/reveal_path", { path: r.path }).catch(() => {});
}

// mở bằng phần mềm có sẵn trên máy (trình duyệt, Adobe, Foxit, Word...); PDF thì tới đúng trang nếu phần mềm hỗ trợ
async function openExternal(fileId, page = null, term = "") {
  const r = await post(`/files/${fileId}/open`, page ? { page: +page, term } : {});
  if (page && !r.page) toast(`Đã mở tệp${r.app ? " bằng " + r.app : ""}. Phần mềm này không tự nhảy trang: hãy tới trang ${page}.`);
  else toast(page ? `Đã mở tệp ở trang ${page}${r.app ? " (" + r.app + ")" : ""}` : "Đã mở tệp");
}
const firstTerm = () => (S.curHits && S.curHits.terms[0]) || S.text || "";

// ------------------------------------------------------------------ chi tiết
function selectCur(id) {
  S.cur = id;
  $$("#rows tr").forEach((tr) => tr.classList.toggle("cur", +tr.dataset.id === id));
  showDetail(id);
}

async function showDetail(id) {
  const d = await api("/docs/" + id).catch((e) => { toast(e.message, true); return null; });
  if (!d || S.cur !== id) return;
  const E = S.state.enums, f = d.files.find((x) => x.id === d.current_file_id) || d.files[0];
  const raw = f ? `/api/files/${f.id}/raw?t=${encodeURIComponent(TOKEN)}` : "";
  let prev = `<div class="muted">Không có tệp</div>`;
  if (f && f.state === "MISSING") prev = `<div class="muted">Tệp không còn trên đĩa</div>`;
  else if (f && f.ext === ".pdf") prev = `<iframe src="${raw}#toolbar=1&view=FitH" title="Xem trước"></iframe>`;
  else if (f && [".png", ".jpg", ".jpeg", ".gif", ".bmp"].includes(f.ext)) prev = `<img src="${raw}" alt="Xem trước">`;
  else if (f) prev = `<pre id="pvText">Đang tải nội dung…</pre>`;
  const sel = (name, en, v) => `<select data-k="${name}">${Object.entries(en).map(([k, t]) => `<option value="${k}" ${k === v ? "selected" : ""}>${t}</option>`).join("")}</select>`;
  const inp = (name, v, ph = "") => `<input data-k="${name}" value="${esc(v)}" placeholder="${ph}">`;
  const trash = !!d.is_deleted;
  $("#detail").innerHTML = `
    <div class="d-head"><div class="ttl">${esc(d.doc_number || d.stt)}</div>
      ${f ? `<button data-a="open" class="primary" title="Mở bằng phần mềm có sẵn trên máy: trình duyệt, Adobe, Word...">Mở tệp</button><button data-a="reveal" title="Hiện trong thư mục">Thư mục</button>` : ""}</div>
    ${d.folder_id === S.state.pool_id && !trash ? `<div class="sec" id="sugg" style="background:var(--warn-bg)"></div>` : ""}
    <div class="preview">${prev}</div>
    ${S.text && f ? `<div class="sec" id="hitsSec"><h3>Vị trí có từ khóa</h3><div class="muted">Đang tìm…</div></div>` : ""}
    <div class="form" id="dForm">
      <label>STT</label><div>${esc(d.stt)} <span class="muted">· ${esc(d.folder.name)}</span></div>
      <label>Số, ký hiệu</label><div>${inp("doc_number", d.doc_number, "125/QĐ-CTY")}
        ${(d.same_number || []).length ? `<div class="warn-line" id="sameNum">Số này đã dùng cho: ${d.same_number.map((o) => `<button class="link" data-goto="${o.id}">${esc(o.stt)}</button>`).join(", ")}</div>` : ""}</div>
      <label>Ngày VB</label>${inp("doc_date", fmtDate(d.doc_date), "dd/mm/yyyy")}
      <label>Loại VB</label>${inp("doc_type", d.doc_type, "Quyết định")}
      <label>Đến/Đi</label>${sel("flow", E.flow, d.flow)}
      <label>Trích yếu</label><textarea data-k="summary" rows="2">${esc(d.summary)}</textarea>
      <label>Nơi gửi/nhận</label>${inp("issuer", d.issuer)}
      <label>Người ký</label>${inp("signer", d.signer)}
      ${d.flow === "DEN" ? `<label>Số đến</label>${inp("received_no", d.received_no)}<label>Ngày đến</label>${inp("received_date", fmtDate(d.received_date), "dd/mm/yyyy")}` : ""}
      ${d.flow === "DI" ? `<label>Số đi</label>${inp("sent_no", d.sent_no)}` : ""}
      <label>Hiệu lực</label>${sel("validity", E.validity, d.validity)}
      <label>Có hiệu lực từ</label>${inp("effective_date", fmtDate(d.effective_date), "dd/mm/yyyy")}
      <label>Hết hiệu lực</label><div>${inp("expiry_date", fmtDate(d.expiry_date), "dd/mm/yyyy (trống = không thời hạn)")}
        <div class="muted" style="font-size:12px">Qua ngày này, văn bản tự chuyển sang “Hết hiệu lực”.</div></div>
      <label>Độ mật</label><div><select data-k="secrecy">
        <option value="" ${!d.secrecy ? "selected" : ""}>Kế thừa từ thư mục (hiện: ${esc(E.secrecy[d.effective_secrecy] || d.effective_secrecy)})</option>
        ${Object.entries(E.secrecy).map(([k, t]) => `<option value="${k}" ${k === d.secrecy ? "selected" : ""}>${t}</option>`).join("")}</select>
        <div class="muted" style="font-size:12px">Đây là nhãn phân loại, không phải bảo vệ tệp — tệp vẫn mở được bằng Explorer.</div></div>
      <label>Hạn xử lý</label><div>${inp("due_date", fmtDate(d.due_date), "dd/mm/yyyy (trống = không hạn)")}
        <div class="muted" style="font-size:12px">Máy tự gợi ý từ nội dung khi nạp (ví dụ “trước ngày 15/01/2027”), sửa tay được.</div></div>
      <label>Trạng thái</label>${sel("task_status", E.task_status || { CHUA_XU_LY: "Chưa xử lý", DA_XONG: "Đã xong" }, d.task_status || "CHUA_XU_LY")}
      <label>Người xử lý</label><div><input data-k="assignee" list="dlAssignee" value="${esc(d.assignee || "")}" placeholder="Tên người phụ trách (tùy chọn)"><datalist id="dlAssignee"></datalist></div>
      ${!trash && d.task_status !== "DA_XONG" ? `<label></label><div><button data-a="done" class="primary">Đánh dấu xong</button></div>` : ""}
      <label>Ghi chú</label><textarea data-k="notes" rows="2">${esc(d.notes)}</textarea>
    </div>
    <div class="sec"><h3>Nhãn</h3><div class="row">${d.tags.map((t) => `<span class="tag">#${esc(t.name)} <button class="link" data-untag="${esc(t.name)}" aria-label="Bỏ nhãn" style="height:auto;padding:0">×</button></span>`).join("")}
      <button class="link" data-a="tag">+ Thêm nhãn</button></div></div>
    <div class="sec"><h3>Quan hệ văn bản</h3>
      ${d.relations.map((r) => `<div class="list-row"><span class="pill">${r.dir === "out" ? esc(E.relations[r.kind]) : esc(E.relations[r.kind]) + " bởi"}</span>
        <button class="link grow" data-goto="${r.doc_id}" style="text-align:left">${esc(r.doc_number || r.stt)} · ${esc(r.summary)}</button>
        <button class="link" data-unrel="${r.id}" aria-label="Bỏ quan hệ">×</button></div>`).join("") || `<div class="muted">Chưa có</div>`}
      <button class="link" data-a="rel" style="padding:0">+ Thêm quan hệ (thay thế, sửa đổi…)</button></div>
    <div class="sec"><h3>Phiên bản tệp</h3>
      ${d.files.map((x) => `<div class="list-row"><span class="pill">v${x.version_no}</span><span class="grow" title="${esc(x.rel_path || x.ext_path)}">${esc(x.orig_name)}</span>
        ${x.id === d.current_file_id ? `<span class="muted">hiện hành</span>` : `<button class="link" data-cur="${x.id}">Dùng bản này</button>`}</div>`).join("")}
      <div class="row"><button class="link" data-a="ver" style="padding:0">+ Thêm phiên bản mới</button>
      ${f && [".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp"].includes(f.ext) ? `<button class="link" data-a="ocr" style="padding:0">Chạy lại OCR</button>` : ""}</div></div>
    <div class="sec"><h3>Lịch sử</h3>${d.history.slice(0, 8).map((h) => `<div class="muted" style="font-size:12px">${esc(h.created_at)} · ${esc(HIST[h.action] || h.action)}</div>`).join("")}</div>
    ${trash ? `<div class="sec"><button data-a="restore">Khôi phục từ thùng rác</button></div>` : ""}`;
  if ($("#sugg")) api(`/docs/${id}/suggest`).then((r) => {
    const el = $("#sugg"); if (!el) return;
    const list = r.suggestions || r;
    if (!list.length) { el.remove(); return; }
    el.innerHTML = `<h3>Gợi ý thư mục</h3><div class="muted" style="font-size:12px">Dựa trên văn bản tương tự đã xếp trước đây. Chỉ gợi ý, bạn quyết định.</div>` +
      list.map((x) => `<div class="list-row"><span class="grow">${esc(x.name)} <span class="muted">· giống ${Math.round(x.score * 100)}%</span></span><button class="link" data-sugg="${x.folder_id}">Chuyển vào</button></div>`).join("");
  }).catch(() => {});
  const hitsP = S.text && f ? api(`/docs/${id}/hits?` + new URLSearchParams({ q: S.q })).catch(() => null) : Promise.resolve(null);
  if (f && $("#pvText")) api(`/files/${f.id}/text`).then(async (t) => {
    const el = $("#pvText"); if (!el) return;
    el.textContent = t.text || "(Không trích được chữ. Bấm “Mở tệp” để xem bằng phần mềm có sẵn trên máy.)";
    const h = await hitsP; if (h && h.terms.length && $("#pvText") === el) markText(el, t.text || "", h.terms);
  });
  hitsP.then((h) => { if (h && S.cur === id) renderHits(h, f, raw); });
  // sửa trong form: lưu khi rời ô
  $$("#dForm [data-k]").forEach((el) => {
    const save = async () => {
      let v = el.value.trim(); const k = el.dataset.k;
      try {
        if (["doc_date", "received_date", "effective_date", "expiry_date", "due_date"].includes(k)) v = parseDate(v);
        if (v === (d[k] || "")) return;
        await api("/docs", { method: "PATCH", body: { ids: [id], fields: { [k]: v } } });
        d[k] = v; const row = S.rows.find((r) => r.id === id); if (row && k in row) { row[k] = v; renderRows(); }
        if (k === "flow" || k === "expiry_date" || k === "doc_number" || k === "secrecy") { showDetail(id); if (k === "expiry_date") { loadRows(); loadState(); } }
        if (k === "due_date" || k === "task_status" || k === "assignee") { loadRows(); loadState(); if (k === "task_status") showDetail(id); }
      } catch (e) { toast(e.message, true); if (k === "received_no" || k === "sent_no") showDetail(id); }
    };
    el.addEventListener(el.tagName === "SELECT" ? "change" : "blur", save);
  });
  $("#detail").onclick = (e) => guard(async () => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.a === "open") {
      const pg = (S.curHits && S.curHits.docId === id && (S.curHits.hits.find((x) => x.page) || {}).page) || null;
      await openExternal(f.id, f.ext === ".pdf" ? pg : null, firstTerm());
    }
    else if (b.dataset.a === "reveal") await post(`/files/${f.id}/reveal`);
    else if (b.dataset.a === "tag") { const t = await promptText("Thêm nhãn", "Tên nhãn (ví dụ DuAnA)"); if (t) { await post("/docs/tags", { ids: [id], add: [t] }); showDetail(id); loadState(); } }
    else if (b.dataset.untag) { await post("/docs/tags", { ids: [id], remove: [b.dataset.untag] }); showDetail(id); loadState(); }
    else if (b.dataset.a === "rel") relationDialog(d);
    else if (b.dataset.unrel) { await api("/relations/" + b.dataset.unrel, { method: "DELETE" }); showDetail(id); }
    else if (b.dataset.sugg) { await moveDialog([id], +b.dataset.sugg); }
    else if (b.dataset.goto) { await gotoDoc(+b.dataset.goto); }
    else if (b.dataset.cur) { await post(`/docs/${id}/current/${b.dataset.cur}`); showDetail(id); }
    else if (b.dataset.a === "ver") {
      const p = isNative() ? (await window.pywebview.api.pick_files())[0] : await promptText("Thêm phiên bản", "Đường dẫn đầy đủ tới tệp");
      if (p) { await post(`/docs/${id}/version`, { path: p }); toast("Đã thêm phiên bản mới"); showDetail(id); loadRows(); }
    }
    else if (b.dataset.a === "ocr") { await post(`/files/${f.id}/ocr`); toast("Đã xếp vào hàng đợi OCR"); }
    else if (b.dataset.a === "restore") { await post("/docs/restore", { ids: [id] }); toast("Đã khôi phục"); loadRows(); loadState(); }
    else if (b.dataset.a === "done") { await post("/docs/done", { ids: [id] }); toast("Đã đánh dấu xong"); showDetail(id); loadRows(); loadState(); }
  });
}

async function gotoDoc(id) {
  S.view = { kind: "all" }; S.q = ""; $("#q").value = "";
  await loadRows();
  if (!S.rows.some((r) => r.id === id)) { const d = await api("/docs/" + id); S.q = d.stt; $("#q").value = d.stt; await loadRows(); }
  selectCur(id);
}

const HIST = { IMPORT: "Nạp vào kho", UPDATE: "Sửa thông tin", MOVE: "Chuyển thư mục", TRASH: "Xóa vào thùng rác", RESTORE: "Khôi phục",
  TAGS: "Đổi nhãn", ADD_VERSION: "Thêm phiên bản", SET_VERSION: "Đổi bản hiện hành", RELATION_ADD: "Thêm quan hệ",
  MODIFIED_EXTERNALLY: "Tệp bị sửa ngoài ứng dụng", RELINKED: "Tự nối lại tệp đổi tên", OPEN_EXTERNAL: "Mở bằng ứng dụng ngoài",
  RELINK_MANUAL: "Nối tệp thủ công", RELINK_PICK: "Trỏ lại tệp",
  POOL_SAVE_ALL: "Lưu cả đợt bể chứa tự phân loại", POOL_UNDO: "Hoàn tác đợt bể chứa (vào thùng rác)",
  POOL_SETTINGS: "Sửa từ khóa phân loại bể chứa", SECRECY_CHANGE: "Đổi độ mật", TASK_DONE: "Đánh dấu đã xong" };
const RECON_LABEL = { MODIFIED: "sửa ngoài ứng dụng", RELINKED: "tự nối lại", MISSING: "mất tệp", SUGGEST_LINK: "cần xác nhận", DUPLICATE: "bản sao trùng", NEW: "tệp lạ" };

// ------------------------------------------------------------------ hộp thoại
function modal(html) {
  $("#modalBody").innerHTML = html; $("#modal").hidden = false;
  const first = $("#modalBody input, #modalBody select, #modalBody textarea, #modalBody button.primary"); if (first) first.focus();
  return $("#modalBody");
}
function closeModal() { $("#modal").hidden = true; $("#modalBody").innerHTML = ""; }
function promptText(title, label, value = "") {
  return new Promise((res) => {
    const m = modal(`<h2>${esc(title)}</h2><div class="body"><label>${esc(label)}<br><input id="pt" style="width:100%" value="${esc(value)}"></label></div>
      <div class="actions"><button id="pc">Hủy</button><button id="po" class="primary">Đồng ý</button></div>`);
    const ok = () => { const v = $("#pt").value.trim(); closeModal(); res(v || null); };
    $("#po", m).onclick = ok; $("#pc", m).onclick = () => { closeModal(); res(null); };
    $("#pt", m).onkeydown = (e) => { if (e.key === "Enter") ok(); if (e.key === "Escape") { closeModal(); res(null); } };
    $("#pt", m).focus(); $("#pt", m).select();
  });
}
function confirmBox(title, text, okLabel = "Đồng ý", danger = false) {
  return new Promise((res) => {
    const m = modal(`<h2>${esc(title)}</h2><div class="body">${esc(text)}</div>
      <div class="actions"><button id="pc">Hủy</button><button id="po" class="primary" ${danger ? 'style="background:#8A1C1C;border-color:#8A1C1C"' : ""}>${esc(okLabel)}</button></div>`);
    $("#po", m).onclick = () => { closeModal(); res(true); }; $("#pc", m).onclick = () => { closeModal(); res(false); };
  });
}

async function pickFolderPath() {
  if (isNative()) return await window.pywebview.api.pick_folder();
  return await promptText("Chọn thư mục", "Đường dẫn thư mục (ví dụ D:\\HoSo\\2019-2025)");
}

async function scanDialog() {
  const m = modal(`<h2>Quét ổ đĩa — xem trước trước khi nạp</h2><div class="body">
    <div class="row"><label style="width:90px" class="muted">Thư mục quét</label><input id="sp" style="flex:1" placeholder="D:\\HoSo"><button id="spb">Chọn…</button></div>
    <div class="row"><span class="muted" style="width:90px">Cách nạp</span>
      <label><input type="radio" name="sm" value="COPY" checked> Sao chép vào kho</label>
      <label><input type="radio" name="sm" value="MOVE"> Di chuyển vào kho</label>
      <label><input type="radio" name="sm" value="LINK"> Chỉ lập chỉ mục tại chỗ</label></div>
    <div id="sres" class="muted">Bấm “Xem trước” để đếm tệp. Chưa có gì được ghi vào kho ở bước này.</div></div>
    <div class="actions"><button id="sc">Đóng</button><button id="sv">Xem trước</button><button id="sg" class="primary" disabled>Nạp</button></div>`);
  let plan = null;
  $("#spb", m).onclick = async () => { const p = await pickFolderPath(); if (p) $("#sp").value = p; };
  $("#sc", m).onclick = closeModal;
  $("#sv", m).onclick = () => guard(async () => {
    const path = $("#sp").value.trim(); if (!path) return toast("Hãy chọn thư mục", true);
    $("#sres").innerHTML = `Đang quét và kiểm tra trùng… <div class="progress"><i style="width:30%"></i></div>`;
    const job = await post("/scan/plan", { path, mode: m.querySelector("[name=sm]:checked").value });
    const r = await waitJob(job.id); plan = r;
    const c = r.counts, ocr = r.items.filter((i) => i.result === "ADD" && i.maybe_ocr).length;
    const label = { ADD: ["Nạp", ""], DUP_IN_VAULT: ["Đã có trong kho", "muted"], DUP_IN_SCAN: ["Trùng trong đợt quét", "muted"], ERROR: ["Lỗi đọc", "st-warn"] };
    $("#sres").innerHTML = `<div class="stats">
      <div class="stat ok"><b>${c.add.toLocaleString("vi-VN")}</b>Tệp hợp lệ sẽ nạp</div>
      <div class="stat"><b>${c.dup.toLocaleString("vi-VN")}</b>Trùng SHA-256, bỏ qua</div>
      <div class="stat"><b>${c.junk.toLocaleString("vi-VN")}</b>Tệp rác (~$, .tmp…)</div>
      <div class="stat ${c.error ? "warn" : ""}"><b>${c.error}</b>Lỗi đọc</div></div>
      <div class="mini-table">${r.items.slice(0, 300).map((i) => `<div><span class="p" title="${esc(i.path)}">${esc(i.path)}</span><span class="${label[i.result][1]}">${label[i.result][0]}${i.stt ? " (" + esc(i.stt) + ")" : ""}</span></div>`).join("")}</div>
      ${ocr ? `<div class="muted">${ocr} tệp PDF/ảnh có thể cần OCR, sẽ chạy nền sau khi nạp.</div>` : ""}`;
    $("#sg").disabled = c.add === 0; $("#sg").textContent = `Nạp ${c.add.toLocaleString("vi-VN")} tệp`;
  });
  $("#sg", m).onclick = () => guard(async () => {
    if (!plan) return;
    const mode = m.querySelector("[name=sm]:checked").value;
    $("#sg").disabled = true;
    const job = await post("/scan/commit", { job_id: plan.job_id, mode });
    const r = await waitJob(job.id, (j) => { $("#sres").innerHTML = `Đang nạp ${j.done}/${j.total}… <div class="progress"><i style="width:${j.total ? (100 * j.done / j.total) : 5}%"></i></div>`; });
    closeModal(); toast(`Đã nạp ${r.added} tệp vào Bể chứa${r.errors.length ? `, ${r.errors.length} lỗi` : ""}`, r.errors.length > 0);
    S.view = { kind: "pool" }; await loadState(); await loadRows();
  });
}

async function waitJob(id, onProgress) {
  for (;;) {
    const j = await api("/jobs/" + id);
    if (j.status === "DONE") return j.result;
    if (j.status === "FAILED") throw new Error(j.error);
    if (onProgress) onProgress(j);
    await new Promise((r) => setTimeout(r, 400));
  }
}

async function reconcileDialog() {
  const ev = await api("/reconcile/events");
  const kindLabel = { SUGGEST_LINK: "Có thể là cùng tệp", MISSING: "Mất tệp", DUPLICATE: "Bản sao trùng", NEW: "Tệp lạ trong kho" };
  const acts = {
    SUGGEST_LINK: [["LINK", "Nối vào văn bản cũ", true], ["NEW_DOC", "Là văn bản mới"]],
    MISSING: [["PICK", "Trỏ lại tệp…"], ["TRASH_DOC", "Chuyển vào thùng rác"]],
    DUPLICATE: [["DELETE_FILE", "Xóa bản sao"], ["IGNORE", "Bỏ qua"]],
    NEW: [["NEW_DOC", "Nạp thành văn bản mới", true], ["IGNORE", "Bỏ qua"]],
  };
  const m = modal(`<h2>Đối soát tệp với kho</h2><div class="body">
    <div class="muted">Lần đối soát gần nhất: ${esc(S.state.last_reconcile || "chưa chạy")}. Tệp sửa bằng Office ngay trong kho được giữ nguyên, gắn nhãn “Sửa ngoài ứng dụng”, không tự tạo phiên bản.</div>
    ${ev.length ? ev.map((e) => `<div class="list-row" style="border-top:1px solid var(--line2);padding:8px 0">
      <span class="pill">${kindLabel[e.kind]}</span>
      <div class="grow" style="white-space:normal"><b>${esc(e.kind === "SUGGEST_LINK" ? `${e.other_path} → ${e.rel_path}` : e.rel_path)}</b>
        ${e.stt ? `<div class="muted">${esc(e.stt)} · ${esc(e.doc_number || "")} ${esc(e.summary || "")}</div>` : ""}</div>
      ${acts[e.kind].map(([a, l, p]) => `<button data-ev="${e.id}" data-act="${a}" data-file="${e.file_id || ""}" class="${p ? "primary" : ""}">${l}</button>`).join("")}</div>`).join("")
      : `<div>Không có gì cần xử lý.</div>`}</div>
    <div class="actions"><button id="rr">Chạy đối soát lại</button><button id="rc" class="primary">Đóng</button></div>`);
  $("#rc", m).onclick = closeModal;
  $("#rr", m).onclick = () => guard(async () => { const j = await post("/reconcile/run"); await waitJob(j.id); await loadState(); reconcileDialog(); });
  m.onclick = (e) => guard(async () => {
    const b = e.target.closest("button[data-ev]"); if (!b) return;
    if (b.dataset.act === "PICK") {
      const p = isNative() ? (await window.pywebview.api.pick_files())[0] : await promptText("Trỏ lại tệp", "Đường dẫn đầy đủ tới tệp");
      if (!p) return;
      await post("/reconcile/relink", { file_id: +b.dataset.file, path: p });
    } else await post("/reconcile/resolve", { id: +b.dataset.ev, action: b.dataset.act });
    await loadState(); loadRows(); reconcileDialog();
  });
}

async function relationDialog(d) {
  const E = S.state.enums;
  const m = modal(`<h2>Thêm quan hệ cho ${esc(d.doc_number || d.stt)}</h2><div class="body">
    <div class="row"><span>Văn bản này</span><select id="rk">${Object.entries(E.relations).map(([k, v]) => `<option value="${k}">${v.toLowerCase()}</option>`).join("")}</select><span>văn bản:</span></div>
    <input id="rq" placeholder="Gõ số ký hiệu hoặc trích yếu để tìm" style="width:100%">
    <div id="rlist" class="mini-table"></div>
    <div class="muted">“Thay thế” sẽ tự đặt văn bản kia là Bị thay thế; “Bãi bỏ” đặt là Hết hiệu lực.</div></div>
    <div class="actions"><button id="rc">Đóng</button></div>`);
  $("#rc", m).onclick = closeModal;
  let t;
  $("#rq", m).oninput = () => { clearTimeout(t); t = setTimeout(async () => {
    const r = await api("/docs?" + new URLSearchParams({ q: $("#rq").value, limit: 20 }));
    $("#rlist").innerHTML = r.rows.filter((x) => x.id !== d.id).map((x) => `<div><span class="p">${esc(x.doc_number || x.stt)} · ${esc(x.summary)}</span><button data-pick="${x.id}">Chọn</button></div>`).join("") || `<div class="muted">Không có</div>`;
  }, 250); };
  $("#rlist", m).onclick = (e) => guard(async () => {
    const b = e.target.closest("[data-pick]"); if (!b) return;
    await post("/relations", { from_doc: d.id, to_doc: +b.dataset.pick, kind: $("#rk").value });
    closeModal(); toast("Đã thêm quan hệ"); showDetail(d.id); loadRows();
  });
}

const POOL_GROUPS = [["nganh", "Ngành"], ["cap_gui", "Cấp gửi"], ["loai", "Loại văn bản"]];
const poolSettingsText = (rows) => (rows || []).map((r) => `${r.name}: ${r.keywords.join(", ")}`).join("\n");
function parsePoolSettingsText(text) {
  return text.split("\n").map((line) => line.trim()).filter(Boolean).map((line) => {
    const i = line.indexOf(":");
    if (i < 0) throw new Error(`Dòng “${line}” thiếu dấu hai chấm. Mẫu: Đảng ủy: chi bộ, đảng viên`);
    return { name: line.slice(0, i).trim(), keywords: line.slice(i + 1).split(",").map((x) => x.trim()).filter(Boolean) };
  });
}

async function poolDialog() {
  await loadState();
  const settings = await api("/pool/settings");
  const m = modal(`<h2>Bể chứa tự phân loại</h2><div class="body">
    <div class="muted">Chọn cả loạt tệp, máy gợi ý ngành, cấp gửi, loại văn bản và thư mục đích kèm lý do.
      Sửa được thư mục từng dòng, tệp trùng tự loại. Chưa lưu gì cho tới khi bấm “Lưu tất cả”.</div>
    <div class="row"><button id="ppick">Chọn tệp…</button>
      <span class="muted">hoặc dán đường dẫn tệp vào ô dưới, mỗi dòng một tệp</span></div>
    <textarea id="ppaths" rows="4" style="width:100%" placeholder="D:\\Tai lieu\\bao cao chi bo.docx"></textarea>
    <div id="pres" class="muted">Bấm “Xem trước phân loại” để máy đọc tên tệp và nội dung rồi gợi ý.</div>
    <details><summary>Sửa từ khóa phân loại</summary>
      <div class="muted" style="font-size:12px">Mỗi dòng một mục theo mẫu <i>Tên: từ khóa 1, từ khóa 2</i>.
        Khớp không phân biệt dấu, ví dụ “chi bo” cũng khớp “chi bộ”.</div>
      ${POOL_GROUPS.map(([k, label]) => `<label>${label}<br>
        <textarea id="pset-${k}" rows="4" style="width:100%">${esc(poolSettingsText(settings[k]))}</textarea></label>`).join("")}
      <div class="row"><button id="psave-set">Lưu từ khóa</button></div>
    </details></div>
    <div class="actions"><button id="pc2">Đóng</button><button id="pundo" disabled>Hoàn tác đợt</button>
      <button id="pplan">Xem trước phân loại</button><button id="psave" class="primary" disabled>Lưu tất cả</button></div>`);
  let plan = null, lastDocIds = [];
  $("#pc2", m).onclick = closeModal;
  $("#ppick", m).onclick = () => guard(async () => {
    if (!isNative()) return toast("Hãy dán đường dẫn tệp vào ô, mỗi dòng một tệp", true);
    const paths = await window.pywebview.api.pick_files();
    if (paths && paths.length) {
      const box = $("#ppaths", m);
      box.value = [box.value.trim(), ...paths].filter(Boolean).join("\n");
    }
  });
  $("#psave-set", m).onclick = () => guard(async () => {
    const body = {};
    for (const [k] of POOL_GROUPS) body[k] = parsePoolSettingsText($(`#pset-${k}`, m).value);
    await api("/pool/settings", { method: "PUT", body });
    toast("Đã lưu từ khóa phân loại. Bấm “Xem trước phân loại” để áp dụng.");
  });
  $("#pplan", m).onclick = () => guard(async () => {
    const paths = $("#ppaths", m).value.split("\n").map((x) => x.trim()).filter(Boolean);
    if (!paths.length) return toast("Hãy chọn hoặc dán đường dẫn tệp trước", true);
    $("#pres", m).innerHTML = "Đang đọc tệp và phân loại…";
    plan = await post("/pool/plan", { paths });
    const c = plan.counts;
    const label = { DUPLICATE: "Trùng, tự loại", ERROR: "Lỗi đọc", JUNK: "Tệp rác, tự bỏ" };
    $("#pres", m).innerHTML = `<div class="stats">
      <div class="stat ok"><b>${c.valid}</b>Tệp hợp lệ</div>
      <div class="stat"><b>${c.duplicate}</b>Tệp trùng, tự loại</div>
      <div class="stat ${c.error ? "warn" : ""}"><b>${c.error}</b>Lỗi</div>
      <div class="stat"><b>${c.junk}</b>Tệp rác</div></div>
      <div class="pool-table">${plan.items.map((it, i) => it.result === "VALID"
        ? `<div class="pool-row"><input type="checkbox" data-pool-chk="${i}" checked aria-label="Lưu tệp ${esc(it.name)}">
            <div class="grow"><b title="${esc(it.path)}">${esc(it.name)}</b>
              <div class="muted">${esc([it.classify.nganh, it.classify.cap_gui, it.classify.loai].filter(Boolean).join(" · ") || "Chưa rõ ngành/cấp/loại")}</div>
              <div class="muted" style="font-size:12px">${esc(it.reason)}</div></div>
            <select data-pool-folder="${i}" aria-label="Thư mục đích của ${esc(it.name)}">${folderOptions(true)}</select></div>`
        : `<div class="pool-row muted"><span></span><div class="grow"><b title="${esc(it.path)}">${esc(it.name || it.path)}</b>
              <div style="font-size:12px">${esc(it.reason)}</div></div><span>${label[it.result] || it.result}</span></div>`).join("")}</div>`;
    plan.items.forEach((it, i) => { const sel = $(`[data-pool-folder="${i}"]`, m); if (sel) sel.value = String(it.folder_id); });
    $("#psave", m).disabled = c.valid === 0;
    $("#psave", m).textContent = c.valid ? `Lưu tất cả (${c.valid} tệp)` : "Lưu tất cả";
  });
  $("#psave", m).onclick = () => guard(async () => {
    if (!plan) return;
    const items = plan.items.map((it, i) => ({ it, i }))
      .filter(({ it, i }) => it.result === "VALID" && $(`[data-pool-chk="${i}"]`, m)?.checked)
      .map(({ it, i }) => ({ path: it.path, folder_id: +$(`[data-pool-folder="${i}"]`, m).value,
                             doc_type: it.classify.loai || "" }));
    if (!items.length) return toast("Chưa tích chọn tệp nào để lưu", true);
    $("#psave", m).disabled = true;
    const r = await post("/pool/save-all", { items });
    lastDocIds = r.doc_ids;
    $("#pundo", m).disabled = !lastDocIds.length;
    toast(`Đã lưu ${r.counts.added} tệp${r.counts.duplicate ? `, bỏ qua ${r.counts.duplicate} tệp trùng` : ""}` +
          `${r.counts.error ? `, ${r.counts.error} lỗi` : ""}. Sai thì bấm “Hoàn tác đợt”.`, r.counts.error > 0);
    await loadState(); loadRows();
  });
  $("#pundo", m).onclick = () => guard(async () => {
    if (!lastDocIds.length) return;
    const r = await post("/pool/undo", { doc_ids: lastDocIds });
    lastDocIds = [];
    $("#pundo", m).disabled = true;
    toast(`Đã hoàn tác: ${r.trashed} văn bản vào Thùng rác (không xóa hẳn tệp, khôi phục được)`);
    await loadState(); loadRows();
  });
}

async function rulesDialog() {
  await loadState();
  const m = modal(`<h2>Quy tắc tự xếp thư mục</h2><div class="body">
    <div class="muted">Văn bản mới vào Bể chứa sẽ được chuyển tự động nếu khớp quy tắc (theo thứ tự). Không khớp thì ở lại Bể chứa.</div>
    <div class="muted" style="font-size:12px">“Có bất kỳ từ nào”/“Có tất cả các từ”: không phân biệt dấu. Muốn khớp cả cụm nhiều tiếng thì ngăn các cụm bằng dấu phẩy (ví dụ: <i>hợp đồng, phụ lục</i>); không có dấu phẩy thì xét từng từ. Regex dùng cho người rành kỹ thuật, ví dụ <i>^\d+/HĐ-</i>.</div>
    <div class="mini-table">${S.state.rules.map((r) => `<div><span class="p">${esc(S.state.enums.rule_kinds[r.kind] || r.kind)} <b>${esc(r.pattern)}</b> → ${esc(r.folder_name)}</span><button data-del="${r.id}">Xóa</button></div>`).join("") || "<div class='muted'>Chưa có quy tắc</div>"}</div>
    <div class="row"><select id="rk">${Object.entries(S.state.enums.rule_kinds).map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select>
      <input id="rp" placeholder="QĐ, HĐ, bản vẽ…" style="width:160px"><span>→</span><select id="rf">${folderOptions()}</select><button id="ra" class="primary">Thêm</button></div></div>
    <div class="actions"><button id="rc">Đóng</button></div>`);
  $("#rc", m).onclick = closeModal;
  $("#ra", m).onclick = () => guard(async () => { await post("/rules", { folder_id: +$("#rf").value, kind: $("#rk").value, pattern: $("#rp").value }); rulesDialog(); });
  m.onclick = (e) => guard(async () => { const b = e.target.closest("[data-del]"); if (b) { await api("/rules/" + b.dataset.del, { method: "DELETE" }); rulesDialog(); } });
}

async function auditDialog() {
  const m = modal(`<h2>Nhật ký thao tác</h2><div class="body">
    <div class="audit-filters">
      <label>Văn bản <input id="auDoc" placeholder="STT (2026-0001) hoặc id" style="width:150px"></label>
      <label>Thao tác <select id="auAction"><option value="">Mọi thao tác</option></select></label>
      <label>Từ ngày <input id="auFrom" placeholder="dd/mm/yyyy" style="width:105px"></label>
      <label>Đến ngày <input id="auTo" placeholder="dd/mm/yyyy" style="width:105px"></label>
      <label>Tìm chữ <input id="auQ" placeholder="gõ không dấu được" style="width:150px"></label>
      <button id="auGo" class="primary">Lọc</button>
    </div>
    <div id="auCount" class="muted"></div>
    <div class="audit-table"><table><thead><tr>
      <th class="c-time">Thời gian</th><th class="c-act">Thao tác</th><th class="c-stt2">STT</th><th>Trích yếu · Chi tiết</th>
    </tr></thead><tbody id="auRows"></tbody></table></div>
    <div class="row"><button id="auMore" hidden>Tải thêm</button></div></div>
    <div class="actions"><button id="auExport">Xuất Excel</button><button id="auClose" class="primary">Đóng</button></div>`);
  let offset = 0, total = 0;
  const filters = () => ({
    document_id: $("#auDoc", m).value.trim() || null,
    action: $("#auAction", m).value,
    date_from: parseDate($("#auFrom", m).value), date_to: parseDate($("#auTo", m).value),
    q: $("#auQ", m).value.trim(),
  });
  const load = async (append = false) => {
    const f = filters();
    const p = new URLSearchParams({ action: f.action, date_from: f.date_from, date_to: f.date_to,
                                    q: f.q, limit: 200, offset: append ? offset : 0 });
    if (f.document_id) p.set("document_id", f.document_id);
    const r = await api("/audit?" + p);
    total = r.total; offset = (append ? offset : 0) + r.rows.length;
    const sel = $("#auAction", m), cur = sel.value;
    sel.innerHTML = `<option value="">Mọi thao tác</option>` +
      r.actions.map((a) => `<option value="${esc(a.action)}">${esc(a.label)} (${a.n})</option>`).join("");
    sel.value = cur;
    const html = r.rows.map((x) => `<tr><td>${esc(x.created_at)}</td><td>${esc(x.action_label)}</td>
      <td>${esc(x.stt || "")}</td><td>${esc(x.summary || "")}${x.detail_text ? `<div class="muted">${esc(x.detail_text)}</div>` : ""}</td></tr>`).join("");
    $("#auRows", m).innerHTML = append ? $("#auRows", m).innerHTML + html
      : html || `<tr><td colspan="4" class="muted">Không có dòng nhật ký nào khớp bộ lọc</td></tr>`;
    $("#auCount", m).textContent = `${total.toLocaleString("vi-VN")} dòng nhật ký` +
      (offset < total ? ` · đang hiện ${offset.toLocaleString("vi-VN")} dòng mới nhất` : "");
    $("#auMore", m).hidden = offset >= total;
  };
  $("#auClose", m).onclick = closeModal;
  $("#auGo", m).onclick = () => guard(() => load());
  $("#auMore", m).onclick = () => guard(() => load(true));
  $("#auQ", m).onkeydown = (e) => { if (e.key === "Enter") guard(() => load()); };
  $("#auExport", m).onclick = () => guard(async () => {
    const r = await post("/audit/export", filters());
    toast(`Đã xuất ${r.rows} dòng nhật ký ra ${r.path}`);
    await post("/reveal_path", { path: r.path }).catch(() => {});
  });
  await load();
}

async function moveDialog(ids, folderId) {
  const doc = S.rows.find((r) => r.id === ids[0]);
  const prefix = ((doc?.doc_number || "").match(/(QĐ|HĐ|BC|TB|CV|TTr|BB|KH|NQ|CT|QD|HD)/i) || [])[0] || "";
  const m = modal(`<h2>Chuyển ${ids.length} văn bản</h2><div class="body">
    <div>Vào thư mục: <b>${esc(folderMap().get(folderId).name)}</b></div>
    <label class="row"><input type="checkbox" id="mr" ${prefix ? "checked" : ""}> Nhớ quy tắc: tệp có số ký hiệu chứa <input id="mp" value="${esc(prefix)}" style="width:90px"> tự vào thư mục này</label>
    <div class="muted">STT đã cấp không đổi khi chuyển thư mục.</div></div>
    <div class="actions"><button id="mc">Hủy</button><button id="mo" class="primary">Chuyển</button></div>`);
  $("#mc", m).onclick = closeModal;
  $("#mo", m).onclick = () => guard(async () => {
    const save_rule = $("#mr").checked && $("#mp").value.trim() ? { kind: "NUMBER_CONTAINS", pattern: $("#mp").value.trim() } : null;
    await post("/docs/move", { ids, folder_id: folderId, save_rule });
    closeModal(); toast(`Đã chuyển ${ids.length} văn bản`); S.sel.clear(); await loadState(); loadRows();
  });
}

async function folderTreeDialog() {
  const t = await api("/folder-template");
  const m = modal(`<h2>Tạo cây thư mục mẫu</h2><div class="body">
    <div class="muted">Mỗi dòng là một đường dẫn thư mục, các cấp ngăn bằng dấu /. Chữ <code>{year}</code> sẽ thay bằng năm ở dưới.
    Chỉ tạo thư mục chưa có; thư mục đã có (kể cả viết không dấu) được bỏ qua nên bấm lại không bị trùng.</div>
    <div class="row"><label>Năm <input id="ty" type="number" min="1900" max="2100" value="${new Date().getFullYear()}" style="width:90px"></label></div>
    <textarea id="tt" rows="9" style="width:100%" aria-label="Mẫu cây thư mục">${esc(t.lines.join("\n"))}</textarea>
    <div id="tres" class="muted"></div></div>
    <div class="actions"><button id="tc">Đóng</button><button id="ts">Lưu mẫu</button><button id="tg" class="primary">Tạo cây</button></div>`);
  $("#tc", m).onclick = closeModal;
  $("#ts", m).onclick = () => guard(async () => {
    const r = await api("/folder-template", { method: "PUT", body: { template: $("#tt").value } });
    $("#tt").value = r.lines.join("\n"); toast("Đã lưu mẫu cây thư mục");
  });
  $("#tg", m).onclick = () => guard(async () => {
    // lưu mẫu đang sửa trước, để cây tạo ra đúng như đang thấy trên màn hình
    const saved = await api("/folder-template", { method: "PUT", body: { template: $("#tt").value } });
    $("#tt").value = saved.lines.join("\n");
    const r = await post("/folders/tree", { year: $("#ty").value.trim() });
    $("#tres").textContent = `Năm ${r.year}: đã tạo ${r.created} thư mục, bỏ qua ${r.skipped} thư mục đã có.`;
    toast(`Đã tạo ${r.created} thư mục, bỏ qua ${r.skipped} thư mục đã có`);
    await loadState();
  });
}

async function folderMenu(fid) {
  const f = folderMap().get(fid);
  const E = S.state.enums;
  const m = modal(`<h2>Thư mục: ${esc(f.name)}</h2><div class="body">
    <button id="fa">Tạo thư mục con</button><button id="fr">Đổi tên</button><button id="fx">Xuất sổ văn bản của thư mục này</button>
    <button id="fd" class="danger">Xóa thư mục (chỉ khi trống)</button>
    <div class="row" style="margin-top:10px"><span>Độ mật của thư mục:</span>
      <select id="fsec"><option value="" ${!f.secrecy ? "selected" : ""}>Kế thừa thư mục cha</option>
      ${Object.entries(E.secrecy).map(([k, t]) => `<option value="${k}" ${k === f.secrecy ? "selected" : ""}>${t}</option>`).join("")}</select>
      <button id="fsecSave">Đặt độ mật</button></div>
    <div class="muted" style="font-size:12px">Văn bản trong thư mục chưa đặt độ mật riêng sẽ theo nhãn này. Đây là nhãn phân loại, không phải bảo vệ tệp — tệp vẫn mở được bằng Explorer.</div>
    </div><div class="actions"><button id="fc">Đóng</button></div>`);
  $("#fsecSave", m).onclick = () => guard(async () => {
    await api(`/folders/${fid}/secrecy`, { method: "PATCH", body: { secrecy: $("#fsec").value } });
    closeModal(); toast("Đã đặt độ mật cho thư mục"); await loadState(); loadRows();
  });
  $("#fc", m).onclick = closeModal;
  $("#fa", m).onclick = () => guard(async () => { closeModal(); const n = await promptText("Thư mục con mới", "Tên thư mục"); if (n) { await post("/folders", { name: n, parent_id: fid }); S.expanded.add(fid); saveExp(); loadState(); } });
  $("#fr", m).onclick = () => guard(async () => { closeModal(); const n = await promptText("Đổi tên thư mục", "Tên mới", f.name); if (n) { await api("/folders/" + fid, { method: "PATCH", body: { name: n } }); loadState(); } });
  $("#fx", m).onclick = () => guard(async () => { closeModal(); await exportRegister(fid); });
  $("#fd", m).onclick = () => guard(async () => { closeModal(); await api("/folders/" + fid, { method: "DELETE" }); if (S.view.folder_id === fid) S.view = { kind: "all" }; await loadState(); loadRows(); });
}
const saveExp = () => localStorage.setItem("qlvb_exp", JSON.stringify([...S.expanded]));

async function restoreDialog() {
  const r = await api("/backups");
  const fmtSize = (n) => (n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.max(1, Math.round(n / 1024)) + " KB");
  const m = modal(`<h2>Khôi phục từ sao lưu</h2><div class="body">
    <div class="muted">Khôi phục ra một thư mục MỚI, không ghi đè kho đang dùng. Phần mềm kiểm tra gói trước;
      gói hỏng sẽ báo rõ tệp nào hỏng và dừng lại.</div>
    <label>Gói sao lưu trong thư mục backups<br>
      <select id="bkSel" style="width:100%">${r.backups.map((b) =>
        `<option value="${esc(b.path)}">${esc(b.name)} · ${esc(b.modified)} · ${fmtSize(b.size)}</option>`).join("")
        || `<option value="">(chưa có gói nào trong ${esc(r.dir)})</option>`}</select></label>
    <label>Hoặc đường dẫn đầy đủ tới gói sao lưu (.zip)<br>
      <input id="bkPath" style="width:100%" value="${esc(r.backups[0]?.path || "")}" placeholder="D:\\QLVB_Data\\backups\\QLVB_backup_....zip"></label>
    <div class="row"><button id="bkVerify">Kiểm tra gói</button><span id="bkResult" class="muted"></span></div>
    <label>Thư mục đích (mới hoặc trống hẳn)<br>
      <input id="bkTarget" style="width:100%" placeholder="D:\\QLVB_khoi_phuc"></label>
    <div id="bkDone" class="muted"></div></div>
    <div class="actions"><button id="bkClose">Đóng</button>
      <button id="bkGo" class="primary" disabled>Khôi phục</button></div>`);
  let verifiedPath = "";
  const reset = () => { verifiedPath = ""; $("#bkGo", m).disabled = true; $("#bkResult", m).textContent = ""; };
  $("#bkSel", m).onchange = (e) => { $("#bkPath", m).value = e.target.value; reset(); };
  $("#bkPath", m).oninput = reset;
  $("#bkClose", m).onclick = closeModal;
  $("#bkVerify", m).onclick = () => guard(async () => {
    const p = $("#bkPath", m).value.trim();
    const v = await post("/backup/verify", { path: p });
    if (v.ok) {
      verifiedPath = p; $("#bkGo", m).disabled = false;
      $("#bkResult", m).textContent = `Gói tốt: ${v.files} tệp khớp mã kiểm tra. Nhập thư mục đích rồi bấm Khôi phục.`;
    } else {
      reset();
      $("#bkResult", m).textContent = `Gói hỏng, các tệp sai mã kiểm tra: ${v.bad.join(", ")}. Không khôi phục được.`;
    }
  });
  $("#bkGo", m).onclick = () => guard(async () => {
    const target = $("#bkTarget", m).value.trim();
    if (!target) { toast("Hãy nhập thư mục đích để khôi phục", true); return; }
    if (!(await confirmBox("Khôi phục từ sao lưu",
      `Khôi phục gói đã kiểm tra ra thư mục ${target}? Kho đang dùng không bị thay đổi.`, "Khôi phục"))) return;
    const res = await post("/backup/restore", { path: verifiedPath, target });
    $("#bkGo", m).disabled = true;
    $("#bkDone", m).textContent = `Đã khôi phục xong ${res.files} tệp vào ${res.target}. ` +
      "Hãy mở thư mục đó để kiểm tra; muốn dùng bản khôi phục thì đóng QLVB và mở từ thư mục đó theo hướng dẫn.";
    toast("Đã khôi phục xong");
  });
}

async function exportRegisterFlow(flow) {
  const label = flow === "DEN" ? "sổ đến" : "sổ đi";
  const y = await promptText(`Xuất ${label}`, "Năm của sổ", String(new Date().getFullYear()));
  if (!y) return;
  if (!/^\d{4}$/.test(y) || +y < 1900 || +y > 2100) { toast("Năm không hợp lệ, hãy nhập 4 chữ số, ví dụ 2026", true); return; }
  const r = await post("/export", { folder_id: null, year: +y, flow });
  toast(`Đã xuất ${label} năm ${y}: ${r.rows} dòng ra ${r.path}`);
  await post("/reveal_path", { path: r.path }).catch(() => {});
}

async function exportRegister(folder_id = null) {
  const y = $("#fYear").value ? +$("#fYear").value : null, flow = $("#fFlow").value || null;
  const r = await post("/export", { folder_id, year: y, flow });
  toast(`Đã xuất ${r.rows} dòng ra ${r.path}`);
  await post("/reveal_path", { path: r.path }).catch(() => {});
}

// ------------------------------------------------------------------ nạp tệp
async function importFiles() {
  if (isNative()) {
    const paths = await window.pywebview.api.pick_files();
    if (paths && paths.length) { const j = await post("/import", { paths, mode: "COPY", folder_id: currentFolderForImport() }); S.jobs.add(j.id); toast(`Đang nạp ${paths.length} tệp…`); }
  } else $("#uploadInput").click();
}
function currentFolderForImport() { return S.view.kind === "folder" ? S.view.folder_id : null; }
async function uploadFiles(files) {
  const fd = new FormData(); [...files].forEach((f) => fd.append("files", f));
  const fid = currentFolderForImport(); if (fid) fd.append("folder_id", fid);
  const j = await api("/upload", { method: "POST", body: fd }); S.jobs.add(j.id); toast(`Đang nạp ${files.length} tệp…`);
}
window.app = { onNativeDrop(n, jobId) { S.jobs.add(jobId); toast(`Đang nạp ${n} mục kéo vào…`); } };

// ------------------------------------------------------------------ sự kiện
function bind() {
  let qt;
  // tìm kiếm luôn trên toàn kho (trừ thùng rác); bấm thư mục sẽ xóa ô tìm
  $("#q").addEventListener("input", () => { clearTimeout(qt); qt = setTimeout(() => {
    S.q = $("#q").value.trim();
    if (S.q && S.view.kind !== "trash" && S.view.kind !== "all") { S.view = { kind: "all" }; renderTree(); renderTags(); }
    loadRows(); }, 250); });
  const clearSearch = () => { if (S.q) { S.q = ""; $("#q").value = ""; } };
  $("#sortNew").onclick = () => { S.sort = "new"; $("#sortNew").classList.add("on"); $("#sortRel").classList.remove("on"); loadRows(); };
  $("#sortRel").onclick = () => { S.sort = "rel"; $("#sortRel").classList.add("on"); $("#sortNew").classList.remove("on"); loadRows(); };
  ["#fValidity", "#fFlow", "#fYear", "#fExt", "#fSecrecy"].forEach((id) => $(id).addEventListener("change", () => loadRows()));
  let at;
  ["#fFrom", "#fTo", "#fType", "#fIssuer", "#fSigner"].forEach((id) => {
    $(id).addEventListener("input", () => { clearTimeout(at); at = setTimeout(() => loadRows(), 350); });
    $(id).addEventListener("keydown", (e) => { if (e.key === "Enter") { clearTimeout(at); loadRows(); } });
  });
  $("#btnFilter").onclick = () => { const a = $("#adv"); a.hidden = !a.hidden; $("#btnFilter").setAttribute("aria-expanded", String(!a.hidden)); if (!a.hidden) $("#fFrom").focus(); };
  $("#btnClearFilter").onclick = () => { ADV.forEach(([, id]) => ($(id).value = "")); loadRows(); };
  $("#btnSyntax").onclick = () => { const m = modal(SYNTAX); $("#sxClose", m).onclick = closeModal; };
  $("#chips").onclick = (e) => { if (e.target.id === "btnExportHits") guard(exportHits); };
  $("#btnUndo").onclick = () => guard(doUndo);
  $("#btnImport").onclick = () => guard(importFiles);
  $("#uploadInput").onchange = (e) => guard(async () => { await uploadFiles(e.target.files); e.target.value = ""; });
  $("#btnScan").onclick = () => guard(scanDialog);
  $("#btnMore").onclick = (e) => { e.stopPropagation(); $("#moreMenu").hidden = !$("#moreMenu").hidden; };
  document.addEventListener("click", () => ($("#moreMenu").hidden = true));
  $("#moreMenu").onclick = (e) => guard(async () => {
    const a = e.target.closest("button")?.dataset.act; $("#moreMenu").hidden = true;
    if (a === "export") await exportRegister(S.view.kind === "folder" ? S.view.folder_id : null);
    if (a === "export-den") await exportRegisterFlow("DEN");
    if (a === "export-di") await exportRegisterFlow("DI");
    if (a === "backup") { const j = await post("/backup"); S.jobs.add(j.id); toast("Đang sao lưu…"); }
    if (a === "restore") await restoreDialog();
    if (a === "reconcile") { const j = await post("/reconcile/run"); await waitJob(j.id); await loadState(); reconcileDialog(); }
    if (a === "pool") await poolDialog();
    if (a === "rules") await rulesDialog();
    if (a === "tree") await folderTreeDialog();
    if (a === "audit") await auditDialog();
    if (a === "inbox") { await post("/inbox/open"); toast("Cài máy scan lưu tệp vào thư mục này, QLVB sẽ tự nạp vào Bể chứa"); }
    if (a === "about") modal(`<h2>QLVB</h2><div class="body"><div>Thư mục dữ liệu: <b>${esc(S.state.root)}</b></div>
      <div>OCR: ${S.state.ocr_engine ? "đã có Tesseract" : "chưa có (tệp scan chưa tìm được theo nội dung)"}</div>
      <div>Thư mục nhận tự động: <b>${esc(S.state.inbox.path)}</b>${S.state.inbox.stats ? ` <span class="muted">(đã nạp ${S.state.inbox.stats.added || 0}, trùng ${S.state.inbox.stats.duplicate || 0}, lỗi ${S.state.inbox.stats.error || 0})</span>` : ""}</div>
      <div class="muted">Sao chép nguyên thư mục ứng dụng sang máy khác là dùng được ngay. Sao lưu tự động mỗi ngày, giữ 7 bản trong thư mục backups.</div></div>
      <div class="actions"><button class="primary" onclick="closeModal()">Đóng</button></div>`);
  });
  $("#navPool").onclick = () => { clearSearch(); S.view = { kind: "pool" }; S.sel.clear(); renderTree(); loadRows(); };
  $("#navExp").onclick = () => { clearSearch(); S.view = { kind: "expiring" }; S.sel.clear(); renderTree(); loadRows(); };
  for (const [id, due] of [["#navDueOverdue", "overdue"], ["#navDueToday", "today"], ["#navDueWeek", "week"]])
    $(id).onclick = () => { clearSearch(); S.view = { kind: "due", due }; S.sel.clear(); renderTree(); loadRows(); };
  $("#navTrash").onclick = () => { clearSearch(); S.view = { kind: "trash" }; S.sel.clear(); renderTree(); loadRows(); };
  $("#navRecon").onclick = () => guard(reconcileDialog);
  $("#btnNewFolder").onclick = () => guard(async () => { const n = await promptText("Thư mục mới", "Tên thư mục"); if (n) { await post("/folders", { name: n }); loadState(); } });
  $(".brand").onclick = () => { S.view = { kind: "all" }; S.sel.clear(); renderTree(); loadRows(); };
  $("#tree").onclick = (e) => {
    const b = e.target.closest("button"); if (!b) return;
    if (b.dataset.tw) { const id = +b.dataset.tw; S.expanded.has(id) ? S.expanded.delete(id) : S.expanded.add(id); saveExp(); renderTree(); }
    else if (b.dataset.open) { clearSearch(); S.view = { kind: "folder", folder_id: +b.dataset.open }; S.sel.clear(); renderTree(); loadRows(); }
    else if (b.dataset.fmenu) guard(() => folderMenu(+b.dataset.fmenu));
  };
  $("#tags").onclick = (e) => { const b = e.target.closest("[data-tag]"); if (!b) return; const t = b.dataset.tag;
    S.view = S.view.tag === t ? { kind: "all" } : { kind: "tag", tag: t }; renderTags(); renderTree(); loadRows(); };
  $("#rows").addEventListener("click", (e) => {
    const ob = e.target.closest("[data-open]");
    if (ob) { guard(() => openExternal(+ob.dataset.open, ob.dataset.page || null, S.text)); return; }
    const chk = e.target.closest("[data-chk]");
    const tr = e.target.closest("tr"); if (!tr) return; const id = +tr.dataset.id;
    if (chk) { chk.checked ? S.sel.add(id) : S.sel.delete(id); tr.classList.toggle("sel", chk.checked); renderBatch(); return; }
    const td = e.target.closest("td.ed");
    if (S.cur !== id) selectCur(id);
    else if (td) startEdit(td);
  });
  $("#rows").addEventListener("dblclick", (e) => {
    const td = e.target.closest("td.ed"); if (td) { startEdit(td); return; }
    // bấm đúp vào ô không sửa được (STT, Tệp) = mở tệp, như bấm đúp trong Explorer
    const tr = e.target.closest("tr[data-id]"), r = tr && S.rows.find((x) => x.id === +tr.dataset.id);
    if (r && r.file_id && !e.target.closest("input,button")) guard(() => openExternal(r.file_id, r.snippet_page, S.text));
  });
  $("#chkAll").onchange = (e) => { S.rows.forEach((r) => (e.target.checked ? S.sel.add(r.id) : S.sel.delete(r.id))); renderRows(); };
  $("#btnMoreRows").onclick = () => loadRows(true);
  // thao tác hàng loạt
  const ids = () => [...S.sel];
  $("#bMove").onchange = (e) => guard(async () => { const fid = +e.target.value; e.target.value = ""; if (fid) await moveDialog(ids(), fid); });
  $("#bNewFolder").onclick = () => guard(async () => { const n = await promptText("Thư mục mới", "Tên thư mục"); if (!n) return; const r = await post("/folders", { name: n }); await loadState(); await moveDialog(ids(), r.id); });
  $("#bValidity").onchange = (e) => guard(async () => { const v = e.target.value; e.target.value = ""; if (v) { await api("/docs", { method: "PATCH", body: { ids: ids(), fields: { validity: v } } }); loadRows(); } });
  $("#bFlow").onchange = (e) => guard(async () => { const v = e.target.value; e.target.value = ""; if (v) { await api("/docs", { method: "PATCH", body: { ids: ids(), fields: { flow: v } } }); loadRows(); } });
  $("#bSecrecy").onchange = (e) => guard(async () => { const v = e.target.value; e.target.value = "";
    if (v) { await api("/docs", { method: "PATCH", body: { ids: ids(), fields: { secrecy: v === "__inherit__" ? "" : v } } });
      toast("Đã đặt độ mật"); loadRows(); } });
  $("#bType").onclick = () => guard(async () => { const v = await promptText("Gán loại văn bản", "Loại (ví dụ Quyết định, Hợp đồng)"); if (v) { await api("/docs", { method: "PATCH", body: { ids: ids(), fields: { doc_type: v } } }); loadRows(); } });
  $("#bDone").onclick = () => guard(async () => { const r = await post("/docs/done", { ids: ids() });
    S.sel.clear(); toast(`Đã đánh dấu xong ${r.done} văn bản`); loadState(); loadRows(); });
  $("#bTag").onclick = () => guard(async () => { const v = await promptText("Gán nhãn", "Tên nhãn"); if (v) { await post("/docs/tags", { ids: ids(), add: [v] }); loadState(); loadRows(); } });
  $("#bTrash").onclick = () => guard(async () => { if (!(await confirmBox("Xóa văn bản", `Chuyển ${S.sel.size} văn bản vào thùng rác? Có thể khôi phục trong 30 ngày.`, "Xóa"))) return;
    await post("/docs/trash", { ids: ids() }); S.sel.clear(); toast("Đã chuyển vào thùng rác"); loadState(); loadRows(); });
  $("#bRestore").onclick = () => guard(async () => { await post("/docs/restore", { ids: ids() }); S.sel.clear(); toast("Đã khôi phục"); loadState(); loadRows(); });
  $("#bPurge").onclick = () => guard(async () => { if (!(await confirmBox("Xóa vĩnh viễn", `Xóa hẳn ${S.sel.size} văn bản và tệp của chúng? Không khôi phục được.`, "Xóa vĩnh viễn", true))) return;
    await post("/docs/purge", { ids: ids() }); S.sel.clear(); loadState(); loadRows(); });
  $("#bClear").onclick = () => { S.sel.clear(); renderRows(); };
  // kéo-thả: trong cửa sổ ứng dụng, Python nhận đường dẫn thật; trong trình duyệt thì tải lên
  const dz = $("#dropzone");
  ["dragenter", "dragover"].forEach((ev) => document.addEventListener(ev, (e) => { e.preventDefault(); dz.classList.add("drag"); }));
  ["dragleave", "drop"].forEach((ev) => document.addEventListener(ev, (e) => { e.preventDefault(); if (ev === "drop" || e.target === document.documentElement) dz.classList.remove("drag"); }));
  document.addEventListener("drop", (e) => { dz.classList.remove("drag"); if (!isNative() && e.dataTransfer?.files?.length) guard(() => uploadFiles(e.dataTransfer.files)); });
  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); $("#q").focus(); }
    if ((e.ctrlKey || e.metaKey) && !e.shiftKey && e.key.toLowerCase() === "z" &&
        !/INPUT|TEXTAREA|SELECT/.test(e.target.tagName) && !e.target.isContentEditable && $("#modal").hidden) {
      e.preventDefault(); if (!$("#btnUndo").disabled) guard(doUndo);
    }
    if (e.key === "Escape" && !$("#modal").hidden) closeModal();
  });
  $("#modal").addEventListener("mousedown", (e) => { if (e.target.id === "modal") closeModal(); });
}

async function boot() {
  if (!TOKEN) { document.body.innerHTML = "<div class='empty'>Thiếu mã phiên. Hãy mở QLVB từ tệp QLVB.exe.</div>"; return; }
  bind();
  await guard(loadState);
  await guard(() => loadRows());
  setInterval(() => loadState().catch(() => {}), 3000);
  setInterval(() => {
    if ($("td.editing") || !$("#modal").hidden) return;  // không vẽ lại khi người dùng đang sửa
    if (S.rows.some((r) => ["PENDING", "RUNNING"].includes(r.ocr_status))) loadRows().catch(() => {});
  }, 6000);
}
boot();
