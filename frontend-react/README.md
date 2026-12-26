# Nexus — FastAPI integration

## Phase 17 HTTP contract

Checked against [schemas](../app/api/schemas.py), [routes](../app/api/routes/), [authentication](../app/api/auth.py), [request reservations](../app/api/dependencies.py) and the [Streamlit client](../frontend/api_client.py).

| Endpoint | Request | Successful response |
| --- | --- | --- |
| GET /health | Public | status (ok or degraded), version, postgresql, pgvector, workflow_ready, groq_configured. This checks configuration and database readiness only. |
| POST /api/v1/sessions | JSON with profile (employee, engineering, finance, hr, it_support or accounts) | 201 with session_id, session_token, display_name, profile and demo. The opaque token expires after 24 hours. |
| POST /api/v1/chat | Bearer token and JSON with request_id (UUID), question (trimmed, 1–2,000 characters), optional department (null for all permitted documents) | 200 with ChatResponse |
| GET /api/v1/chat/{workflow_id} | Same bearer token | 200 with the current ChatResponse after ownership, group and evidence checks |
| POST /api/v1/chat/{workflow_id}/feedback | Action IDs, satisfied (boolean), optional reason | Updated ChatResponse |
| POST /api/v1/chat/{workflow_id}/clarification | Action IDs and clarification | Updated ChatResponse |
| POST /api/v1/chat/{workflow_id}/escalate | Action IDs | Simulated Ticket, then the client reads the workflow with GET |
| GET /api/v1/tickets | Bearer token | Simulated tickets for the current session and user, newest first |
| GET /api/v1/tickets/{ticket_id} | Bearer token | One authorized ticket or 404 |

ChatResponse includes session_id, workflow_id, question_id, question, history (role and text), answer, answer_type, answer_status, citations, rag_attempt_count, max_rag_attempts, workflow_status, pending_action, feedback_action_id, clarification_question, ticket_id, ticket and latency_ms. Only the current answer carries citation metadata. Each citation has source_id, document_id, chunk_id, title, department, heading_path, source_url, line_start and line_end. The API supplies no excerpt field.

The server reserves a request ID per session and checks the payload fingerprint. An identical replay returns the latest authorized workflow or 409 while pending. A changed payload needs a new ID. Only an explicit user retry sends X-Retry-Failed set to 1 with the original payload, allowing the backend to resume a failed initial generation. GET never advances LangGraph.

Errors normally have a detail field. Initial generation failures (429, 502 or 503) can also include workflow_id. The client uses fixed messages and honors Retry-After. Permission failures can appear as 404 to keep workflow ownership private.

## Run locally

Start FastAPI from the repository root with the existing Python environment and configured database.

```sh
.venv/bin/python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

Start Vite in a second terminal from the repository root. Skip npm ci when dependencies are current.

```sh
cd frontend-react
npm ci
npm run dev
```

Open [Nexus](http://127.0.0.1:5173). Use Settings → Check connection for a model-free readiness check. Sending a question can consume Groq quota. Set an optional BACKEND_ORIGIN or VITE_APP_NAME in frontend-react/.env.local and restart Vite to change the proxy destination or display name. Keep credentials out of the frontend. Production hosting needs equivalent same-origin proxy routes.

## How it works

- App.tsx connects the sidebar, settings, suggestions and composer. The default demo profile is Employee. Settings can select a different demo profile by clearing the current session. Department suggestions only fill in text.
- useChat.ts opens a session on first send, shares an in-flight session request, locks duplicate submissions and keeps late results in their original conversation after New chat. One question starts one workflow. New chat clears the active view and keeps the session and saved chat list. It cannot cancel a request already accepted by FastAPI.
- services/apiClient.ts uses Fetch, rejects redirects, attaches bearer authorization only to protected routes, checks returned IDs and normalizes errors. Health and session calls time out after 8 seconds. Chat and restore allow 180 seconds.
- The tab's sessionStorage holds the demo credential, current workflow ID, retry deadline and any unconfirmed request including its question. It also retains answer text and citation metadata for the current workflow. Earlier citations appear only after an authorized server read matches the message position and text. A fresh tab cannot recover missing historical citations from the API. Tab storage is accessible to same-origin scripts. Use this only for the demo. Reset session clears the local credential without revoking it on the server.
- Reload or Refresh workflow reads the checkpoint. A network failure keeps the last view. If no workflow ID came back, Retry same request reuses the reserved ID and body. An expired session requires a new explicit send.
- ChatMessages.tsx renders server history using React Markdown and remark-gfm without raw HTML. SourceList.tsx provides HTTPS links and original line ranges. LangGraph owns attempt counts and workflow transitions.

## Continue a conversation

- Choose **Yes** to resolve, or **No** and **Submit feedback** to continue. The reason is optional. A clarification is a reply in the same workflow. Both text fields accept up to 1,500 characters.
- Each action sends the server's feedback_action_id and a fresh request_id. Uncertain retries reuse both IDs and the exact payload. A conflict triggers a read to check for a newer action. Reload never resubmits feedback or generates an answer.
- FastAPI supplies the attempt number and decides whether to ask for clarification, return another answer, offer General AI guidance or escalate. General AI gets its own warning and satisfaction prompt. It leaves the RAG count unchanged.
- **Request human support** is available during feedback and clarification. Tickets are simulated. The card shows the server's reason, ID, assignment and status.

## Conversation history and My Tickets

The index in sessionStorage contains workflow IDs, session identity, local titles, workflow status and local creation and update times. Dates indicate when the tab first saw a conversation or last observed activity. Rename and Remove here affect only this tab. PostgreSQL checkpoints are unchanged. Closing the tab, resetting the session or losing access can remove the local listing.

On reload, Nexus checks each saved workflow through its authorized GET route before displaying titles or searching questions. Search matches case-insensitive titles and the original questions returned by FastAPI. Switching chats reads the checkpoint again. The tab retains pending request data for explicit retries and a separate cache for historical citations. The browser never decides permissions or generates titles with an LLM.

My Tickets uses both GET routes and stores results in React memory only. The API returns created_at as an ISO 8601 timestamp with timezone. Dates use the browser's local timezone. The list and detail views are read-only. A session reset clears the dashboard and chat index.

The backend does not list, rename or delete workflows. Cross-device history would require an authorized server-side listing endpoint and an identity that works across sessions. The demo session remains tab-scoped.

## Test and build

From frontend-react/ with a Vite-compatible Node version and Google Chrome installed locally, run

```sh
npm run typecheck
npm test
npm run build
```

The Node test runner uses playwright-core with headless Chrome and an isolated Vite server without a backend proxy. Tests intercept requests and need no database, credentials or model access.
