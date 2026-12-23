"""Trạng thái tổng quát cho giao diện (hỏi định kỳ) và tiến độ tác vụ."""
import os

from fastapi import APIRouter, Depends, HTTPException

from ...constants import FLOWS, RELATIONS, RULE_KINDS, VALIDITY
from ..context import AppContext, get_ctx

router = APIRouter(prefix="/api")


@router.get("/state")
def state(ctx: AppContext = Depends(get_ctx)):
    store = ctx.store
    with store.lock:
        last = (store.q1("SELECT value FROM meta WHERE key='last_reconcile'") or {}).get("value")
    return {"stats": store.stats(), "folders": store.list_folders(), "tags": store.list_tags(),
            "rules": store.list_rules(), "pool_id": store.pool_id, "jobs": ctx.jobs.active(), "root": store.root,
            "ocr_engine": bool(ctx.ocr and ctx.ocr.exe),
            "enums": {"validity": VALIDITY, "flow": FLOWS, "relations": RELATIONS, "rule_kinds": RULE_KINDS},
            "inbox": {"path": os.path.join(store.root, "inbox"), "stats": getattr(ctx.inbox, "last", None)},
            "last_reconcile": last}


@router.get("/jobs/{jid}")
def job(jid: str, ctx: AppContext = Depends(get_ctx)):
    j = ctx.jobs.get(jid)
    if not j:
        raise HTTPException(404)
    return j
