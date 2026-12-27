# Nexus architecture

[Deployment](DEPLOYMENT_GUIDE.md) · [Troubleshooting](TROUBLESHOOTING_RUNBOOK.md) · [Evaluation](../FINAL_EVALUATION.md)

**Interview summary.** Nexus searches 25 public GitLab documents across five departments. PostgreSQL finds relevant passages, local models rank them, and Groq generates a cited answer. LangGraph uses feedback to decide whether to refine the search, ask a question, offer general guidance or record a simulated ticket.

## System map

```mermaid
flowchart TB
    subgraph UI["Clients"]
        React["React + TypeScript<br/>Vite proxy · 5173"]
        ST["Streamlit · 8501"]
    end
    subgraph Backend["Python backend"]
        API["FastAPI + Pydantic · 8000"]
        Graph["LangGraph workflow"]
        Search["Hybrid search<br/>BGE embeddings + reranker"]
        Answer["Context builder + Groq client<br/>Response and citation checks"]
    end
    subgraph Data["PostgreSQL · 5432"]
        KB[("Documents + chunks<br/>pgvector + full-text index")]
        State[("Sessions + request IDs<br/>Checkpoints + tickets")]
    end
    Files["Markdown + metadata"] --> Ingest["Offline Python ingestion"]
    Ingest --> KB
    React <-->|HTTP JSON| API
    ST <-->|HTTP JSON| API
    API <--> Graph
    API <-->|Sessions and tickets| State
    Graph <-->|Save and resume| State
    Graph <-->|Queries and evidence| Search
    Search <-->|SQL via Psycopg| KB
    Graph <-->|Generate or plan| Answer
    Answer <-->|HTTPS| Groq["Groq · openai/gpt-oss-20b"]
    classDef client fill:#e6f6f3,stroke:#14766d,color:#104740
    classDef storage fill:#edf2ff,stroke:#4963a4,color:#233868
    class React,ST client
    class KB,State storage
```

The two storage boxes are groups of tables in **one database**. The Python components run inside the API process during chat. Ingestion is a separate command-line job. Only the backend needs database and Groq credentials.

## 1. Prepare the knowledge base

```mermaid
flowchart LR
    D["25 Markdown files<br/>metadata.json"] --> L["Validate<br/>loader.py"]
    L --> C["Split by heading<br/>chunker.py"]
    C --> E["Embed locally<br/>embedder.py"]
    E --> J["embeddings.json"]
    J --> S["Validate and persist<br/>store.py"]
    C -. Current chunks .-> S
    S --> P[("PostgreSQL")]
```

1. [Loader](../app/ingestion/loader.py) checks paths, unique IDs, required metadata, SHA-256 hashes and exactly five documents per department. The golden dataset stays in evaluation.
2. [Chunker](../app/ingestion/chunker.py) preserves headings and source lines. It targets 500 tokens with up to 100 tokens of overlap within sections and reserves space for the title, headings and special tokens within 512 tokens.
3. [Embedder](../app/embeddings/embedder.py) uses local BGE-small-en-v1.5 to produce normalized 384-number vectors. The evaluated snapshot produced 946 chunks.
4. [Store](../app/ingestion/store.py) recreates the chunks, validates the export against them and calls the [repository](../app/database/repository.py) to insert or update and verify records in one transaction. Both commands call the loader and chunker. The separate `chunks.json` export is optional.

## 2. Follow one question

```mermaid
sequenceDiagram
    participant UI as React or Streamlit
    participant API as FastAPI
    participant G as LangGraph
    participant R as Local retrieval
    participant DB as PostgreSQL
    participant L as Groq
    UI->>API: POST /api/v1/sessions with demo profile
    API->>DB: Store token hash and profile
    API-->>UI: Session ID and bearer token
    UI->>API: POST /api/v1/chat with question and request ID
    API->>G: Start workflow with verified session groups
    G->>R: Search for permitted passages
    R->>DB: Cosine search, then full-text search
    DB-->>R: Ranked candidates
    R-->>G: Fused and reranked chunks
    alt Usable evidence
        G->>L: Instructions, question and selected excerpts
        L-->>G: Structured answer and source IDs
        G->>G: Validate IDs and attach source metadata
    else Empty context
        G->>G: Record insufficient evidence locally
    end
    G->>DB: Checkpoint state and pending action
    G-->>API: Workflow view
    API-->>UI: Answer, citations, attempt count and pending action
```

