"""REST routes /api/v1. No business logic here: validate, authorize, call a service."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from onboarding.adapters import audit_repo, queue_pg, staging_repo
from onboarding.api.auth import Perm, Role, User, issue_dev_token, require
from onboarding.api.deps import blobs, db
from onboarding.domain.audit.chain import verify_chain
from onboarding.domain.ingestion.sniff import RejectedFile
from onboarding.domain.mapping.target import load_target
from onboarding.domain.review.rules import MakerChecker, NotReady
from onboarding.ports.blob import BlobStore
from onboarding.services import cases, mappings, review
from onboarding.settings import get_settings

router = APIRouter(prefix="/api/v1")
Conn = Annotated[Connection, Depends(db)]


class DevTokenIn(BaseModel):
    user: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._@-]+$")
    role: Role


class MappingEditIn(BaseModel):
    fields: dict[str, dict[str, Any]] = Field(max_length=50)


class CorrectionIn(BaseModel):
    changes: dict[str, str | None] = Field(min_length=1, max_length=20)
    note: str = Field(default="", max_length=1000)


class AcceptIn(BaseModel):
    note: str = Field(min_length=1, max_length=1000)


class DecisionIn(BaseModel):
    decision: Literal["APPROVED", "REJECTED"]
    comment: str = Field(default="", max_length=1000)


class CaseIn(BaseModel):
    client_ref: str = Field(min_length=1, max_length=100)
    prior_custodian: str = Field(min_length=1, max_length=100)


@router.post("/dev/token")
def dev_token(body: DevTokenIn) -> dict[str, str]:
    return {"token": issue_dev_token(body.user, body.role), "user": body.user, "role": body.role}


@router.get("/target-schema")
def target_schema(_: Annotated[User, Depends(require(Perm.READ))]) -> dict[str, Any]:
    return load_target()


@router.post("/cases", status_code=status.HTTP_201_CREATED)
def create_case(
    body: CaseIn, conn: Conn, user: Annotated[User, Depends(require(Perm.UPLOAD))]
) -> dict[str, str]:
    return {"case_id": cases.create_case(conn, user.id, body.client_ref, body.prior_custodian)}


@router.get("/cases")
def list_cases(conn: Conn, _: Annotated[User, Depends(require(Perm.READ))]) -> list[dict[str, Any]]:
    return cases.list_cases(conn)


@router.get("/cases/{case_id}")
def get_case(
    case_id: str, conn: Conn, _: Annotated[User, Depends(require(Perm.READ))]
) -> dict[str, Any]:
    try:
        return cases.get_case(conn, case_id)
    except cases.NotFound as e:
        raise HTTPException(404, str(e)) from e


@router.post("/cases/{case_id}/files", status_code=status.HTTP_202_ACCEPTED)
async def upload_file(
    case_id: str,
    file: UploadFile,
    conn: Conn,
    store: Annotated[BlobStore, Depends(blobs)],
    user: Annotated[User, Depends(require(Perm.UPLOAD))],
) -> dict[str, str]:
    s = get_settings()
    max_bytes = s.max_upload_mb * 1024 * 1024
    data = await file.read(max_bytes + 1)
    try:
        return cases.add_file(
            conn, store, s.blob_container_raw, user.id, case_id, file.filename or "upload",
            data, max_bytes,
        )  # fmt: skip
    except RejectedFile as e:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(e)) from e
    except cases.NotFound as e:
        raise HTTPException(404, str(e)) from e
    except cases.Conflict as e:
        raise HTTPException(409, str(e)) from e


@router.get("/files/{file_id}")
def get_file(
    file_id: str, conn: Conn, _: Annotated[User, Depends(require(Perm.READ))]
) -> dict[str, Any]:
    try:
        f = cases.get_file(conn, file_id)
    except cases.NotFound as e:
        raise HTTPException(404, str(e)) from e
    f["jobs"] = queue_pg.job_status(conn, file_id)
    return f


@router.get("/files/{file_id}/profile")
def get_profile(
    file_id: str, conn: Conn, _: Annotated[User, Depends(require(Perm.READ))]
) -> dict[str, Any]:
    try:
        return cases.get_profile(conn, file_id)
    except cases.NotFound as e:
        raise HTTPException(404, str(e)) from e


@router.get("/files/{file_id}/mapping")
def get_mapping(
    file_id: str, conn: Conn, _: Annotated[User, Depends(require(Perm.READ))]
) -> dict[str, Any]:
    try:
        return cases.get_mapping(conn, file_id)
    except cases.NotFound as e:
        raise HTTPException(404, str(e)) from e


@router.post("/mappings/{mapping_id}/approve")
def approve_mapping(
    mapping_id: str, conn: Conn, user: Annotated[User, Depends(require(Perm.APPROVE_MAPPING))]
) -> dict[str, object]:
    try:
        return mappings.approve(conn, mapping_id, user.id)
    except cases.NotFound as e:
        raise HTTPException(404, str(e)) from e
    except cases.Conflict as e:
        raise HTTPException(409, str(e)) from e
    except MakerChecker as e:
        raise HTTPException(403, str(e)) from e


@router.put("/files/{file_id}/mapping")
def edit_mapping(
    file_id: str,
    body: MappingEditIn,
    conn: Conn,
    store: Annotated[BlobStore, Depends(blobs)],
    user: Annotated[User, Depends(require(Perm.EDIT_MAPPING))],
) -> dict[str, Any]:
    try:
        return mappings.propose_edit(
            conn, store, get_settings().blob_container_raw, file_id, user.id, body.fields
        )
    except mappings.MappingInvalid as e:
        raise HTTPException(422, str(e)) from e
    except cases.NotFound as e:
        raise HTTPException(404, str(e)) from e
    except cases.Conflict as e:
        raise HTTPException(409, str(e)) from e


@router.post("/rows/{row_id}/correct")
def correct_row(
    row_id: int,
    body: CorrectionIn,
    conn: Conn,
    user: Annotated[User, Depends(require(Perm.CORRECT_ROWS))],
) -> dict[str, Any]:
    try:
        return review.correct_row(conn, row_id, user.id, body.changes, body.note)
    except cases.NotFound as e:
        raise HTTPException(404, str(e)) from e
    except cases.Conflict as e:
        raise HTTPException(409, str(e)) from e


@router.post("/rows/{row_id}/accept")
def accept_row(
    row_id: int,
    body: AcceptIn,
    conn: Conn,
    user: Annotated[User, Depends(require(Perm.CORRECT_ROWS))],
) -> dict[str, Any]:
    try:
        return review.accept_row(conn, row_id, user.id, body.note)
    except cases.NotFound as e:
        raise HTTPException(404, str(e)) from e
    except cases.Conflict as e:
        raise HTTPException(409, str(e)) from e


@router.post("/cases/{case_id}/submit")
def submit_case(
    case_id: str, conn: Conn, user: Annotated[User, Depends(require(Perm.CORRECT_ROWS))]
) -> dict[str, Any]:
    try:
        return review.submit(conn, case_id, user.id)
    except cases.NotFound as e:
        raise HTTPException(404, str(e)) from e
    except (cases.Conflict, NotReady) as e:
        raise HTTPException(409, str(e)) from e


@router.post("/cases/{case_id}/decision")
def decide_case(
    case_id: str,
    body: DecisionIn,
    conn: Conn,
    user: Annotated[User, Depends(require(Perm.APPROVE_GO_LIVE))],
) -> dict[str, Any]:
    try:
        return review.decide(conn, case_id, user.id, body.decision, body.comment)
    except cases.NotFound as e:
        raise HTTPException(404, str(e)) from e
    except (cases.Conflict, NotReady) as e:
        raise HTTPException(409, str(e)) from e
    except MakerChecker as e:
        raise HTTPException(403, str(e)) from e


@router.get("/files/{file_id}/rows")
def list_rows(
    file_id: str,
    conn: Conn,
    _: Annotated[User, Depends(require(Perm.READ))],
    flag: Literal["OK", "WARN", "ERROR"] | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[dict[str, Any]]:
    return staging_repo.list_rows(conn, file_id, flag, limit, offset)


@router.get("/files/{file_id}/export")
def download_export(
    file_id: str,
    conn: Conn,
    store: Annotated[BlobStore, Depends(blobs)],
    user: Annotated[User, Depends(require(Perm.READ))],
    part: Literal["csv", "manifest"] = "csv",
) -> Response:
    try:
        data, name = cases.get_export(
            conn, store, get_settings().blob_container_exports, file_id, part, user.id
        )
    except cases.NotFound as e:
        raise HTTPException(404, str(e)) from e
    media = "application/json" if part == "manifest" else "text/csv; charset=utf-8"
    safe = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in name)
    return Response(data, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{safe}"'})  # fmt: skip


@router.get("/audit")
def audit(
    conn: Conn,
    _: Annotated[User, Depends(require(Perm.READ_AUDIT))],
    case_id: str | None = None,
) -> dict[str, Any]:
    events = audit_repo.list_events(conn, case_id)
    full_chain = audit_repo.list_events(conn) if case_id else events
    return {"events": events, "chain_broken_at": verify_chain(full_chain)}
