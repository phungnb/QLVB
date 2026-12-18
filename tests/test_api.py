import os, time
from fastapi.testclient import TestClient
from conftest import make_docx

def client(store):
    from qlvb.api import create_app
    app = create_app(store, "tok")
    app.state.allowed_hosts = {"testserver"}
    return TestClient(app)

def wait(c, jid, H):
    for _ in range(100):
        j = c.get(f"/api/jobs/{jid}", headers=H).json()
        if j["status"] != "RUNNING":
            return j
        time.sleep(0.05)
    raise AssertionError("job treo")

def test_auth_and_host(store):
    c = client(store)
    assert c.get("/api/state").status_code == 401
    assert c.get("/api/state", headers={"X-QLVB-Token": "sai"}).status_code == 401
    assert c.get("/api/state", headers={"X-QLVB-Token": "tok", "Host": "evil.com"}).status_code == 403
    r = c.get("/api/state", headers={"X-QLVB-Token": "tok"})
    assert r.status_code == 200 and r.headers["cache-control"].startswith("no-store")
    assert c.get("/").status_code == 200  # trang tĩnh không cần token

def test_flow(store, src):
    c = client(store); H = {"X-QLVB-Token": "tok"}
    p = src / "qd.docx"; make_docx(p, ["Số: 125/QĐ-CTY", "QUYẾT ĐỊNH", "Về việc điều động cán bộ"])
    j = c.post("/api/import", json={"paths": [str(p)]}, headers=H).json()
    j = wait(c, j["id"], H)
    assert j["result"]["ADDED"] == 1
    st = c.get("/api/state", headers=H).json()
    assert st["stats"]["pool"] == 1
    rows = c.get("/api/docs", params={"q": "dieu dong"}, headers=H).json()
    assert rows["total"] == 1
    did = rows["rows"][0]["id"]; fid = rows["rows"][0]["file_id"]
    r = c.get(f"/api/files/{fid}/raw", params={"t": "tok"})
    assert r.status_code == 200 and "no-store" in r.headers["cache-control"]
    f = c.post("/api/folders", json={"name": "Quyết định"}, headers=H).json()["id"]
    c.post("/api/docs/move", json={"ids": [did], "folder_id": f, "save_rule": {"kind": "NUMBER_CONTAINS", "pattern": "QĐ"}}, headers=H)
    assert c.get("/api/state", headers=H).json()["rules"][0]["pattern"] == "QĐ"
    r = c.patch("/api/docs", json={"ids": [did], "fields": {"doc_date": "sai"}}, headers=H)
    assert r.status_code == 400 and "YYYY" in r.json()["error"]
    assert c.patch("/api/docs", json={"ids": [did], "fields": {"doc_date": "2026-12-15"}}, headers=H).status_code == 200
    d = c.get(f"/api/docs/{did}", headers=H).json()
    assert d["doc_date"] == "2026-12-15" and d["folder"]["name"] == "Quyết định"
    ex = c.post("/api/export", json={}, headers=H).json()
    assert ex["rows"] == 1 and os.path.isfile(ex["path"])
    j = wait(c, c.post("/api/backup", headers=H).json()["id"], H)
    assert j["status"] == "DONE"
    # quét
    d2 = src / "old"; d2.mkdir(); make_docx(d2 / "a.docx", ["BÁO CÁO", "tháng 11"]); (d2 / "~$x.docx").write_bytes(b"x")
    j = wait(c, c.post("/api/scan/plan", json={"path": str(d2)}, headers=H).json()["id"], H)
    plan = j["result"]; assert plan["counts"]["add"] == 1 and plan["counts"]["junk"] == 1
    j = wait(c, c.post("/api/scan/commit", json={"job_id": plan["job_id"]}, headers=H).json()["id"], H)
    assert j["result"]["added"] == 1
    j = wait(c, c.post("/api/reconcile/run", headers=H).json()["id"], H)
    assert j["status"] == "DONE"
