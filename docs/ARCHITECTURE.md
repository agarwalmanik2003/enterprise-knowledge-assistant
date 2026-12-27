# Nexus architecture

Nexus searches company documents, drafts a cited answer and asks whether it helped. LangGraph uses the feedback to decide what happens next.

[Chat workflow](#1-chat-workflow) · [Inside a RAG attempt](#2-inside-a-rag-attempt) · [Knowledge preparation](#3-knowledge-preparation)

## 1. Chat workflow

> What are the benefits of single sign-on, and how does it work with Okta?

Choosing **Yes** after any answer resolves the question. The diagram follows the **No** path from the [recorded Okta test](../FINAL_EVALUATION.md#live-verification).

```mermaid
---
config:
  flowchart:
    rankSpacing: 20
    padding: 9
    wrappingWidth: 360
---
flowchart TD
    UI("<b>React or Streamlit</b><br/>Submit a question")
    API("<b>FastAPI</b><br/>Validate the session and identify access groups")
    Agent("<b>LangGraph</b><br/>Track the question, attempts and feedback")
    First("<b>RAG 1/3 · Direct search</b><br/>Use the original question · Up to 5 passages")
    Second("<b>RAG 2/3 · Refined search</b><br/>Rewrite using feedback · Up to 7 passages")
    Third("<b>RAG 3/3 · Broader search</b><br/>Try focused subqueries · Up to 8 passages")
    General("<b>General AI guidance</b><br/>Unverified against company documents<br/>Ask for feedback again")
    Ticket("<b>Create a simulated support ticket</b><br/>Save the assignment and status in PostgreSQL")
    Dashboard("<b>My Tickets</b><br/>View the ticket ID, assignment and status")

    UI --> API --> Agent --> First
    First -->|No| Second
    Second -->|No| Third
    Third -->|No · Public guidance is appropriate| General
    General -->|No| Ticket
    Ticket --> Dashboard

    classDef client fill:#116b63,stroke:#116b63,color:#ffffff
    classDef backend fill:#f1f5f9,stroke:#94a3b8,color:#172b40
    classDef rag fill:#e1f5f0,stroke:#389386,color:#104740
    classDef general fill:#fff3d6,stroke:#b7791f,color:#70420a
    class UI,Dashboard client
    class API,Agent,Ticket backend
    class First,Second,Third rag
    class General general
```

**Other paths through the [workflow](../app/agent/routing.py)**

- **Clarification** pauses the current attempt. LangGraph resumes it when the user replies.
- **Direct support** is available during feedback or clarification. Nexus also goes straight to a ticket if the third answer is rejected and public guidance is inappropriate.
- **Attempt counting** includes an insufficient-evidence answer. A failed generation leaves the count unchanged. General AI gets its own feedback prompt and the RAG counter stays at 3/3.

Tickets stay inside Nexus. No real support team is contacted.

## 2. Inside a RAG attempt

Retrieval-augmented generation (RAG) means finding evidence before writing the answer. All three attempts reuse this pipeline. The search terms and number of candidates change.

```mermaid
---
config:
  flowchart:
    rankSpacing: 20
    padding: 9
    wrappingWidth: 360
---
flowchart TD
    Q("<b>Prepare the query</b><br/>Keep the text and embed it with BGE-small")
    H("<b>Hybrid search · PostgreSQL + pgvector</b><br/>Search permitted passages by meaning<br/>and by keyword")
    F("<b>Reciprocal rank fusion · RRF</b><br/>Combine the two rankings by position")
    R("<b>Local BGE cross-encoder</b><br/>Score each shortlisted passage with the query")
    C("<b>Build the context</b><br/>Select relevant lines and remove overlap")
    L("<b>Groq · GPT-OSS-20B</b><br/>Draft an answer and return source IDs")
    V("<b>Python validation</b><br/>Check the IDs and attach links and line numbers")

    Q --> H --> F --> R --> C --> L --> V

    classDef backend fill:#f1f5f9,stroke:#94a3b8,color:#172b40
    classDef rag fill:#e1f5f0,stroke:#389386,color:#104740
    classDef result fill:#116b63,stroke:#116b63,color:#ffffff
    class Q,C,L backend
    class H,F,R rag
    class V result
```

For the Okta question, keyword search can find **Okta** while vector search can find passages about signing in once to access several applications. [RRF](../app/retrieval/fusion.py) merges these lists. The [reranker](../app/retrieval/reranker.py) then judges each passage against the question.

| [Attempt](../app/agent/nodes.py) | Vector matches | Keyword matches | Passages reranked | Final limit |
|---|---:|---:|---:|---:|
| 1 · Original question | 20 | 20 | 10 | 5 |
| 2 · Refined question | 30 | 30 | 15 | 7 |
| 3 · Up to three subqueries by default | 40 | 40 | 20 | 8 |

The first three limits apply per query. The final limit covers all queries together. The [context builder](../app/llm/prompts.py) selects only excerpts that fit the request budget.

If no usable evidence fits, the [answer generator](../app/llm/answer_generator.py) reports insufficient evidence without calling Groq for an answer. A valid source ID confirms the passage was supplied. Readers still need to check whether it supports the claim.

## 3. Knowledge preparation

This runs before chat. Nexus reuses the stored document vectors for each new question.

```mermaid
---
config:
  flowchart:
    rankSpacing: 20
    padding: 9
    wrappingWidth: 360
---
flowchart TD
    D("<b>25 GitLab Markdown documents</b><br/>Five per department, with metadata")
    L("<b>Validate · loader.py</b><br/>Check files, IDs, access groups and hashes")
    C("<b>Split · chunker.py</b><br/>Keep headings and source lines<br/>500-token target · 100-token overlap target")
    E("<b>Embed · embedder.py</b><br/>BGE-small creates one 384-number vector<br/>for each of the 946 passages")
    S("<b>Store · store.py and repository.py</b><br/>Verify and save text, metadata and vectors<br/>in PostgreSQL with pgvector")

    D --> L --> C --> E --> S

    classDef endpoint fill:#116b63,stroke:#116b63,color:#ffffff
    classDef processing fill:#e1f5f0,stroke:#389386,color:#104740
    class D,S endpoint
    class L,C,E processing
```

The [embedder](../app/embeddings/embedder.py) exports `embeddings.json`. The [storage step](../app/ingestion/store.py) rebuilds the chunks from the source files and checks them against that export before writing to the database.

## Where chat history lives

PostgreSQL also stores sessions, request IDs, workflow checkpoints and tickets. React keeps the chat list in the browser tab. Reopening a chat through FastAPI checks ownership and [restores the saved workflow](../app/agent/service.py) without generating another answer.

Demo profiles simulate employee identity. Use public sample questions and documents because selected excerpts can be sent to Groq.

[Deployment](DEPLOYMENT_GUIDE.md) · [Troubleshooting](TROUBLESHOOTING_RUNBOOK.md) · [Implementation details](implementation.md)
