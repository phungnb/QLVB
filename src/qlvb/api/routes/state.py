"""Trạng thái tổng quát cho giao diện (hỏi định kỳ) và tiến độ tác vụ."""
import os

from fastapi import APIRouter, Depends, HTTPException

from ...constants import FLOWS, RELATIONS, RULE_KINDS, SECRECY, TASK_STATUS, VALIDITY
from ..context import AppContext, get_ctx

router = APIRouter(prefix="/api")


_COMMON = {}


def _common_values(store):
    """Gợi ý cho ô lọc: các giá trị đã dùng nhiều nhất. Giao diện hỏi /state định kỳ nên chỉ tính lại khi kho đổi."""
    r = store.q1("SELECT max(updated_at) AS u, count(*) AS n, sum(is_deleted) AS t FROM documents")
    stamp = (r["u"], r["n"], r["t"])
    hit = _COMMON.get(store.root)
    if hit and hit[0] == stamp:
        return hit[1]
    val = {k: [r["v"] for r in store.q(f"""SELECT {k} AS v, count(*) AS n FROM documents
                                          WHERE is_deleted=0 AND {k}!='' GROUP BY {k} ORDER BY n DESC LIMIT 100""")]
           for k in ("doc_type", "issuer", "signer", "assignee")}
    _COMMON[store.root] = (stamp, val)
    return val


@router.get("/state")
def state(ctx: AppContext = Depends(get_ctx)):
    store = ctx.store
    with store.lock:
        last = (store.q1("SELECT value FROM meta WHERE key='last_reconcile'") or {}).get("value")
        common = _common_values(store)
    return {"stats": store.stats(), "folders": store.list_folders(), "tags": store.list_tags(),
            "rules": store.list_rules(), "pool_id": store.pool_id, "jobs": ctx.jobs.active(), "root": store.root,
            "ocr_engine": bool(ctx.ocr and ctx.ocr.exe),
            "enums": {"validity": VALIDITY, "flow": FLOWS, "relations": RELATIONS, "rule_kinds": RULE_KINDS,
                      "secrecy": SECRECY, "task_status": TASK_STATUS},
            "inbox": {"path": os.path.join(store.root, "inbox"), "stats": getattr(ctx.inbox, "last", None)},
            "last_reconcile": last, "common": common}


@router.get("/jobs/{jid}")
def job(jid: str, ctx: AppContext = Depends(get_ctx)):
    j = ctx.jobs.get(jid)
    if not j:
        raise HTTPException(404)
    return j
