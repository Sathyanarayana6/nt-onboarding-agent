"""REST routes /api/v1. No business logic here: validate, authorize, call a service."""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy import Connection

from onboarding.adapters import audit_repo, queue_pg, staging_repo
from onboarding.api.auth import Perm, Role, User, issue_dev_token, require
from onboarding.api.deps import blobs, db
from onboarding.domain.audit.chain import verify_chain
from onboarding.domain.ingestion.sniff import RejectedFile
from onboarding.ports.blob import BlobStore
from onboarding.services import cases, mappings
from onboarding.settings import get_settings

router = APIRouter(prefix="/api/v1")
Conn = Annotated[Connection, Depends(db)]


class DevTokenIn(BaseModel):
    user: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._@-]+$")
    role: Role


class CaseIn(BaseModel):
    client_ref: str = Field(min_length=1, max_length=100)
    prior_custodian: str = Field(min_length=1, max_length=100)


@router.post("/dev/token")
def dev_token(body: DevTokenIn) -> dict[str, str]:
    return {"token": issue_dev_token(body.user, body.role), "user": body.user, "role": body.role}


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
    except mappings.SameActor as e:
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


@router.get("/audit")
def audit(
    conn: Conn,
    _: Annotated[User, Depends(require(Perm.READ_AUDIT))],
    case_id: str | None = None,
) -> dict[str, Any]:
    events = audit_repo.list_events(conn, case_id)
    full_chain = audit_repo.list_events(conn) if case_id else events
    return {"events": events, "chain_broken_at": verify_chain(full_chain)}
