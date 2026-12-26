"""Demonstration identities only. The caller cannot choose individual permissions."""

from hashlib import sha256
from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.agent.service import Identity
from .dependencies import Database

PROFILES = {
    "employee": ("Employee", ("employee",)),
    "engineering": ("Engineering", ("employee", "engineering")),
    "finance": ("Finance", ("employee", "finance")),
    "hr": ("HR", ("employee", "hr")),
    "it_support": ("IT Support", ("employee", "it_support")),
    "accounts": ("Accounts", ("employee", "accounts")),
}
bearer = HTTPBearer(auto_error=False, description="Opaque demo token returned by POST /api/v1/sessions")


def digest(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def authenticate(store: Database, credentials: Annotated[HTTPAuthorizationCredentials | None,
                                                         Depends(bearer)]) -> Identity:
    row = store.lookup(digest(credentials.credentials)) if credentials else None
    if not row or row["profile"] not in PROFILES:
        raise HTTPException(401, "Missing, invalid or expired session.", headers={"WWW-Authenticate": "Bearer"})
    profile = row["profile"]
    return Identity("demo:" + profile, row["session_id"], PROFILES[profile][1])


User = Annotated[Identity, Depends(authenticate)]
