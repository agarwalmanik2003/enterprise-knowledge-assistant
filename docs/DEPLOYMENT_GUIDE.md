# Nexus deployment guide

[First-time setup](#first-time-setup) · [Start Nexus](#run-the-services) · [Verify](#verify-without-generating-an-answer) · [Grafana](#optional-grafana-dashboard) · [Troubleshooting](TROUBLESHOOTING_RUNBOOK.md)

For an existing macOS installation, go straight to [Run the services](#run-the-services). Run commands from the repository root unless indicated otherwise.

| Service | Local address | Purpose |
|---|---|---|
| React | [127.0.0.1:5173](http://127.0.0.1:5173) | Primary chat interface |
| FastAPI | [127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) | Chat API and interactive documentation |
| PostgreSQL 18 + pgvector | `localhost:5432` | Knowledge base, workflow state and tickets |
| Streamlit | [127.0.0.1:8501](http://127.0.0.1:8501) | Optional chat interface |
| Grafana | [127.0.0.1:3000](http://127.0.0.1:3000) | Optional operations dashboard |

## First-time setup

### 1. Install dependencies

Use macOS with Git, Homebrew and Node.js 22.12+ with npm. Install Node with `brew install node` if needed. If you already have the repository, start in its root and skip the first two commands.

```sh
git clone https://github.com/agarwalmanik2003/enterprise-knowledge-assistant.git
cd enterprise-knowledge-assistant
brew install python@3.12 postgresql@18 pgvector
export PATH="$(brew --prefix postgresql@18)/bin:$PATH"
brew services start postgresql@18

python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
(cd frontend-react && npm ci)
cp -n .env.example .env
```

### 2. Configure PostgreSQL and credentials

**New database only.** Run `psql -d postgres` as the local database administrator, then enter the following commands.

```sql
CREATE ROLE knowledge_user LOGIN;
\password knowledge_user
CREATE DATABASE knowledge_db OWNER knowledge_user;
\connect knowledge_db
CREATE EXTENSION IF NOT EXISTS vector;
\q
```

Set `DB_PASSWORD` in the root `.env` to the password you just created. Add `GROQ_API_KEY` for live answers. Keep the remaining [template defaults](../.env.example) for local use. Exported variables take precedence. Keep credentials out of Git and frontend files.

### 3. Initialize the database and knowledge base

**Run once on an empty installation.** These commands create tables, download local models and store embeddings. Stop if any command fails.

```sh
source .venv/bin/activate
python -m app.database.connection
python -m app.database.init_db
python -m app.ingestion.loader
python -m app.ingestion.chunker
python -m app.embeddings.embedder
python -m app.ingestion.store
python -m app.agent.checkpoints
python -m app.api.setup
```

## Run the services

Check `brew services list`. If PostgreSQL is stopped, run `brew services start postgresql@18`. Start the API and your preferred frontend in separate terminals.

**Terminal 1 · FastAPI**

```sh
.venv/bin/python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 · [React](http://127.0.0.1:5173)**

```sh
(cd frontend-react && npm run dev)
```

**Optional · [Streamlit](http://127.0.0.1:8501)**

```sh
.venv/bin/python -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

## Verify without generating an answer

Check FastAPI directly and through React's Vite proxy. Skip the second command if using only Streamlit.

```sh
curl -fsS http://127.0.0.1:8000/health
curl -fsS http://127.0.0.1:5173/health
```

Check the JSON for `status=ok`, even when HTTP returns 200. A missing Groq key produces degraded health. These checks use no Groq quota and do not validate the key with the provider.

Verify the bundled dataset. Expect **25 documents, 946 chunks and 946 vectors**.

```sh
psql -h localhost -U knowledge_user -d knowledge_db \
  -c "SELECT (SELECT count(*) FROM documents) AS documents, count(*) AS chunks, count(embedding) AS vectors FROM chunks;"
```

For additional checks, see [offline tests](../README.md#offline-tests) and [retrieval verification](TROUBLESHOOTING_RUNBOOK.md#5-cross-encoder-reranker).

## Optional Grafana dashboard

Follow the [Grafana setup guide](../grafana/README.md#fresh-setup-on-another-mac) once after database initialization. On a configured Mac, Homebrew starts Grafana at login. If stopped, run `brew services start grafana`.

[Open the dashboard](http://127.0.0.1:3000/d/nexus-operations/nexus-c2b7-ai-resolutions-and-support) and compare the cards with the [read-only database checks](../grafana/README.md#2-verify-permissions-and-counts). Grafana reads restricted PostgreSQL views every five minutes, independently of the chat services. Limit access to operators authorized to see the latest 20 tickets across sessions.

## Before production

Replace demo profiles with verified identities. Serve the React build over HTTPS, proxy `/api/v1/` and `/health` to FastAPI, and review [allowed hosts and origins](../app/api/main.py). Use managed secrets, private PostgreSQL and [tested backups](TROUBLESHOOTING_RUNBOOK.md#reliability-improvements).
