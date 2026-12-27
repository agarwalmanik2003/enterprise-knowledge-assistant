# Nexus architecture

Nexus uses retrieval-augmented generation (RAG). It searches company documents first, then gives the language model relevant passages to answer the question.

## Follow a question through the first attempt

```mermaid
---
config:
  flowchart:
    rankSpacing: 24
    padding: 10
    wrappingWidth: 360
---
flowchart TD
    UI("<b>React or Streamlit</b><br/>Who can propose a merge request revert?")
    API("<b>FastAPI</b><br/>Validate the session and identify access groups")
    Agent("<b>LangGraph · Attempt 1 of 3</b><br/>Start with the original question")
    Search("<b>Hybrid search · PostgreSQL + pgvector</b><br/>Find up to 20 matches by meaning<br/>and 20 by keyword in permitted documents")
    Rank("<b>Rank the evidence</b><br/>RRF combines the two lists.<br/>BGE reranks the top 10 to select up to 5.")
    Answer("<b>Generate and check the answer</b><br/>Groq drafts from selected excerpts.<br/>Python verifies source IDs and adds links.")
    Chat("<b>React or Streamlit</b><br/>Any team member can propose a revert.<br/>Source · ENG001, lines 18–19<br/>Was this helpful? Yes / No")

    UI --> API --> Agent --> Search --> Rank --> Answer --> Chat

    classDef chat fill:#116b63,stroke:#116b63,color:#ffffff
    classDef backend fill:#f1f5f9,stroke:#94a3b8,color:#172b40
    classDef retrieval fill:#e1f5f0,stroke:#389386,color:#104740
    class UI,Chat chat
    class API,Agent,Answer backend
    class Search,Rank retrieval
```

The example comes from [GitLab's engineering workflow, lines 18–19](../data/knowledge_base/engineering/ENG001_workflow.md#L18-L19). Anyone can **propose** a revert. Those lines leave open who can carry it out.

## How the search works

**Before chat.** The [ingestion pipeline](../app/ingestion/loader.py) validates 25 Markdown documents across five departments and splits them into 946 passages. [BGE-small](../app/embeddings/embedder.py) turns each passage into a 384-number vector that represents its meaning. PostgreSQL stores the text and vectors together.

**During chat.** Three steps turn the question into a cited answer.

1. **Find passages.** BGE-small turns the question into a vector. This lets pgvector find similar meanings even when the wording differs. Full-text search also looks for terms like “merge request.”
2. **Choose evidence.** [Reciprocal rank fusion (RRF)](../app/retrieval/fusion.py) combines the two lists using each passage’s rank. The local [BGE reranker](../app/retrieval/reranker.py) reads the question and each candidate together to pick the closest matches.
3. **Write and cite.** The [answer generator](../app/llm/answer_generator.py) sends selected lines to GPT-OSS-20B through Groq. Python checks that the cited IDs belong to those excerpts. If no usable evidence fits, Nexus reports insufficient evidence.

## How feedback changes the next attempt

After each answer, **Yes** resolves the question. **No** tells [LangGraph](../app/agent/routing.py) to change strategy.

| Attempt | Search strategy | Keep up to |
|---|---|---:|
| 1 | Search the original question. | 5 passages |
| 2 | Refine the query using the previous answer and feedback. | 7 passages |
| 3 | Break a complex question into up to three focused searches. | 8 passages |

For example, if the user replies “I meant who can **carry out** the revert,” LangGraph can refine the search around who has permission to perform it. It can also pause for clarification and resume the same attempt.

After three rejected answers, eligible questions receive **General AI guidance** with its own feedback prompt. The chat labels it as unverified against company documents. If guidance is unsuitable or the user rejects it, Nexus records a simulated support ticket. Users can also request support directly.

## What gets saved

PostgreSQL stores sessions, workflow checkpoints and tickets alongside the knowledge base. React keeps a chat list in the current tab. When you reopen a chat, FastAPI checks ownership and [restores the saved workflow](../app/agent/service.py) without calling Groq again.

[Deployment](DEPLOYMENT_GUIDE.md) · [Troubleshooting](TROUBLESHOOTING_RUNBOOK.md) · [Implementation details](implementation.md)
