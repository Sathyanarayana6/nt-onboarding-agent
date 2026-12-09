"""Authentication and role-based authorization.

dev_stub mode: POST /api/v1/dev/token issues a short-lived HS256 JWT for a chosen user and role.
entra mode (production): validate Entra ID tokens; app roles come from the `roles` claim.
Permissions are always checked server-side, per route.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from onboarding.settings import get_settings


class Role(StrEnum):
    CLIENT_OPS = "ClientOps"
    ANALYST = "Analyst"
    LEAD = "Lead"
    AUDITOR = "Auditor"
    ADMIN = "Admin"


class Perm(StrEnum):
    UPLOAD = "upload"
    READ = "read"
    EDIT_MAPPING = "edit_mapping"
    APPROVE_MAPPING = "approve_mapping"
    CORRECT_ROWS = "correct_rows"
    APPROVE_GO_LIVE = "approve_go_live"
    READ_AUDIT = "read_audit"


ROLE_PERMS: dict[Role, set[Perm]] = {
    Role.CLIENT_OPS: {Perm.UPLOAD, Perm.READ},
    Role.ANALYST: {Perm.UPLOAD, Perm.READ, Perm.EDIT_MAPPING, Perm.APPROVE_MAPPING,
                   Perm.CORRECT_ROWS},
    Role.LEAD: {Perm.READ, Perm.APPROVE_MAPPING, Perm.APPROVE_GO_LIVE, Perm.READ_AUDIT},
    Role.AUDITOR: {Perm.READ, Perm.READ_AUDIT},
    Role.ADMIN: {Perm.READ, Perm.READ_AUDIT},
}  # fmt: skip


@dataclass(frozen=True)
class User:
    id: str
    role: Role

    def can(self, p: Perm) -> bool:
        return p in ROLE_PERMS[self.role]


TOKEN_TTL = 8 * 3600
_bearer = HTTPBearer(auto_error=False)


def issue_dev_token(user_id: str, role: Role) -> str:
    s = get_settings()
    if s.auth_mode != "dev_stub":
        raise HTTPException(status.HTTP_404_NOT_FOUND)
    now = int(time.time())
    claims = {"sub": user_id, "roles": [role.value], "iat": now, "exp": now + TOKEN_TTL,
              "iss": "onboarding-dev", "aud": "onboarding-api"}  # fmt: skip
    return jwt.encode(claims, s.dev_jwt_secret, algorithm="HS256")


def current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> User:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    s = get_settings()
    if s.auth_mode != "dev_stub":
        raise HTTPException(status.HTTP_501_NOT_IMPLEMENTED, "Entra ID validation not wired in MVP")
    try:
        claims = jwt.decode(
            creds.credentials, s.dev_jwt_secret, algorithms=["HS256"],
            audience="onboarding-api", issuer="onboarding-dev",
        )  # fmt: skip
        return User(id=str(claims["sub"]), role=Role(claims["roles"][0]))
    except (jwt.PyJWTError, KeyError, ValueError, IndexError) as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid token") from e


def require(p: Perm) -> Callable[[User], User]:
    def dep(user: Annotated[User, Depends(current_user)]) -> User:
        if not user.can(p):
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"role {user.role} cannot {p}")
        return user

    return dep
