# Deploy Nexus locally

[Architecture](ARCHITECTURE.md) · [Troubleshooting](TROUBLESHOOTING_RUNBOOK.md)

**Already set up?** Start at [Run the services](#run-the-services). Keep the existing database, exports and `.env`. Run commands from the repository root unless a step changes directories. The checks below require no Groq generation.

## 1. Prepare a fresh macOS installation

Use Homebrew, Python 3.12, Node.js 22.12+ with npm, PostgreSQL 18 and the pgvector server extension. Google Chrome is needed for the React browser tests. Initial package and Hugging Face downloads require internet access. CPU is the default for local inference.

```sh
brew install python@3.12 postgresql@18 pgvector
export PATH="$(brew --prefix postgresql@18)/bin:$PATH"
brew services start postgresql@18
python3.12 --version
node --version
npm --version
psql --version
```

If Node is missing, install it with `brew install node` and check the version again. Repeat the `export PATH` line in any new terminal that cannot find `psql` or `pg_isready`. Install dependencies once, using the committed npm lockfile.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
(cd frontend-react && npm ci)
cp -n .env.example .env
```

## 2. Configure PostgreSQL and the environment

**New database only.** Open `psql -d postgres` as the local PostgreSQL administrator. Run these commands inside psql. The password prompt keeps the value out of shell history.

```sql
CREATE ROLE knowledge_user LOGIN;
\password knowledge_user
CREATE DATABASE knowledge_db OWNER knowledge_user;
\connect knowledge_db
CREATE EXTENSION IF NOT EXISTS vector;
\q
```

The server extension is named `vector`. The Python `pgvector` dependency supplies the client adapter. Keep both installed.

Edit the root `.env` privately using [the template](../.env.example). [Configuration](../app/config.py) gives exported environment variables precedence over file values.

| Setting | Local value or action |
|---|---|
| `DB_HOST`, `DB_PORT` | `localhost`, `5432` |
| `DB_NAME`, `DB_USER` | `knowledge_db`, `knowledge_user` |
| `DB_PASSWORD` | Enter the local role password privately. |
| `GROQ_API_KEY` | Required for live answers. Leave blank for offline checks and expect degraded health. |
| `GROQ_MODEL`, `GROQ_TEMPERATURE` | `openai/gpt-oss-20b`, `0.2` |
| `GROQ_CONTEXT_TOKENS`, `GROQ_MAX_COMPLETION_TOKENS`, `GROQ_TIMEOUT_SECONDS` | `2000`, `800`, `30` |
| `EMBEDDING_MODEL`, `EMBEDDING_DIMENSION` | `BAAI/bge-small-en-v1.5`, `384` |
| `EMBEDDING_DEVICE`, `EMBEDDING_BATCH_SIZE` | `cpu`, `32` |

React works with defaults. For overrides, copy [the frontend template](../frontend-react/.env.example) to `frontend-react/.env` without overwriting an existing file. `BACKEND_ORIGIN` sets Vite's proxy target. `VITE_APP_NAME` sets the public name. Never place backend credentials in frontend files.

## 3. Initialize an empty installation

First run the read-only connection check. Expect matching database and role, a pgvector version and cosine similarity `1.000000`.

```sh
.venv/bin/python -m app.database.connection
```

**The following block writes files and database state.** Run it once for a fresh installation. Stop on the first failure. Skip this block for a populated installation.

```sh
source .venv/bin/activate
python -m app.database.init_db
python -m app.ingestion.loader
python -m app.ingestion.chunker
python -m app.embeddings.embedder
python -m app.ingestion.store
python -m app.agent.checkpoints
python -m app.api.setup
```

- `init_db` applies migrations 001 and 002 for documents, chunks and full-text search.
- The loader validates 25 Markdown files. The chunker exports `data/processed/chunks.json` for inspection. Both the embedder and store reconstruct the chunks from the originals.
- The embedder writes `data/processed/embeddings.json`. Skip generation if a matching export already exists. The store validates and persists 946 vectors for this snapshot.
- `checkpoints` sets up LangGraph and migration 003 for tickets. `api.setup` applies migration 004 for sessions and request tracking.

## Run the services

**Terminal 1 · FastAPI** — [API docs](http://127.0.0.1:8000/docs). Start PostgreSQL first if stopped. The Uvicorn command sets its own host and port. To use `API_HOST` and `API_PORT` from the environment instead, run `.venv/bin/python -m app.api.main` and match the Vite proxy target.

```sh
.venv/bin/python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 · React** — [Open Nexus](http://127.0.0.1:5173). Vite uses strict port 5173 and proxies `/api/v1/` and `/health` to FastAPI.

```sh
cd frontend-react
npm run dev
```

**Optional terminal · [Streamlit](http://127.0.0.1:8501)** — uses the same API with a separate demo session.

```sh
.venv/bin/python -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

## Verify without generating an answer

1. Check the direct and proxied endpoints. Both should return the same readiness fields. In React, select **Settings → Check connection**.

   ```sh
   curl -fsS http://127.0.0.1:8000/health
   curl -fsS http://127.0.0.1:5173/health
   ```

   **Read the JSON even on HTTP 200.** With a configured key, expect `status=ok` and true values for `postgresql`, `pgvector`, `workflow_ready` and `groq_configured`. A blank key also makes `workflow_ready` false. Health checks neither test the key with Groq nor load the local models.

2. Verify the stored snapshot using a read-only query with the default connection settings.

   ```sh
   psql -h localhost -p 5432 -U knowledge_user -d knowledge_db \
     -c "SELECT (SELECT count(*) FROM documents) AS documents, count(*) AS chunks, count(embedding) AS vectors FROM chunks;"
   ```

   Expect **25 documents, 946 chunks and 946 vectors**.

3. Exercise local hybrid retrieval. First use may download the reranker. Look for `ENG001` among the top five and inspect the source near lines 18–19.

   ```sh
   .venv/bin/python -m app.retrieval.retriever --groups employee \
     --query "Who can propose reverting a merge request at GitLab?"
   ```

4. Check mocked workflow behavior, React browser tests, TypeScript and the production build.

   ```sh
   .venv/bin/python -m unittest tests.test_agent tests.test_api tests.test_llm_requests
   (cd frontend-react && npm test && npm run build)
   ```

   The build includes type checking and writes `frontend-react/dist/`. Live answer quality remains a separate, quota-consuming check.

## Production direction · proposed

Serve the React build over HTTPS and proxy `/api/v1/` and `/health` to a supervised FastAPI process. Vite's development proxy is absent from the static build. Review the [local host and origin restrictions](../app/api/main.py) and [settings validation](../app/config.py) before exposing a new hostname.

Replace demo profiles with verified company identity. Keep secrets in a managed store, approve which data may go to Groq and run migrations and ingestion as separate jobs. Use private PostgreSQL with pgvector, tested backups and a standby. Preload model caches and measure memory per worker before scaling. See the [recovery plan](TROUBLESHOOTING_RUNBOOK.md#reliability-improvements).
