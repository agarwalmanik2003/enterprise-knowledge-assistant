# Enterprise Knowledge Assistant

A feedback-driven RAG chatbot that answers workplace questions from 25 public GitLab handbook documents across Engineering, Finance, HR, IT Support and Accounts. Each grounded answer links to the source passages and their original line numbers.

[Local setup](docs/implementation.md#fresh-macos-installation) · [API reference](docs/implementation.md#endpoints) · [Evaluation report](evaluation/evaluation_report.md)

## Architecture

```mermaid
flowchart LR
    UI[Streamlit] <--> API[FastAPI]
    API <--> G[LangGraph]
    G <--> DB[(PostgreSQL + pgvector)]
    G --> R[Hybrid search] --> B[BGE reranker]
    B --> L[Groq] --> V[Citation validation] --> G
```

The ingestion pipeline splits Markdown by heading and embeds 946 passages locally with BGE. At query time, PostgreSQL filters documents by access group before vector and full-text search. Reciprocal rank fusion combines the rankings, and a local reranker selects evidence for GPT-OSS-20B. Python validates source IDs and attaches citations.

<a id="graph"></a>

## How feedback changes the answer

1. **Search the handbook.** The user can inspect citations, accept the answer or explain what is missing.
2. **Refine the search.** LangGraph can rewrite the query, ask for clarification and broaden retrieval over a maximum of three knowledge-base attempts.
3. **Offer a next step.** Eligible questions can receive clearly labelled General AI guidance with its own feedback prompt. Users can request simulated human support at any feedback or clarification step.

PostgreSQL checkpoints preserve progress between turns. [View the full workflow](docs/implementation.md#graph).

## Retrieval results

The [50-question benchmark](evaluation/golden_dataset.json) measured whether the expected document and evidence line appeared in the top five passages.

| Method | Document Hit@5 | Evidence Hit@5 | Mean search time |
| --- | ---: | ---: | ---: |
| Hybrid search | 94% | 84% | 41 ms |
| Hybrid search with reranking | 98% | 88% | 1,240 ms |

Reranking found the expected document for 49 of 50 questions at a higher CPU cost. These scores measure retrieval. Both live answers reviewed in the [evaluation report](evaluation/evaluation_report.md#rubric-and-findings) had valid citations but only partial factual support.

## Run locally

**First run:** Follow the [macOS installation guide](docs/implementation.md#fresh-macos-installation) to set up Python 3.12, PostgreSQL 18, pgvector and the knowledge base. Configure database credentials and a Groq API key in a local copy of [`.env.example`](.env.example).

From the project root, start each service in a separate terminal.

**FastAPI** · [Interactive API docs](http://127.0.0.1:8000/docs)

```sh
.venv/bin/python -m uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

**Streamlit** · [Open the chatbot](http://127.0.0.1:8501)

```sh
.venv/bin/python -m streamlit run frontend/app.py --server.address 127.0.0.1 --server.port 8501
```

Try asking *“Can I claim an equipment expense after 100 days?”* Then choose **No** and ask how late approval differs from reimbursement eligibility.

## Offline tests

With dependencies installed, run the default suite without live Groq calls. Integration tests are opt-in.

```sh
.venv/bin/python -m unittest discover
```

**Demo boundaries:** Profiles and support tickets are simulated. Live generation sends selected excerpts and question context to Groq. Use public sample data only. See the [source metadata](data/metadata.json) and [GitLab license](data/LICENSE).
