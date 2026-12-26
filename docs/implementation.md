# Implementation guide

[Project overview](../README.md) · [Installation](#fresh-macos-installation) · [Workflow](#graph) · [REST API](#endpoints)

These notes follow the development phases. Run all commands from the repository root. Test counts in the Phase 12 report describe that evaluation run.

Employees often need guidance spread across departments. This local Python assistant searches 25 public GitLab documents, cites the original lines and lets a user challenge the answer, clarify the question or request simulated support. Department access is simulated.

**Already configured?** Skip ingestion. Follow the [two-terminal launch instructions](#phase-11--streamlit-chatbot), check the [nine endpoints](#endpoints) or run the [offline demo](#phase-12-verification-and-demo).

## Architecture

```mermaid
flowchart LR
    MD[Markdown and metadata] --> Load[Validate and chunk by heading]
    Load --> BGE[Local BGE small]
    BGE --> DB[(PostgreSQL 18 and pgvector)]
    UI[Streamlit] <-->|requests| API[FastAPI]
    API <-->|sessions and request IDs| DB
    API <--> Graph[LangGraph]
    Graph <-->|checkpoints and simulated tickets| DB
    Graph --> Search[Permission-filtered vector and full-text search]
    DB --> Search
    Search --> RRF[Reciprocal rank fusion]
    RRF --> Rank[BGE reranker]
    Rank --> Evidence[Authorized excerpts]
    Evidence --> Model[Groq GPT-OSS-20B]
    Model --> Validate[Validate structured answer and citations]
    Validate --> Graph
    Graph <-->|planning or allowed general guidance| Model
```

See the [agentic workflow](#graph) for feedback, clarification and escalation transitions.

## Fresh macOS installation

Only use the database creation steps on a new installation. With Homebrew installed, run from the project root.

```sh
brew install python@3.12 postgresql@18 pgvector
export PATH="$(brew --prefix postgresql@18)/bin:$PATH"
brew services start postgresql@18
psql -d postgres
```

In psql as the local administrator, set the password interactively.

```sql
CREATE ROLE knowledge_user LOGIN;
\password knowledge_user
CREATE DATABASE knowledge_db OWNER knowledge_user;
\connect knowledge_db
CREATE EXTENSION IF NOT EXISTS vector;
\q
```

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
```

Set DB_PASSWORD and, for live answers, GROQ_API_KEY locally in .env. Use the database defaults below. The initial model downloads need internet access. Run the following once for an empty database and fresh exports. Skip embedding generation if the matching export already exists.

```sh
python -m app.database.connection
python -m app.database.init_db
python -m app.ingestion.loader
python -m app.ingestion.chunker
python -m app.embeddings.embedder
python -m app.ingestion.store
python -m app.agent.checkpoints
python -m app.api.setup
```

## Phase 12 verification and demo

From the project root, run the offline script to replay 15 scenarios and the Streamlit workflow tests. It rewrites only the scripted results file. The expanded tests require initialized PostgreSQL, cached models and the matching chunk export.

```sh
source .venv/bin/activate
unset RUN_GROQ_INTEGRATION RUN_GROQ_QUALITY RUN_PHASE12_LIVE
python -m unittest discover
sh scripts/demo.sh
HF_HUB_OFFLINE=1 RUN_AGENT_DB=1 RUN_API_DB=1 RUN_DB_INTEGRATION=1 RUN_BGE_INTEGRATION=1 RUN_EMBEDDING_INTEGRATION=1 RUN_RETRIEVAL_INTEGRATION=1 python -m unittest discover
```

- [ ] Verify the database connection and the loader count of 25. Check the [stored records](#verify-in-psql) for 946 chunks with 384-dimensional vectors.
- [ ] Confirm offline tests and the scripted demo pass. Run the expanded checks if local fixtures are ready.
- [ ] Launch both servers, open [health](http://127.0.0.1:8000/health) and check the [chatbot](http://127.0.0.1:8501).
- [ ] For an optional live demo with approved Groq quota, select Employee, ask “Who can propose reverting a merge request at GitLab?”, expand Sources, compare ENG001 lines 18–19 and choose Yes.
- [ ] Start a new conversation. Ask “Can a personal-card equipment expense be reimbursed after 100 days?” Choose No and enter “Distinguish late approval from eligibility.” Answer any clarification, check the attempt number, request human support and compare the simulated ID with My Tickets.

The [final project report](../evaluation/evaluation_report.md) includes the rubric, timing breakdown and security checks. The previous 50-question reranked run reached 98% document Hit@5 and 88% evidence Hit@5. Final local tests passed 112 with three live tests skipped. All 15 scripted cases passed. Both live answers had valid citations but only partial factual support. Rate limits prevented live correction and escalation verification. Future work includes human quality review, broader evidence coverage and real identity and ticket integrations.

## Directory guide

| Directory | Purpose |
| --- | --- |
| `app/` | Python backend and FastAPI endpoints |
| `app/database/` | Access to PostgreSQL and pgvector |
| `app/ingestion/` | Load, chunk and import documents |
| `app/embeddings/` | Generate local BGE embeddings |
| `app/retrieval/` | Combine keyword and vector search, then rerank results |
| `app/agent/` | Run and resume the feedback-driven LangGraph workflow |
| `app/api/` | REST endpoints, demo sessions, validation and pooled database access |
| `app/llm/` | Build grounded Groq requests and validate citations |
| `app/rag/` | Run one permission-aware retrieval and answer attempt |
| `data/` | Store the original GitLab Markdown snapshot, metadata.json and LICENSE. |
| `evaluation/` | Measure search and answer quality against sample questions |
| `frontend/` | Provide a Streamlit interface |
| `tests/` | Check that individual components work as expected |
| `.venv/` | Keep this project's Python packages separate from other projects |

Empty `__init__.py` files mark directories as Python packages so their modules can be imported later. The empty `data/.gitkeep` lets Git track the data directory before it contains documents.

## Local setup

The initial environment uses Python 3.12.4. For a fresh checkout on macOS, run these commands from the project root.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
```

If the environment is already installed, run only `source .venv/bin/activate` in each new terminal. Run `deactivate` when finished.

## Dependencies and configuration

- `requirements.txt` lists the direct dependencies. `psycopg[binary]` provides a PostgreSQL driver with prebuilt binaries. `python-dotenv` can load local settings from a file.
- `.env.example` documents the planned database and model settings. When configuration is needed, copy it to `.env` and fill in secrets only in that local copy.
- `.gitignore` keeps local secrets, the virtual environment, Python caches and macOS metadata out of Git.

## Check your local database

From the project root, activate the environment and create a local configuration only if missing. The `-n` flag preserves an existing file.

```sh
source .venv/bin/activate
cp -n .env.example .env
```

Open `.env` locally. Confirm that `DB_HOST=localhost`, `DB_PORT=5432`, `DB_NAME=knowledge_db` and `DB_USER=knowledge_user`. For database-only checks, `GROQ_API_KEY` can stay empty. If PostgreSQL requires a password, enter it only in the local `DB_PASSWORD` field. Never commit or share this file. Exported environment variables take priority, even when empty.

```sh
python -m app.database.connection
```

The command checks the database and user against your settings without displaying them. It reads the installed versions so you can compare them with your setup. Patch versions can vary. A successful local run produced the following output.

```text
Connected. Database and user match the configuration.
PostgreSQL 18.7 (Homebrew), pgvector 1.0.0
Identical-vector cosine similarity: 1.000000
```

If the connection fails, check that PostgreSQL is running and that your shell settings and local file point to the intended database. If the extension check fails, confirm you selected the database where pgvector is enabled. The command changes no tables or authentication settings.

## How the code works

### app/config.py

- `Path` from `pathlib` locates the project root relative to this Python file. This keeps the location of `.env` independent of the terminal's working directory.
- `dotenv_values` from python-dotenv reads the file into a dictionary. Disabling interpolation keeps literal password characters such as `${...}` intact. The `os` module provides `os.environ`, the process environment.
- `load_settings()` merges both dictionaries, placing the environment last so it wins. It checks required text fields and converts the port to an integer from 1 to 65535.
- `dataclass` generates the initializer for `DatabaseSettings`, a named group of values. `frozen=True` prevents accidental reassignment. `field(repr=False)` hides the password from the usual object display. The password is still accessible to the driver, so keep it private.

### app/database/connection.py

- `DatabaseSettings` describes the input type. `load_settings` provides defaults when you call `get_connection()` without arguments. The check passes its settings directly so both steps use the same values.
- `psycopg` is the PostgreSQL driver. `get_connection()` calls its `connect` function with separate parameters and a five-second connection timeout. This timeout applies to connecting, not query execution.
- `test_connection()` uses a cursor to send SQL with `execute()` and read one result at a time with `fetchone()`. The driver binds the values supplied alongside the SQL to the `%s` placeholders. The extension's SQL name is `vector`.
- Each `with` block uses a context manager. Python runs cleanup when the block ends, even after an error. The inner block closes the cursor. The outer block commits on success or rolls back on failure and closes the connection.
- The check compares two copies of the fixed vector `[1,2,3]`. The pgvector operator `<=>` gives cosine distance. Subtracting that distance from 1 gives similarity. `isclose` from `math` allows small rounding errors around 1.
- `main()` handles failures without printing raw driver messages. The `sys` module provides `stderr` for errors and `exit()` to report success (0) or failure (1) to the shell. The `__main__` guard runs the check only when launched directly as a module.

### Unit tests

```sh
python -m unittest discover -v
```

- The configuration and connection tests use `unittest.TestCase` to group checks. Before each test, `setUp()` prepares isolated inputs. `patch` from `unittest.mock` temporarily replaces a value or function. `enterContext()` restores it after the test.
- `tests/test_config.py` uses `TemporaryDirectory` from `tempfile` and `Path` to create a disposable settings file. It isolates `os.environ` and checks file loading, environment priority, password hiding, invalid ports and missing user values.
- `tests/test_connection.py` imports the connection module and `DatabaseSettings` to exercise the real check with simulated inputs. It replaces `psycopg.connect` with a mock, which records calls and supplies pretend query results. `StringIO` from `io` captures output in memory. Tests cover success, incorrect identity, missing pgvector, incorrect similarity and safe handling of driver errors.

## Phase 3 — Load and validate documents

From the project root, use the existing virtual environment. The loader needs no database connection, credentials or network access.

```sh
source .venv/bin/activate
python -m app.ingestion.loader
python -m unittest discover -v
```

To run only the loader tests, use `python -m unittest tests.test_loader -v`. The tests in `tests/test_loader.py` use temporary copies of the snapshot. All validation failures are simulated on those copies.

### Snapshot layout

- `data/metadata.json` is a JSON list, one record per document. Each `relative_path` starts at `data/`, for example `knowledge_base/engineering/ENG001_workflow.md`.
- `data/knowledge_base/` contains five Markdown files in each of `engineering/`, `finance/`, `hr/`, `it_support/` and `accounts/`.
- `data/LICENSE` accompanies the snapshot. Keep it with the originals.
- `evaluation/golden_dataset.json` is reserved for evaluation and is never loaded as knowledge.

### How the loader works

In `app/ingestion/loader.py`, `load_documents()` reads the metadata in order. It returns a list of 25 `Document` objects only after all checks pass. Each object exposes `document_id`, `title`, `department`, the complete Markdown `content` and the original record in `metadata`. Access groups are preserved for later use.

1. `_validate_metadata()` checks for nonblank text in `document_id`, `title`, `department`, `relative_path`, `source_url`, `category` and `sha256`. It checks the department name and requires a nonempty `access_groups` list of nonblank strings.
2. `_resolve_path()` rejects absolute paths, parent traversal, links escaping the knowledge base, missing files and non-Markdown paths. The loader detects repeated IDs and resolved paths.
3. `_read_markdown()` checks the SHA-256 digest of the raw bytes against the original record and decodes UTF-8 without changing line endings. Empty and whitespace-only files fail.
4. `load_documents()` checks department counts, folder names and the complete set of Markdown paths on disk. Extra Markdown files also fail validation.
5. `main()` prints the total, department counts and validation result. Success returns exit code 0. The first failure prints a diagnostic to standard error and returns 1. If a checksum fails, compare the file with the original snapshot before retrying. Keep the original checksum intact.

## Phase 4 — Markdown-aware chunking

Run from the project root with the existing virtual environment.

```sh
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m app.ingestion.chunker
python -m unittest discover -v
RUN_BGE_INTEGRATION=1 python -m unittest discover -v
```

The first chunking run needs HTTPS access to Hugging Face to download only
[BAAI/bge-small-en-v1.5 tokenizer.json](https://huggingface.co/BAAI/bge-small-en-v1.5/resolve/main/tokenizer.json).
The loader checks its SHA-256 before using it. The file stays in
`.cache/bge-small-en-v1.5.json` for offline reuse. Importing the module downloads
nothing. No embedding weights are used. For an offline computer, copy that
same verified tokenizer file to the cache path before running the command.

The CLI validates the 25 originals and overwrites `data/processed/chunks.json`
with a UTF-8 JSON array. It prints department counts, token statistics and a
sample with metadata. Both the cache and export are ignored by Git. Regenerate
the export after changing inputs or chunk settings. The export contains the
original text and access metadata, so handle it like the source documents.
The evaluation dataset stays separate.

### Chunking decisions

- `markdown-it-py` locates top-level Markdown blocks, including tables, fenced
  code, ATX headings (H1–H6) and Setext headings. `split_markdown_sections()`
  uses a stack of heading levels. A new heading replaces any same-level or
  deeper headings. Heading-like text inside fences stays in the code block.
  Leading YAML between lines of three dashes is masked only during parsing.
  The preamble and unheaded documents use an empty heading path.
- `tokenizers` reads BGE's tokenizer definition. `get_tokenizer()` initializes it
  once per process. `count_tokens()` includes the special tokens. The chunk retains
  the exact excerpt. Phase 5 reserves space for the title and headings in the
  complete 512-token input.
- `chunk_document()` and `chunk_documents()` accept `chunk_size=500` and
  `overlap=100`. Size is a hard ceiling including two BGE special tokens,
  leaving at most 498 source tokens by default. Use an integer size of 3–512 and
  an integer overlap from zero up to one less than the source budget.
  For example, `chunk_documents(load_documents(), chunk_size=300, overlap=50)`
  returns an in-memory list with those settings.
- `_window()` prefers complete blocks, then lines, then token offsets for
  oversized lines. It checks the sliced text again because token boundaries
  can change. Overlap reuses a trailing span within a section and may shrink
  or disappear to keep blocks together or make progress. Separate sections
  never overlap. A parent heading immediately followed by a child can produce
  a short heading-only chunk. Oversized tables and code can span chunks.
- Each `Chunk` stores the full original metadata, including source URL and
  access groups. Permissions are not enforced here. `chunk_index` starts at
  zero per document. `line_start` and `line_end` are inclusive and start at one,
  including any trailing blank lines in the excerpt. Character offsets start
  at zero and allow exact reconstruction with
  `document.content[chunk.char_start:chunk.char_end]`.
- The ID combines document ID, character range and a SHA-256 digest of the
  excerpt. Identical input yields identical IDs across attempts. Earlier
  edits can shift later offsets and change IDs. A blank single document
  yields an empty list. Batch processing rejects missing coverage and repeated
  document IDs.

### Verification

`tests/test_chunker.py` uses a small offline tokenizer for unit tests. The
default suite skips the opt-in integration checks. Run the CLI before enabling
`RUN_BGE_INTEGRATION=1` so the test can compare the exported JSON with a fresh
run, check IDs and metadata, verify source ranges and coverage, and recount
tokens using BGE. The original snapshot produces 946 chunks with the default
settings, ranging from 5 to 500 tokens and averaging 184.61.

## Phase 5 — Local embedding generation

Tested on Apple Silicon with Python 3.12.4 and CPU inference. From the project root:

```sh
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
python -m app.ingestion.chunker
python -m app.embeddings.embedder
```

The chunker refreshes the human-readable chunk export. The embedder independently
runs the validated loader and chunker, so stale JSON cannot enter inference.
Neither command reads the evaluation dataset. Existing Phase 4 exports should
be regenerated because seven old inputs exceeded 512 tokens with context.
The corrected budget produces 946 chunks from the 25 originals.

The first run needs HTTPS access to Hugging Face. The public BGE snapshot
uses revision `5c38ec7c405ec4b44b94cc5a9bb96e735b38267a`. Its weights and tokenizer
files occupy about 137 MiB under `.cache/hub/`. No API key is required.
Once both tokenizer and model caches are populated, run offline with
`HF_HUB_OFFLINE=1 python -m app.embeddings.embedder`. Sentence Transformers
runs the model on PyTorch. Transformers supplies the model and tokenizer
interfaces, huggingface_hub manages the snapshot, and NumPy checks the results.

### Configuration

Use the variables in `.env.example` in your local `.env` or shell. Shell values
take priority. Database credentials are independent. No changes are required
for the defaults.

| Setting | Default | Meaning |
| --- | --- | --- |
| EMBEDDING_MODEL | BAAI/bge-small-en-v1.5 | Tested model. Any override must support the same dimensions and token budget. |
| EMBEDDING_DIMENSION | 384 | Required vector length |
| EMBEDDING_BATCH_SIZE | 32 | Lower for less memory use |
| EMBEDDING_DEVICE | cpu | Choose mps only on a compatible Mac |
| EMBEDDING_QUERY_INSTRUCTION | Represent this sentence for searching relevant passages: | Set to an empty string to disable for evaluation |

### Input and output

`EmbeddingModel` loads one model on first use and reuses it. `embed_documents`
accepts a list of unprefixed texts. `embed_query` adds the configured instruction
and one space for queries only. `embed_chunks` builds the exact input as
`"\n".join([chunk.title, *chunk.heading_path, chunk.content])`.
The model tokenizer counts the final input with special tokens and truncation
disabled. Oversized inputs fail with their ID before encoding. The original
chunk token count describes the excerpt with special tokens, excluding context.

Sentence Transformers batches inputs and returns vectors in input order.
Each float32 vector must contain 384 finite values and have L2 length near one.
The cosine similarity of two such vectors equals their dot product.
The CLI compares an Okta setup query with two illustrative passages. These
demo vectors are separate from the exported dataset.

`data/processed/embeddings.json` is a UTF-8 JSON array with one object per chunk:

| Key | Value |
| --- | --- |
| chunk | Original full chunk object, including ID, content, source lines, metadata and access groups |
| embedding | Array of 384 numbers computed in float32. JSON itself has no float precision type. |
| model | Configured model identifier |
| dimension | 384 |
| input_sha256 | SHA-256 hex digest of the exact UTF-8 embedding input including title and headings |

A temporary file in the destination directory is closed before replacing the
export atomically. A failed write leaves the previous export intact. Keep both
generated files private like the original documents. Git ignores them.
Hashes identify input text. Floating-point results can vary slightly by device.

### Tests

```sh
python -m unittest discover -v
RUN_EMBEDDING_INTEGRATION=1 python -m unittest tests.test_embedder -v
RUN_BGE_INTEGRATION=1 RUN_EMBEDDING_INTEGRATION=1 python -m unittest discover -v
```

Run the chunker before the full suite. The ordinary offline tests inject a fake
model. The opt-in real model test checks local CPU inference and the Okta
comparison. The tokenizer integration test verifies the regenerated chunk file.

## Phase 6 — PostgreSQL persistence

Use the existing PostgreSQL 18 database and Phase 2 settings. The server needs
the vector extension already enabled. The Python package pgvector provides
the psycopg adapter. Run from the project root with the existing export.

```sh
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m app.database.init_db
python -m app.ingestion.store
```

Initialization checks the configured database identity and installed extension,
applies `app/database/migrations/001_knowledge_base.sql` and checks the resulting
columns and constraints. Reruns preserve tables. If permissions are missing
or a schema differs, review the error with the database owner. These commands
do not change grants, authentication or extensions.

### Tables and permissions

- `documents` has one row per document ID with title, department, category,
  source URL, access groups, original SHA-256, JSONB metadata and timestamps.
  Use **documents.access_groups** as the authoritative permission source.
  The importer refreshes it from the validated document metadata on each run.
  Copied chunk metadata is a snapshot. Permission enforcement is outside Phase 6.
- `chunks` has one row per chunk ID. Its foreign key links each excerpt to
  one document. The row includes heading path, token count, inclusive line
  range, vector(384), model name, input hash, metadata including character
  offsets, and timestamps. A unique B-tree on (document_id, chunk_index)
  prevents repeated positions and supports lookups by document ID.
- A B-tree indexes department and a GIN index supports array operations on
  access groups. There is no approximate vector index. The cosine operator
  uses exact distances. If data grows, benchmark exact search first, then
  consider a separate migration with an HNSW index using vector_cosine_ops
  on chunks.embedding. Compare recall, latency and memory before adopting it.

### Safe reruns

The importer validates all 25 source files and rebuilds chunks in memory.
It checks `data/processed/embeddings.json` against those chunks and validates
the configured model name, input hashes, dimensions, finite values and norms.
It does not load embedding weights or generate vectors. An input hash covers
the text, not the vector bytes. Keep the export from a trusted generation run.

The transaction locks both tables against concurrent writers, rejects unexpected
document or chunk IDs, then upserts parents before children. On an ID conflict
it refreshes fields and updated_at, preserving created_at. Before committing,
it checks the stored rows and vectors against the input and computes one
self-similarity. Any error rolls back the import. If stale IDs are reported,
review them against the intended snapshot. No automatic deletion is performed.

### Verify in psql

Connect using your local database settings, for example
`psql -h localhost -p 5432 -U knowledge_user -d knowledge_db`. Run these
read-only checks. Expect 25 documents, five per department, 946 distinct
chunks with 946 vectors of dimension 384, zero orphans and similarity near 1.

```sql
SELECT d.department, count(DISTINCT d.document_id) AS documents,
       count(c.chunk_id) AS chunks
FROM documents d LEFT JOIN chunks c USING (document_id)
GROUP BY d.department ORDER BY d.department;

SELECT count(*), count(DISTINCT chunk_id), count(embedding),
       min(vector_dims(embedding)), max(vector_dims(embedding))
FROM chunks;

SELECT count(*) AS orphans FROM chunks c
LEFT JOIN documents d USING (document_id) WHERE d.document_id IS NULL;

SELECT 1 - (embedding <=> embedding) AS self_similarity
FROM chunks ORDER BY chunk_id LIMIT 1;
```

### Tests

```sh
python -m unittest discover -v
RUN_DB_INTEGRATION=1 python -m unittest tests.test_store -v
RUN_DB_INTEGRATION=1 RUN_BGE_INTEGRATION=1 RUN_EMBEDDING_INTEGRATION=1 python -m unittest discover -v
```

Offline tests need no database. PostgreSQL tests need temporary table permission.
They shadow both public tables with temporary tables and force rollback.
The full suite also runs the earlier tokenizer and model checks. It needs
the Phase 4 chunk artifact and BGE cache or download access.

## Phase 7 — Hybrid retrieval and reranking

Start with the populated Phase 6 database. From the project root:

```sh
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m app.database.init_db
python -m app.retrieval.retriever --query "Who can propose reverting a merge request at GitLab?" --groups employee
python -m app.retrieval.retriever --query "Okta" --groups employee --department it_support --mode keyword --no-rerank --top-k 3
python -m app.retrieval.retriever --query "annual leave" --groups employee hr --mode vector --no-rerank
```

Initialization adds the English content GIN index in migration 002. Existing
vectors are reused. The first reranked search downloads roughly 1.14 GB from
Hugging Face into the ignored .cache/hub directory. After caching both models,
set HF_HUB_OFFLINE=1 for offline inference. Model loading or inference errors
propagate. Use --no-rerank explicitly for a baseline. CLI latency includes
initial model loading in a new process.

### Search API

```python
from app.retrieval.retriever import retrieve

hits = retrieve("Okta setup", authorized_groups=["employee"],
                department=None, mode="hybrid", top_k=5,
                vector_k=20, keyword_k=20, rrf_k=60,
                rerank_k=10, use_reranker=True, seen_chunk_ids=set())
```

The result list contains original excerpts, IDs, headings, source URL and lines,
metadata and individual scores. An absent score is None. Blank queries raise
ValueError. Empty permissions return no results. CLI groups simulate trusted
application input for this PoC. They do not authenticate a user. Both SQL
paths require overlap with documents.access_groups before ranking and limiting.
An optional department further restricts that set. Only those candidates reach
the local cross-encoder.

1. Vector mode uses the Phase 5 query instruction and checks the eligible
   embedding model identifiers. It orders by exact cosine similarity (one
   minus pgvector cosine distance). Lexical mode uses English websearch_to_tsquery,
   matching against to_tsvector of the chunk content. Plain terms are combined
   with AND. Stop-word-only searches have no lexical matches. ts_rank_cd rewards
   cover density, including the proximity of matching terms. BM25 uses corpus
   document frequency, saturating term frequency and document-length normalization.
   The two scores are different. SQL ties use chunk ID.
2. Hybrid mode adds 1/(60 + one-based rank) for each list containing the chunk,
   once per list. Missing ranks contribute zero. Fusion ties use chunk ID.
   Supplying seen_chunk_ids moves previously seen results behind up to two nearby
   unseen results before candidate selection. They can still win on reranking.
3. Reranking defaults on for all modes. The local BAAI/bge-reranker-base
   sequence classifier jointly scores the query and each contextual passage.
   It uses batches of eight on CPU. Its own tokenizer retains the query and
   returns all overflow windows of the passage with up to 48 tokens of overlap.
   The highest raw logit represents the original chunk. Logits are not probabilities.
   The final output is capped by top_k and the available reranked candidates.
   A query that leaves no passage budget fails explicitly.

### Evaluation and tests

```sh
python -m evaluation.retrieval
python -m unittest discover -v
RUN_DB_INTEGRATION=1 RUN_RETRIEVAL_INTEGRATION=1 RUN_BGE_INTEGRATION=1 RUN_EMBEDDING_INTEGRATION=1 python -m unittest discover -v
```

The evaluation uses 50 questions and each supplied role, with no department
hint. Only question text goes to models. The golden answers stay out of the
database. Metrics use the first five chunks. Recall measures the fraction of
expected document IDs present. Hit rate counts queries with any expected
document. MRR averages the reciprocal of the first matching chunk position,
or zero for a miss. Evidence requires the correct document and coverage of
the anchor line, falling back to line-range overlap if no anchor is provided.
Mean latency includes database connections and excludes one warm-up per mode.

| Local CPU run | Recall@5 | Hit@5 | MRR@5 | Evidence@5 | Mean ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Vector | .94 | .94 | .92 | .82 | 40.92 |
| Keyword | .28 | .28 | .28 | .24 | 9.88 |
| Hybrid | .94 | .94 | .92 | .84 | 41.33 |
| Hybrid reranked | .98 | .98 | .98 | .88 | 1239.56 |

Every question has one expected document, so recall equals hit rate. All are
answerable. This benchmark does not measure abstention or answer quality.
The separate SQL tests exercise restricted and permitted fixtures in temporary
tables with forced rollback. Real model tests need the populated database.

## Phase 8 — Single-attempt grounded answers

Use the populated Phase 6 database and Phase 7 retrieval models. From the
project root, activate the environment and install the official Groq SDK and
Pydantic along with the existing dependencies.

```sh
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
```

Keep your existing local `.env`. Add missing entries from `.env.example`
and enter your key privately. Shell settings take priority. Never commit
the key. Reading the database and running offline tests require no Groq key.

| Variable | Default or purpose |
| --- | --- |
| GROQ_API_KEY | Private key, checked when a request is made |
| GROQ_MODEL | openai/gpt-oss-20b |
| GROQ_TEMPERATURE | 0.2 |
| GROQ_MAX_COMPLETION_TOKENS | 800 reserved output tokens |
| GROQ_TIMEOUT_SECONDS | 30 seconds per SDK request |
| GROQ_CONTEXT_TOKENS | 2000 estimated total tokens including output |

### Live CLI

These commands send the question and selected source excerpts to Groq and
consume quota. Use only data approved for external processing. The CLI groups
simulate trusted application input. Production deployments must derive groups
from a verified identity.

```sh
python -m app.rag.service --question "Who can propose reverting a merge request at GitLab?" --groups employee --department engineering --top-k 3
python -m app.rag.service --question "What should I have ready before importing Okta Verify on a Mac?" --groups employee --department it_support --top-k 3
```

### Request and response

1. `app.rag.service.answer_question` runs one hybrid, reranked retrieval.
   SQL checks parent document groups. The service checks those projected
   permissions and the optional department again. No eligible evidence means
   a local insufficient_evidence result without an API request.
2. `AnswerGenerator.generate_answer` accepts preauthorized results only.
   `build_context` skips duplicate chunks and overlapping lines, gives preference
   to question terms and policy conditions, and joins adjacent selected lines
   in source order. Whole lines that cannot fit are skipped. A small budget
   may omit context. Python retains the original URLs, document and chunk IDs,
   headings and exact source ranges. Only local labels and excerpt text go
   into the sources array. The strict schema limits citations to those labels.
3. `request_for` separates the fixed system policy from untrusted input.
   The initial 2,000-token budget reserves 800 for output, leaving approximately
   1,200 for the complete input. Set both variables in `.env` to tune this.
   The offline estimate counts one token per three ASCII bytes (rounded up),
   one per non-ASCII UTF-8 byte, and 64 for framing. It covers serialized
   messages, history, evidence, parameters and JSON schema. This conservative
   English-prose heuristic can underestimate dense code or unusual text.
   Each earlier model answer is quoted up to 240 characters in grounded
   follow-ups. Full answers remain in checkpoints. Over-budget plans use
   the original question. Without fitting evidence the assistant abstains.
4. `GroqClient` lazily reuses the SDK client. The request uses
   [strict JSON schema](https://console.groq.com/docs/structured-outputs).
   Changing models requires compatible strict-output support. SDK retries
   are disabled. Up to two transport retries with backoff handle timeouts,
   network failures, HTTP 408, 429 and server errors. These may consume quota.
   HTTP 400 and authentication failures stop without transport retries.
   Grounded generation starts with strict JSON Schema and uses low reasoning
   effort on GPT-OSS 20B. One correction is allowed when retries are enabled.
   A local validation error keeps the strict schema. A provider
   `json_validate_failed` error switches only the correction to JSON object
   mode. Both use the same authorized excerpts, strict local Pydantic model,
   status rules and citation checks. The candidate_present flag is diagnostic only.
   The rejected text is never included in logs or the correction prompt.
   A persistent JSON validation failure returns HTTP 502.
   Run `python -m unittest tests.test_llm_requests` for offline SDK serialization
   and JSON Schema checks. Only a live test can confirm provider acceptance.
5. `validate_answer` parses the response with Pydantic. Allowed statuses are
   answered, insufficient_evidence and clarification_required. The last
   requires a clarification question. Answered responses require citations.
   Python resolves only IDs actually included in this request, checks any
   inline references against the list and supplies the citation metadata.
   Citation identity does not prove factual support. Instructions and schema
   validation reduce risk but cannot guarantee prompt injection resistance.

`AnswerResult` includes the knowledge_base type, model, retrieval IDs, resolved
citations, answer, status, optional clarification, generation latency, retrieval
latency (both in seconds) and token counts when reported. Only cited excerpts
have citation records. Model errors are distinct from insufficient evidence.

### Tests

```sh
# Offline, no Groq quota
python -m unittest discover -v
python -m unittest tests.test_grounded -v

# Explicit opt-in only. Uses two public questions and disables retries.
RUN_GROQ_INTEGRATION=1 python -m unittest tests.test_groq_live -v
```

The live test requires the configured key and local PostgreSQL database.
It verifies the retrieved fields against public GitLab originals before
submission. It never sends the golden evaluation set. Unset the opt-in
flag after testing if you exported it in your shell.

### Phase 8.1 — Conditional answers and optional follow-up context

The generator asks for a qualified conclusion, the rule and its exceptions,
and an independent check of eligibility. It can return Markdown inside the
existing answer string. Citations still resolve against current sources only.

Pass any of these optional keyword arguments to
`AnswerGenerator.generate_answer(question, retrieved_chunks, ...)`:
`previous_answer`, `original_question`, `dissatisfaction_reason`, `clarification`.
Supply only context authorized for the current user and approved for Groq.
The fields are untrusted conversation data, count toward the request budget,
and do not persist between calls. No retry workflow or history store is added.

Run `python -m unittest tests.test_answer_quality -v` offline. These tests
check request instructions, data isolation, budgeting and Markdown/citation
handling. They cannot prove model reasoning. The optional command
`RUN_GROQ_QUALITY=1 python -m unittest tests.test_answer_quality.PolicyQuality -v`
uses two live requests with fixed public policy excerpts and no retries.
It tests generation independently of retrieval. Semantic checks use wording
and citation heuristics. Review actual answers as well as test outcomes.

## Phase 9 — Feedback-driven Agentic RAG

Use the existing populated database, local BGE models and private Phase 8
Groq configuration. No re-ingestion or embedding generation is required.

```sh
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m app.agent.checkpoints
python -m app.agent.service --user demo --session local --groups employee
```

The setup command explicitly calls PostgresSaver.setup() and applies
`003_support_tickets.sql`. It reuses the existing psycopg connection settings
with autocommit, dict rows and prepare_threshold=0. Run it before first use
and after checkpointer upgrades. It does not initialize the knowledge tables.
The CLI uses the live Groq API and can consume quota. Use only approved data.
The first answer uses one grounding request. Later attempts also use a query
planning request. A clarification can cause fresh retrieval and generation.
The Groq wrapper may retry transient transport failures within a request.
With retries enabled, a reference or generated JSON error as described above can trigger
one extra generation using the same authorized excerpts, subject to the context
budget. This may consume additional quota. Both generations use the same strict
validation. A rejected answer returns HTTP 502 without advancing the RAG counter.

Enter a question and keep the printed workflow ID. Type `yes`, `no` (optionally
followed by a reason at the next prompt), or `human`. At a clarification prompt
enter a short answer or type `human`. Leave a paused workflow with Ctrl+C.
Resume using the same identity, session and groups:

```sh
python -m app.agent.service --user demo --session local --groups employee --resume QUESTION_UUID
```

Use `--department finance` on a new question to restrict all its searches.
An interrupted operation can be inspected with --resume and retried explicitly
by adding --retry-failed. This may repeat an external call if the process
crashed after sending it. There is no exactly-once guarantee for Groq.

### Graph

[Mermaid exported from the compiled StateGraph](../app/agent/workflow.mmd)

```mermaid
flowchart TD
    Start --> Direct
    Direct --> Ground
    Corrective --> Ground
    Advanced --> Ground
    Ground -->|answer or insufficient evidence| Feedback
    Ground -->|missing fact| Clarify
    Feedback -->|yes| Resolved
    Feedback -->|no after 1 or 2| Plan
    Plan -->|after 1| Corrective
    Plan -->|after 2| Advanced
    Plan -->|missing fact| Clarify
    Clarify -->|resume same attempt| Search[Retrieve at current tier]
    Search --> Ground
    Feedback -->|no after 3| Eligible
    Eligible -->|allowed| General
    General -->|labelled guidance| Feedback
    Eligible -->|uncertain or restricted| Ticket
    General -->|unsafe or empty| Ticket
    Feedback -->|human or no after guidance| Ticket
    Clarify -->|human| Ticket
```

`AgentState` holds serializable identity and question IDs, current queries,
selected evidence, seen IDs, validated answers and citations, attempt and
conversation history, clarification, feedback, status and ticket information.
Clients, database handles and settings stay outside state. Every new question
gets a fresh UUID as its LangGraph thread ID.

| Strategy | Vector | Keyword | Rerank | Combined evidence |
| --- | ---: | ---: | ---: | ---: |
| Direct, original question | 20 | 20 | 10 | 5 |
| Corrective, original plus refinement | 30 | 30 | 15 | 7 |
| Advanced, focused subquestions | 40 | 40 | 20 | 8 |

Query planning analyzes the prior answer, retrieved IDs, feedback and original
intent using structured Groq output. Advanced retrieval defaults to at most
three subqueries (configure max_subqueries from 1 to 5). Candidate limits are
per search. The selection interleaves results with previous authorized evidence,
deduplicates by ID and caps the combined list. Phase 7 downweights seen evidence.
Phase 8.1 budgets one combined request and resolves citation IDs against that
request alone. Prior answers and feedback provide context, never evidence.

Only a completed grounded answer or a labelled insufficient-evidence response
increments the counter. A single focused clarification is allowed per question.
A repeated need for clarification produces an insufficient-evidence response.
Feedback and clarification nodes call interrupt() before processing input.
On resume LangGraph re-enters only the interrupt node, with the caller's
validated reply supplied via Command(resume=...). No search, API call or ticket
write precedes an interrupt in those nodes. Python routes the next step.

### Reusing the service

```python
from app.agent.service import Identity, postgres_workflow
from app.database.connection import get_connection

who = Identity("demo", "local", ("employee",))
with get_connection() as conn:
    workflow = postgres_workflow(conn, max_subqueries=3)
    view = workflow.start(who, "What is the expense claim deadline?")
    # Return view to the caller. Wait for actual user input before resuming.
```

On the next request, reconstruct the workflow on a dedicated connection,
obtain the current identity from the trusted application, and call
`workflow.resume(who, question_id, event_id, payload)`. Use the event_id from
the displayed view's request. Read a paused view with `workflow.view(who, question_id)`.
Feedback payloads are {"action":"yes"}, {"action":"no"}, {"action":"human"}
or {"action":"no","category":"incomplete","reason":"Explain the exception"}.
Optional categories include incomplete, incorrect, unclear, not_relevant,
more_steps and other. Clarification accepts {"action":"clarify","text":"A desk"}
or a human request. Unknown fields, including user-supplied permissions, fail.

Session, user and groups must match. The service rechecks access to prior
evidence against current parent documents before continuing. Changed access
requires a new workflow. A PostgreSQL advisory lock serializes transitions
per question and event IDs prevent stale responses replaying a transition.
The demo flags simulate identity. They are not authentication. Keep the
checkpointer and raw graph private. Checkpoints contain text, evidence and
feedback. Restrict database access, plan retention and never enter secrets.

### Fallback and simulated tickets

Only a third negative response can open the general path. Public definitions
and technical questions can qualify even with a department selected. Workplace
questions such as "What do GitLab employees use Okta for?" are generalized
before generation. The separate prompt receives only the public question.
The original question and clarification determine the public topic and symptom.
For example, a failed GitLab VPN connection can receive general connection
checks even if feedback mentions an unrelated expense answer. Mixed requests
receive the public portion and an explicit note about unverified company details.
No retrieved passages, prior answers or feedback are included in the guidance
prompt. Requests for restricted information, policy-only decisions or unsafe
actions go to simulated support. General AI guidance is labelled as unverified.
It has no company citations, leaves the RAG count at
three and gets its own feedback pause. This conservative filter will reject
some safe questions and cannot certify model correctness.

Explicit human requests at either pause skip further generation. Tickets use
a unique question ID and store the original question, identity, escalation
reason and limited attempt summaries with document IDs. The selected department
takes priority, then simple topic rules. Ambiguous cases receive simulated_triage.
No emails, notifications or real support requests are sent.

### Phase 9 tests

```sh
python -m unittest discover -v
python -m unittest tests.test_agent -v
RUN_AGENT_DB=1 python -m unittest tests.test_agent_postgres -v
```

Keep all Groq opt-in flags unset. Offline tests use InMemorySaver, fake
search and fake structured responses with the real generator and citation
validator. The expense scenario checks the source lines in FIN004 and ACC002.
It tests evidence flow and scripted corrections, not live model reasoning.
After setup, the PostgreSQL tests shadow persistent tables with isolated
temporary tables. They test a fresh saver on the same database session,
ticket deduplication and revoked access without making Groq calls.

## Phase 10 — Local FastAPI backend

Start with the populated Phase 6 database, Phase 7 indexes and configured Phase 8
Groq key. From the project root:

```sh
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
python -m app.agent.checkpoints
python -m app.api.setup
python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

The two setup commands are rerunnable. They initialize checkpoints, simulated
tickets and migration 004 session/request tables. No document import is needed.
Keep the demo bound to loopback. Stop it with Ctrl+C. The alternative command
`python -m app.api.main` reads API_HOST and API_PORT from the environment
or .env. Explicit Uvicorn command-line flags set their own host and port.

Open [Swagger UI](http://127.0.0.1:8000/docs) or
[OpenAPI JSON](http://127.0.0.1:8000/openapi.json).
In Swagger, expand POST /api/v1/sessions, select **Try it out**, enter
`{"profile":"employee"}` and execute. Copy the returned session_token into
**Authorize** as the raw value. Outside Swagger send it only in the
Authorization header with the Bearer scheme. Never put it in a URL.

### Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| GET | /health | Check database, vector extension, table readiness and Groq configuration without an inference request |
| POST | /api/v1/sessions | Create a demo identity and issue its token once (201) |
| POST | /api/v1/chat | Start a new question, returning at the first pause |
| GET | /api/v1/chat/{workflow_id} | Restore the authorized current state, pending action and visible history |
| POST | /api/v1/chat/{workflow_id}/feedback | Submit a strict boolean satisfied and optional reason |
| POST | /api/v1/chat/{workflow_id}/clarification | Answer the current clarification |
| POST | /api/v1/chat/{workflow_id}/escalate | Request a simulated ticket at either pause |
| GET | /api/v1/tickets | List simulated tickets for this session |
| GET | /api/v1/tickets/{ticket_id} | Inspect a ticket owned by this session |

Only health, session creation and documentation are public. Demo profiles
are employee, engineering, finance, hr, it_support and accounts. Department
profiles receive employee plus their named group. Session IDs are public
identifiers, not authentication credentials. The server issues a random
32-byte opaque token, stores only its SHA-256 hash and checks expiration
after 24 hours. The session and workflow survive process restarts within
that period. A new token for the same profile creates a separate session.
Anyone with local access can choose a demo profile. Never use this as SSO.

### HTTP examples

The following Python example uses HTTPX and keeps the token in memory.
Chat and negative feedback can use real Groq quota. Do not submit sensitive
data. Only execute the actions the user has explicitly selected.

```python
from uuid import uuid4
import httpx

client = httpx.Client(base_url="http://127.0.0.1:8000/api/v1/", timeout=180)

def post(path, body):
    response = client.post(path, json=body)
    response.raise_for_status()
    return response.json()

session = post("sessions", {"profile": "employee"})
client.headers["Authorization"] = "Bearer " + session["session_token"]
body = {"question": "How do I import Okta Verify on Mac?",
        "department": "it_support", "request_id": str(uuid4())}
view = post("chat", body)
path = "chat/" + view["workflow_id"]
print(view["answer"], view["pending_action"])
```

Example response excerpt with illustrative IDs and abbreviated content:

```json
{
  "workflow_id": "3e1546cb-9c03-4430-807b-5e39240a74fb",
  "question_id": "3e1546cb-9c03-4430-807b-5e39240a74fb",
  "answer_type": "knowledge_base",
  "answer_status": "answered",
  "rag_attempt_count": 1,
  "max_rag_attempts": 3,
  "workflow_status": "awaiting_feedback",
  "pending_action": "feedback",
  "feedback_action_id": "b3104c29-68e1-4407-9630-c35be6595b3f",
  "clarification_question": null,
  "ticket_id": null
}
```

The full response also includes session ID, question, answer, citations,
history, optional ticket and latency_ms (operation time, excluding network
and authentication). For each pause, use the latest feedback_action_id.
Generate a new request_id per user action and keep the identical body for
any network retry. Choose one applicable action from the examples below.

```python
# Restore after refresh with the same bearer token and saved workflow ID.
view = client.get(path).raise_for_status().json()

def action_body():
    return {"feedback_action_id": view["feedback_action_id"], "request_id": str(uuid4())}

# If the user rejects an answer. For acceptance, send satisfied=True.
feedback = {**action_body(), "satisfied": False, "reason": "Please explain the prerequisites."}
view = post(path + "/feedback", feedback)

# Only after the user responds to a pending clarification.
if view["pending_action"] == "clarification":
    clarification = {**action_body(), "clarification": "I use macOS."}
    view = post(path + "/clarification", clarification)

# If the user explicitly chooses simulated assistance while paused.
ticket = post(path + "/escalate", action_body())
details = client.get("tickets/" + ticket["ticket_id"]).raise_for_status().json()
print(details["status"], details["assigned_department"], details["confirmation"])
client.close()
```

A future UI should branch on pending_action. Show the satisfaction controls
for feedback, a text box for clarification, and a support button for either.
While awaiting clarification, the previous completed answer may still be
present. Display the clarification_question as the active prompt. Stop when
resolved or escalated. On failed, inspect the workflow before deciding how
to recover. There is no automatic API retry of failed graph steps.
After an initial validation failure or rate limit, select **Retry answer**
in the same session. The frontend repeats the original question and request ID
with `X-Retry-Failed: 1`. The backend checks identity and the request fingerprint
before resuming a failed initial step. A new question gets a separate ID.
After HTTP 429 on negative feedback, wait for quota to reset and select
**Retry same request** in the same session. The original matching request
can resume the rate-limited node without resubmitting feedback. Keep the
pending action open until retry. Refreshing or closing the page may lose it.

### Execution and safety

Synchronous handlers run in worker threads. Lifespan owns a four-connection
psycopg pool. Each connection reuses its own compiled workflow and PostgreSQL
saver. Existing BGE model caches are shared within the process. Each chat
operation waits for one workflow transition, then releases the connection
before human input. LangGraph owns all routing, count changes, permissions,
citations and escalation. Session-scoped ticket responses omit attempt
summaries. Conversation responses expose only user-visible text and citations.

The server claims each session/request UUID in PostgreSQL before model work.
Identical completed retries read the latest authorized state, which may have
advanced since the original response. Concurrent requests, reused IDs with
different bodies, and stale actions can return 409. The existing graph lock
and event check also protect simultaneous actions with distinct request IDs.
A failed or interrupted reservation stays reserved to avoid replaying a costly
call. Refresh by workflow ID when available. A crash before recording that ID
can require manual reconciliation. The demo has no automatic record cleanup.

Errors include 400 for a mismatched action, 401 for missing or expired tokens,
404 for inaccessible workflows or tickets, 409 for conflicts, 422 for invalid
inputs, 429 for provider throttling and 503 for dependency failures. The
health endpoint checks configuration and schema availability. It cannot
confirm API key validity or the availability of remote inference.

Local CORS origins default to http://localhost:8501 and http://127.0.0.1:8501.
Set API_ALLOWED_ORIGINS to a comma-separated local list. API_MAX_QUESTION_LENGTH
and API_MAX_FEEDBACK_LENGTH default to 2000 and 1500 characters respectively
and can be reduced. Clarifications use the feedback limit. Local models can
impose shorter token limits. Protect PostgreSQL checkpoints, which contain
questions, evidence and user feedback.

### Tests

Leave Groq test flags unset. Run the default offline suite or the API tests:

```sh
python -m unittest discover -v
python -m unittest tests.test_api -v
RUN_API_DB=1 python -m unittest tests.test_api_postgres -v
RUN_API_DB=1 RUN_AGENT_DB=1 RUN_DB_INTEGRATION=1 python -m unittest discover -v
```

The API integration test requires setup and PostgreSQL temporary-table
privileges. It replaces the app and saver while keeping temporary session,
request, ticket and checkpoint tables alive on a single database connection.
These tests use fake generation and do not download models.

## Phase 11 — Streamlit chatbot

Use the existing populated Phase 10 database and backend configuration.
Run these commands from the project root in two terminals.

**Terminal 1 — FastAPI**

```sh
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 — Streamlit**

```sh
source .venv/bin/activate
python -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

Open [the chatbot](http://127.0.0.1:8501) and select a simulated profile.
Check [backend health](http://127.0.0.1:8000/health) if disconnected. The
frontend uses the loopback API on port 8000. Chat, negative feedback and
clarification can consume Groq quota. No database or model credentials are
needed in Streamlit.

Select an optional department before asking. Read the answer and expand
Sources. Choose Yes to resolve or enter an optional reason before choosing
No. Respond to clarification prompts or request simulated support. My Tickets
lists the current session's tickets. New conversation keeps that session.
Changing profiles, resetting the session or losing the Streamlit connection
can discard the token and access to the prior session. Refresh inside Chat
reloads the current workflow without generating another answer.

The client keeps pending operations in Streamlit session state. Retry same
request preserves the request UUID and action ID. An interrupted backend
reservation may require manual recovery. Earlier citation details are
retained only within the active Streamlit session.

Run the mocked HTTP and Streamlit tests without Groq or a running backend:

```sh
python -m unittest tests.test_frontend tests.test_final_ui
```