- **Clients.** React uses [useChat](../frontend-react/src/useChat.ts) and [Fetch](../frontend-react/src/services/apiClient.ts). [Streamlit](../frontend/api_client.py) uses Python Requests. FastAPI validates JSON with Pydantic. A session can serve multiple questions, each with a separate workflow ID.
- **Retrieval.** [retrieve()](../app/retrieval/retriever.py) embeds the question locally. pgvector ranks by cosine similarity. PostgreSQL ranks matching English terms with `ts_rank_cd`. Reciprocal rank fusion adds `1 / (60 + rank)` per list. A local BGE cross-encoder scores question and passage together.
- **Generation.** [build_context()](../app/llm/prompts.py) selects relevant lines, removes overlap and merges adjacent lines. The estimated 2,000-token request budget includes instructions, history, schema and 800 reserved output tokens. [Python](../app/llm/answer_generator.py) rejects unknown source IDs and generated links, then attaches trusted URLs and line ranges. Valid references alone cannot prove every claim.

## 3. Feedback drives the next step

```mermaid
flowchart TD
    Start["New question"] --> Search["Retrieve and generate<br/>for current attempt"]
    Search -->|Needs detail| Clarify["Pause for clarification"]
    Clarify -->|Reply| Search
    Search -->|Answer or insufficient evidence| Feedback{"Satisfied?"}
    Feedback -->|Yes| Resolved(["Resolved"])
    Feedback -->|No| Count{"Three RAG answers?"}
    Count -->|No| Plan["Rewrite or decompose query"]
    Plan -->|Ready| Search
    Plan -->|Needs detail| Clarify
    Count -->|Yes| Safe{"Safe public guidance?"}
    Safe -->|Yes| General["Labelled General AI answer"]
    General --> Again{"Satisfied?"}
    Again -->|Yes| Resolved
    Again -->|No| Ticket(["Simulated ticket"])
    Safe -->|No| Ticket
    classDef terminal fill:#e6f6f3,stroke:#14766d,color:#104740
    class Resolved,Ticket terminal
```

[Nodes](../app/agent/nodes.py) set the search limits. The first three limits apply per query. The last caps combined evidence before context selection.

| Attempt | Strategy | Vector | Keyword | Rerank | Keep |
|---|---|---:|---:|---:|---:|
| 1 | Original question | 20 | 20 | 10 | 5 |
| 2 | Refine using previous answer and feedback | 30 | 30 | 15 | 7 |
| 3 | Up to three focused searches by default | 40 | 40 | 20 | 8 |

[Routing](../app/agent/routing.py) counts completed RAG answers, including insufficient evidence. Clarification, failed generation and General AI add zero. Users can request support during feedback or clarification. [Fallback](../app/agent/fallback.py) sends a filtered public question without retrieved evidence or chat history. A generation error follows the error path. Tickets stay local.

## 4. Persistence and security boundaries

| Storage | Purpose |
|---|---|
| `documents` → `chunks` | One document owns many chunks. Each chunk references its parent and holds text, source positions, an input hash and a `vector(384)`. A GIN index supports keyword search. |
| `api_sessions` → `api_requests` | A 24-hour session stores the token hash. A session and request ID identify an operation. The payload fingerprint detects conflicting reuse. |
| LangGraph checkpoint tables | [PostgresSaver](../app/agent/checkpoints.py) saves conversation, evidence and pending actions under the question ID. Workflow locks serialize updates. |
| `support_tickets` | One ticket per question, including assignment, status, creation time and attempt summaries. |
| React `sessionStorage` | The current tab retains the session credential, chat index and recovery data. Reload fetches authorized workflow state. Removing a sidebar entry leaves the checkpoint intact. |

[Authentication](../app/api/auth.py) maps a selectable demo profile to server-defined groups. Both searches require overlap with the parent document's groups. [Workflow restoration](../app/agent/service.py) checks user, session, groups and previously used evidence again. Ticket reads check ownership. React skips raw HTML.

**Demo boundary.** Profiles simulate identity. Authorized excerpts and question context can leave the machine for Groq. Use public sample data. The [recorded benchmark](../FINAL_EVALUATION.md) found the expected document in 49/50 searches and the supporting line in 44/50. These numbers measure retrieval only.
