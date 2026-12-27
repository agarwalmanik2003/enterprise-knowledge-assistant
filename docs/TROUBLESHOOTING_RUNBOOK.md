# Nexus troubleshooting runbook

[Deployment commands](DEPLOYMENT_GUIDE.md#run-the-services) · [Architecture](ARCHITECTURE.md)

**First response.** Keep the affected tab open. Record the time, route, HTTP status, attempt number and sanitized error category. Avoid copying tokens, headers, prompts, private excerpts or database dumps. Refresh the workflow before retrying an uncertain submission. Never reset the database to fix a chat.

Run checks from the repository root. They use local reads or mocked tests and require no Groq generation. A real chat, retry or negative feedback can consume quota.

## Isolate the failing layer

```sh
curl -fsS --max-time 8 http://127.0.0.1:8000/health
curl -fsS --max-time 8 http://127.0.0.1:5173/health
.venv/bin/python -m app.database.connection
```

| Observation | Start here |
|---|---|
| Direct API unreachable | FastAPI, port or network |
| Direct works, proxied fails | React and Vite proxy |
| HTTP 200 with `degraded` | Check the JSON flags. Database access, pgvector, required tables, Groq configuration and workflow construction contribute to readiness. |
| Health OK, chat fails | Isolate local retrieval below, then check generation and the workflow. Health never invokes Groq or the local models. |
| 401 / 404 / 409 / 422 | Check session / ownership / pending action / request fields respectively. |

## 1. React or Vite

**Symptoms and impact.** Blank page, startup error or missing connection indicator. The API may still serve Streamlit. Common causes include missing packages, a busy port or an incorrect proxy target.

**Diagnose.** Check the Vite terminal, browser console and the two health responses above.

```sh
node --version
lsof -nP -iTCP:5173 -sTCP:LISTEN
(cd frontend-react && npm run typecheck)
```

**Recover and verify.** Use Node 22.12+, run `npm ci` in `frontend-react/` for missing or mismatched dependencies, and resolve the port conflict with its owner. Check `BACKEND_ORIGIN` and restart `npm run dev`. Open the welcome screen and use **Settings → Check connection**.

**Prevent.** Keep the lockfile and run browser tests and the production build before release.

## 2. FastAPI

**Symptoms and impact.** Connection refused, import error or HTTP 503. Both clients lose affected operations. Suspect the wrong Python environment, working directory, port or an unavailable dependency.

**Diagnose.**

```sh
.venv/bin/python -m pip check
lsof -nP -iTCP:8000 -sTCP:LISTEN
curl -fsS --max-time 8 -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/docs
```

**Recover and verify.** Check startup messages. Restore dependencies from `requirements.txt` if needed and [restart Uvicorn](DEPLOYMENT_GUIDE.md#run-the-services) from the root. Expect 200 from `/docs`, then inspect `/health`. A working docs page only confirms the web process is responding.

**Prevent.** Use the project interpreter and check readiness before sending traffic. A 422 means the request reached validation. Check UUIDs and maximum lengths of 2,000 characters for questions and 1,500 for feedback or clarification.

## 3. PostgreSQL or pgvector

**Symptoms and impact.** Sessions, checkpoint reads or search fail. Look for false `postgresql` or `pgvector` flags. Causes include a stopped service, wrong database, missing extension, missing tables or connection exhaustion.

**Diagnose.** Run the connection check above, then inspect Homebrew and the selected database. The commands assume the project's default local settings.

```sh
export PATH="$(brew --prefix postgresql@18)/bin:$PATH"
brew services list
pg_isready -h localhost -p 5432
psql -h localhost -U knowledge_user -d knowledge_db \
  -c "SELECT current_database(), current_user, (SELECT extversion FROM pg_extension WHERE extname='vector') AS pgvector, to_regclass('documents'), to_regclass('chunks');"
```

**Recover and verify.** Start a stopped local service with `brew services start postgresql@18`. Check environment overrides and credentials privately. Have the database owner resolve missing extensions or migrations against the intended database after a backup. Verify cosine similarity `1.000000`, [record counts](DEPLOYMENT_GUIDE.md#verify-without-generating-an-answer) and readiness.

**Prevent.** Test migration order and monitor connection usage. The API pool allows four connections per process. Retrieval opens separate connections.

## 4. Embedding model

**Symptoms and impact.** Keyword search works but vector search fails, or ingestion reports an input length, checksum or dimension error. Likely causes include an incomplete download, unavailable device or a model mismatch.

**Diagnose.** Run the following comparison in one shell. Cold caches may require a Hugging Face download. The CLI prints retrieved excerpts, so keep output local.

```sh
q='Who can propose reverting a merge request at GitLab?'
.venv/bin/python -m app.retrieval.retriever --query "$q" --groups employee --mode keyword --no-rerank
.venv/bin/python -m app.retrieval.retriever --query "$q" --groups employee --mode vector --no-rerank
```

**Recover and verify.** Check `EMBEDDING_MODEL=BAAI/bge-small-en-v1.5`, dimension 384 and device `cpu`. Restore the matching model cache or allow the pinned download to finish. For chunking failures, check the separate tokenizer file `.cache/bge-small-en-v1.5.json`. Preserve checksum validation. Repeat vector search and confirm numeric cosine scores.

**Prevent.** Keep the model and stored vectors compatible. Validate a model change separately before any re-embedding.

## 5. Cross-encoder reranker

**Symptoms and impact.** Unreranked retrieval succeeds but full chat search stalls or fails. First loading `BAAI/bge-reranker-base` takes time. Missing weights, insufficient memory and oversized query inputs can also cause failures.

**Diagnose.** Compare the same hybrid query with and without reranking.

```sh
q='Who can propose reverting a merge request at GitLab?'
.venv/bin/python -m app.retrieval.retriever --query "$q" --groups employee --no-rerank
.venv/bin/python -m app.retrieval.retriever --query "$q" --groups employee --rerank
```

**Recover and verify.** Restore the pinned reranker snapshot under `.cache/hub`, free memory or shorten an oversized query. Repeat the second command and check for finite reranker scores. The diagnostic flag only affects that CLI invocation. The graph always requests reranking.

**Prevent.** Prepare both model caches ahead of demos. Measure warm latency separately from model startup.

## 6. Groq or answer validation

**Symptoms and impact.** Retrieval works but planning or generation fails. Inspect sanitized backend categories and run offline request tests.

```sh
.venv/bin/python -m unittest tests.test_llm_requests tests.test_grounded
```

| Signal | Likely cause and recovery |
|---|---|
| 429 | Provider quota or throttling. Wait for the cooldown and avoid repeated clicks. |
| 502 | Generated JSON, source IDs or answer format failed validation. Check the logged category and schema tests. Keep citation checks enabled. |
| 503 | Missing or rejected credentials, connectivity, timeout or another backend failure. Check readiness and retrieval first. Confirm model access privately. |
| Provider 400 during planning | A rejected plan can fall back to the original query. Check the final API response before declaring the workflow failed. |

**Verify.** Passing tests confirm local handling. `groq_configured=true` only confirms a configured key. Provider recovery requires a separately approved live generation.

**Prevent.** Monitor 429, validation failures and latency separately. The [client](../app/llm/groq_client.py) disables SDK retries and defaults to two bounded retries for transient failures. Grounded generation can make one separate correction. Avoid adding blind retries around chat POSTs.

## 7. LangGraph or checkpointing

**Symptoms and impact.** Feedback returns 409, the conversation fails to resume or a previous action remains visible. Possible causes include a stale action, unfinished request, interrupted generation or missing checkpoint tables.

**Diagnose.** Use **Refresh workflow**. This reads `GET /api/v1/chat/{workflow_id}` without regenerating. Check table presence and mocked pause/resume behavior.

```sh
psql -h localhost -U knowledge_user -d knowledge_db \
  -c "SELECT to_regclass('checkpoints'), to_regclass('checkpoint_blobs'), to_regclass('checkpoint_writes'), to_regclass('checkpoint_migrations'), to_regclass('api_requests'), to_regclass('support_tickets');"
.venv/bin/python -m unittest tests.test_agent tests.test_api
```

**Recover and verify.** Wait for pending work and refresh. Use the current action for new feedback. For an uncertain delivery, use **Retry same request** only when offered and live use is approved. It preserves the original IDs and payload. For missing tables, review setup with the database owner. Confirm the restored answer, attempt count and pending action agree before continuing.

**Prevent.** Preserve request IDs across retries and keep workflow locks enabled. Back up checkpoints, sessions, request records and tickets together.

## 8. Network connection

**Symptoms and impact.** Timeouts, proxy errors or failed model downloads. The fault can affect only one hop between browser, API, database and external providers.

**Diagnose.** Compare the direct and proxied health checks. For external connectivity, check DNS on macOS without submitting a model request.

```sh
dscacheutil -q host -a name huggingface.co
dscacheutil -q host -a name api.groq.com
```

**Recover and verify.** Correct the proxy target, restore connectivity or ask the network owner to check approved HTTPS access. Keep TLS verification enabled. Repeat the affected check. DNS resolution alone cannot establish provider availability. Refresh before retrying a timed-out submission.

**Prevent.** Monitor each hop separately. React allows 8 seconds for health and session creation and 180 seconds for authenticated requests. Groq's configured timeout defaults to 30 seconds per call.

## 9. Authentication and authorization

**Symptoms and impact.** A 401 blocks session operations. A 404 can indicate an unavailable workflow or ticket. Missing evidence may reflect group permissions or low relevance.

**Diagnose.** Confirm the demo profile and original browser tab. Check the status code without copying authorization headers. Run the offline checks.

```sh
.venv/bin/python -m unittest tests.test_api.ApiTests.test_authentication tests.test_api.ApiTests.test_isolation_and_ticket_retry
```

**Recover and verify.** Return to the owning session if available. For an expired session, reset and select the intended profile. A new session cannot recover another session's workflows. Verify an existing permitted chat or **My Tickets** in a valid session. A Finance profile can read shared helpdesk content, while Engineering's `ENG004` is restricted.

**Prevent.** Account for the 24-hour expiry. Avoid clearing tab storage during diagnosis. Review parent document groups if results are unexpected. Never broaden permissions to fix relevance.

## Reliability improvements

These are production proposals beyond the current local demo.

| Measure | What it would improve |
|---|---|
| Backups | Encrypt PostgreSQL backups, retain transaction logs and rehearse point-in-time restores on an isolated server. Preserve source documents and model revisions separately. |
| Replication | Maintain a standby with compatible pgvector support. Monitor replication lag. Keep checkpoint reads and writes consistent on the primary. |
| Retries | Add jitter and a shared retry budget around transient failures. Preserve existing request IDs and respect provider cooldowns. |
| Monitoring | Alert on degraded health, pool saturation, model load failures, long-running workflows and rising 429/5xx rates. Exclude message content and tokens. |
| Failover | Rehearse promoting the standby, fencing the old primary against writes, reconnecting API workers and validating one saved workflow before resuming traffic. |
