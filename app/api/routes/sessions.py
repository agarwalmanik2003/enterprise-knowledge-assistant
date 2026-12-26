from secrets import token_urlsafe
from uuid import uuid4

from fastapi import APIRouter

from ..auth import PROFILES, digest
from ..dependencies import Database
from ..schemas import DemoSession, SessionResponse

router = APIRouter()


@router.post("/sessions", status_code=201)
def create_session(body: DemoSession, store: Database) -> SessionResponse:
    """Create a demo identity, valid for 24 hours. Save the token when returned."""
    token = token_urlsafe(32)
    session = uuid4()
    store.create(str(session), digest(token), body.profile)
    return SessionResponse(session_id=session, session_token=token, profile=body.profile,
                           display_name=PROFILES[body.profile][0])
