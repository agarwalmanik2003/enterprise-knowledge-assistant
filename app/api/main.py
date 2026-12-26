"""Local demo API. Use create_app(resources=...) to inject offline services."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.agent.service import StaleFeedback, StartFailure
from app.config import ApiSettings, load_api_settings
from app.llm.answer_generator import InvalidAnswer
from app.llm.groq_client import GroqOutputRejected, GroqRateLimit
from .dependencies import Resources
from .routes import chat, health, sessions, tickets


def create_app(resources=None, settings: ApiSettings | None = None) -> FastAPI:
    settings = settings or load_api_settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        backend = resources or Resources()
        application.state.resources = backend
        backend.open()
        try:
            yield
        finally:
            backend.close()

    api = FastAPI(title="Enterprise Knowledge Assistant", version="1.0.0", lifespan=lifespan,
                  description="Local demonstration identities and simulated tickets. Chat uses Groq.")
    api.state.settings = settings

    @api.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": "Invalid request. Check fields, lengths and IDs."}, 422)

    @api.middleware("http")
    async def safe_errors(request: Request, call_next):
        try:
            result = await call_next(request)
        except PermissionError:
            result = JSONResponse({"detail": "Workflow unavailable."}, 404)
        except StaleFeedback:
            result = JSONResponse({"detail": "Stale action. Refresh the workflow."}, 409)
        except GroqRateLimit:
            result = JSONResponse({"detail": "Generation rate limit reached."}, 429)
        except (InvalidAnswer, GroqOutputRejected):
            result = JSONResponse({"detail": "Generated answer failed validation."}, 502)
        except StartFailure as exc:
            if exc.invalid_answer:
                result = JSONResponse({"detail": "Generated answer failed validation.",
                                       "workflow_id": exc.question_id}, 502)
            else:
                result = JSONResponse({"detail": "Generation unavailable. Check the workflow.",
                                       "workflow_id": exc.question_id}, 429 if exc.rate_limited else 503)
        except Exception:
            result = JSONResponse({"detail": "Service unavailable. Check workflow status."}, 503)
        result.headers["Cache-Control"] = "no-store"
        return result

    api.add_middleware(CORSMiddleware, allow_origins=list(settings.origins),
                       allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])
    api.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
    api.include_router(health.router, tags=["Health"])
    for module in (sessions, chat, tickets):
        api.include_router(module.router, prefix="/api/v1", tags=[module.__name__.split(".")[-1]])
    return api


app = create_app()

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host=app.state.settings.host, port=app.state.settings.port)
