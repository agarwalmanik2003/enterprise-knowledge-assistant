# Nexus — Enterprise Knowledge Assistant

Nexus answers workplace questions using 25 public GitLab handbook documents across Engineering, Finance, HR, IT Support and Accounts. Users can inspect source passages and line numbers, request a better answer or open a simulated support ticket.

[Deployment guide](docs/DEPLOYMENT_GUIDE.md) · [React frontend](frontend-react/README.md) · [API reference](docs/implementation.md#endpoints) · [Grafana dashboard](#grafana-dashboard) · [Retrieval benchmark](#retrieval-results)

## Choose a frontend

Both interfaces use the same FastAPI backend and LangGraph workflow.

| Interface | Best for |
| --- | --- |
| [React](http://127.0.0.1:5173) · TypeScript, Vite and Tailwind CSS | Searching, renaming and switching chats, filtering tickets, and using light or dark mode |
| [Streamlit](http://127.0.0.1:8501) · Python | A simpler chat interface with an explicit department filter and a My Tickets view |

React keeps a conversation index in the current browser tab. PostgreSQL stores workflow checkpoints. Reopening a chat checks access through FastAPI. Removing a sidebar entry leaves the server checkpoint intact. Each frontend opens its own demo session.

## Run locally

For a fresh installation, follow the [macOS setup guide](docs/implementation.md#fresh-macos-installation) for Python, PostgreSQL 18, pgvector and the knowledge base. If the database is already populated, skip ingestion. Keep database credentials and the Groq API key in the project root’s `.env` using [`.env.example`](.env.example) as a template.

**1. Start FastAPI** from the project root. [Health check](http://127.0.0.1:8000/health) · [Interactive API docs](http://127.0.0.1:8000/docs)

```sh
.venv/bin/python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

**2. Start React** in a second terminal from the project root. Use Node.js 22.12+ and npm. Run `npm ci` on first setup or after the lockfile changes.

```sh
cd frontend-react
npm ci
npm run dev
```

Open [Nexus](http://127.0.0.1:5173) and select **Settings → Check connection**. Vite forwards API requests to FastAPI on port 8000. The connection check uses no Groq quota.

**Optional — Start Streamlit** in a separate terminal from the project root. You can run it alongside React or on its own with FastAPI.

```sh
.venv/bin/python -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

Open [Streamlit](http://127.0.0.1:8501) and select a demo profile and optional department.

## Grafana dashboard

The optional [local dashboard](http://127.0.0.1:3000/d/nexus-operations/nexus-c2b7-ai-resolutions-and-support) tracks AI resolutions by attempt, General AI resolutions, escalations, pending questions and daily trends. Each saved question counts once across all attempts. **Pending** means the question has neither an accepted answer nor a ticket.

Operators can also see ticket counts by department and the 20 most recent simulated tickets across sessions. **Triage** means a ticket is awaiting department assignment. Grafana reads restricted PostgreSQL views every five minutes while the dashboard is open. It works with the chat services stopped and uses no Groq quota.

[Setup and verification](docs/DEPLOYMENT_GUIDE.md#optional-grafana-dashboard) · [Metric definitions](grafana/README.md#how-the-metrics-work) · [Import dashboard JSON](grafana/nexus.json)

## Architecture

```mermaid
flowchart LR
    React[React + Vite] <-->|HTTP| API[FastAPI]
    Streamlit[Streamlit] <-->|HTTP| API
    API <--> G[LangGraph]
    G <--> DB[(PostgreSQL + pgvector)]
    DB -->|Read-only views| Grafana[Grafana dashboard]
    G --> R[Hybrid search] --> B[BGE reranker]
    B --> L[Groq] --> V[Citation validation] --> G
```

The ingestion pipeline splits Markdown by heading and embeds 946 passages locally with BGE. PostgreSQL filters documents by access group before vector and full-text search. Reciprocal rank fusion combines the rankings. A local cross-encoder reranks the candidates, and GPT-OSS-20B generates an answer from selected passages. Python validates source IDs and attaches citations.

<a id="graph"></a>

## How feedback changes the answer

Try asking *“Who can propose reverting a merge request at GitLab?”* Expand **Sources** to inspect the cited passages.

1. **Yes** resolves the question. **No** lets you explain what was missing.
2. LangGraph can refine the search and ask for clarification across up to three knowledge-base attempts.
3. After three rejected answers, eligible questions receive labelled General AI guidance with a separate feedback prompt. Rejecting that guidance or reaching an ineligible fallback creates a simulated ticket. You can also request support directly.

[View the full workflow](docs/implementation.md#graph)

## Retrieval results

The [50-question benchmark](evaluation/golden_dataset.json) measures whether the expected document and evidence line appear in the top five passages.

| Method | Document Hit@5 | Evidence Hit@5 | Mean search time |
| --- | ---: | ---: | ---: |
| Hybrid search | 94% | 84% | 42 ms |
| Hybrid search with reranking | 98% | 88% | 1,296 ms |

Reranking found the expected document for 49 of 50 questions and the evidence line for 44. A valid citation can still leave a claim unsupported, so verify important decisions against the source.

[Final evaluation](FINAL_EVALUATION.md) · [Raw results](evaluation/phase18_2_retrieval.txt) · [Benchmark code](evaluation/retrieval.py)

## Offline tests

Run from the project root with dependencies installed. The React browser tests require Google Chrome. Live Groq and database integration tests are opt-in.

```sh
.venv/bin/python -m unittest discover -s tests
cd frontend-react
npm test
npm run typecheck
npm run build
```

**Demo limits** — Profiles and tickets are simulated. Live questions and selected excerpts are sent to Groq. Use public sample data only. [Source metadata](data/metadata.json) · [GitLab license](data/LICENSE)
