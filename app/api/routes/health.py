from fastapi import APIRouter, Request
from app.config import load_groq_settings
from ..schemas import Health

router = APIRouter()


@router.get("/health")
def health(request: Request) -> Health:
    """Configuration and database readiness only. No external model calls."""
    database = vector = ready = configured = False
    try:
        configured = bool(load_groq_settings().api_key)
    except ValueError:
        pass
    try:
        with request.app.state.resources.acquire() as store:
            vector, tables = store.health()
            database = True
            ready = vector and tables and configured and store.workflow is not None
    except Exception:
        pass
    return Health(version=request.app.version, status="ok" if ready else "degraded",
                  postgresql=database, pgvector=vector, workflow_ready=ready,
                  groq_configured=configured)
