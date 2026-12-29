"""Mô hình dữ liệu vào của API (pydantic)."""
from typing import List, Optional, Union

from pydantic import BaseModel


class Ids(BaseModel):
    ids: List[int]


class Patch(BaseModel):
    ids: List[int]
    fields: dict


class MoveReq(BaseModel):
    ids: List[int]
    folder_id: int
    save_rule: Optional[dict] = None


class TagReq(BaseModel):
    ids: List[int]
    add: List[str] = []
    remove: List[str] = []


class RelReq(BaseModel):
    from_doc: int
    to_doc: int
    kind: str


class FolderReq(BaseModel):
    name: str
    parent_id: Optional[int] = None


class FolderTemplateReq(BaseModel):
    template: str = ""
    lines: Optional[List[str]] = None


class FolderTreeReq(BaseModel):
    year: Optional[Union[str, int]] = None


class SecrecyReq(BaseModel):
    secrecy: str = ""


class RuleReq(BaseModel):
    folder_id: int
    kind: str
    pattern: str


class ImportReq(BaseModel):
    paths: List[str]
    mode: str = "COPY"
    folder_id: Optional[int] = None


class ScanReq(BaseModel):
    path: str
    mode: str = "COPY"
    exts: List[str] = []


class CommitReq(BaseModel):
    job_id: int
    mode: Optional[str] = None


class PathReq(BaseModel):
    path: str


class ResolveReq(BaseModel):
    id: int
    action: str


class RelinkReq(BaseModel):
    file_id: int
    path: str


class RestoreReq(BaseModel):
    path: str = ""
    target: str = ""


class ExportReq(BaseModel):
    folder_id: Optional[int] = None
    year: Optional[int] = None
    flow: Optional[str] = None


class SearchExportReq(BaseModel):
    """Cùng tham số với GET /api/docs: xuất đúng những gì đang thấy trong danh sách kết quả."""
    q: str = ""
    folder_id: Optional[int] = None
    validity: str = ""
    flow: str = ""
    year: Optional[int] = None
    tag: str = ""
    trash: bool = False
    unclassified: bool = False
    expiring: Optional[int] = None
    date_from: str = ""
    date_to: str = ""
    doc_type: str = ""
    issuer: str = ""
    signer: str = ""
    ext: str = ""
    secrecy: str = ""
    due: str = ""



class PoolPlanReq(BaseModel):
    paths: List[str]


class PoolSaveItem(BaseModel):
    path: str
    folder_id: Optional[int] = None
    doc_type: str = ""


class PoolSaveReq(BaseModel):
    items: List[PoolSaveItem]


class PoolUndoReq(BaseModel):
    doc_ids: List[int]


class AuditExportReq(BaseModel):
    """Bộ lọc nhật ký thao tác, dùng chung cho xem và xuất Excel."""
    document_id: Optional[str] = None  # id số hoặc STT dạng 2026-0001
    action: str = ""
    date_from: str = ""
    date_to: str = ""
    q: str = ""
