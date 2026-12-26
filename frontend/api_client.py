"""Local HTTP boundary. A pending operation keeps its IDs across retries."""

from dataclasses import dataclass
from uuid import uuid4

import requests

BASE = "http://127.0.0.1:8000"


class ApiError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Operation:
    path: str
    body: dict

    @classmethod
    def question(cls, text: str, department: str | None):
        return cls("chat", dict(question=text, department=department, request_id=str(uuid4())))

    @classmethod
    def action(cls, view: dict, name: str, **fields):
        return cls(f"chat/{view['workflow_id']}/{name}",
                   dict(request_id=str(uuid4()), feedback_action_id=view["feedback_action_id"], **fields))


class Client:
    def __init__(self, token: str | None = None):
        self._token = token

    def _request(self, method: str, path: str, body=None, *, retry=False):
        url = BASE + ("/health" if path == "health" else "/api/v1/" + path)
        headers = {}
        if retry and path == "chat":
            headers["X-Retry-Failed"] = "1"
        if self._token and path not in ("health", "sessions"):
            headers["Authorization"] = f"Bearer {self._token}"
        try:
            response = requests.request(method, url, headers=headers, json=body,
                                        timeout=(3, 180 if path.startswith("chat") else 8),
                                        allow_redirects=False)
        except requests.Timeout:
            raise ApiError("The request timed out. Check the conversation before retrying.") from None
        except requests.RequestException:
            raise ApiError("Cannot reach FastAPI. Check that it is running on port 8000.") from None
        if not 200 <= response.status_code < 300:
            messages = {
                400: "The conversation needs a different action. Refresh its status.",
                401: "Your demo session expired. Start a new session.",
                404: "That conversation or ticket is unavailable to this profile.",
                409: "This action is stale or already processing. Refresh the conversation.",
                422: "Check your input and the configured length limits.",
                429: "The model rate limit was reached. Please wait before trying again.",
                502: "The generated answer failed validation. You can retry this step.",
                503: "A backend service is unavailable. Check the workflow status.",
            }
            raise ApiError(messages.get(response.status_code, "The API could not complete the request."),
                           response.status_code)
        try:
            return response.json()
        except ValueError:
            raise ApiError("The backend returned an unreadable response.") from None

    def health(self):
        return self._request("GET", "health")

    def create_session(self, profile: str):
        return self._request("POST", "sessions", {"profile": profile})["session_token"]

    def submit(self, operation: Operation, *, retry=False):
        return self._request("POST", operation.path, operation.body, retry=retry)

    def workflow(self, workflow_id: str):
        return self._request("GET", f"chat/{workflow_id}")

    def tickets(self):
        return self._request("GET", "tickets")

    def ticket(self, ticket_id: str):
        return self._request("GET", f"tickets/{ticket_id}")
