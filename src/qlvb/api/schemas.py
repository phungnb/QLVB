"""Mô hình dữ liệu vào của API (pydantic)."""
from typing import List, Optional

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


class ExportReq(BaseModel):
    folder_id: Optional[int] = None
    year: Optional[int] = None
    flow: Optional[str] = None

