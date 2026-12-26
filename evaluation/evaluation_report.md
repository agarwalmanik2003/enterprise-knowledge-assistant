# Final project report · Phase 12

## Objective and design

Help employees find department-specific guidance, check its sources and ask for a correction or human help. This local prototype uses 25 public GitLab Markdown files, five each for engineering, finance, HR, IT support and accounts. Access groups simulate company permissions. The 946 chunks have source lines and 384-dimensional BGE vectors in PostgreSQL with pgvector. The 50 evaluation questions stay outside retrieval.

Implementation proceeded from integrity checks and heading-aware chunking to local embedding, permission-filtered search, answer generation, resumable workflows and a UI. Reciprocal rank fusion combines vector and keyword rankings. A BGE reranker orders candidates. Groq GPT-OSS-20B receives selected evidence and returns structured answers. Python validates citation IDs and attaches source locations. Streamlit uses FastAPI to drive LangGraph, which checkpoints pauses and records simulated tickets in PostgreSQL. See the [architecture](../README.md#architecture) and [workflow](../README.md#graph).

## Previous retrieval benchmark

The retained CPU run covered 50 answerable questions, ten per department, each with one expected document. Document Hit@5 checks for that document in the first five chunks. Evidence Hit@5 also requires the expected anchor line. MRR@5 averages reciprocal first matching document rank, counting misses as zero. Retrieval code was unchanged, so this benchmark was not rerun.

| Method | Document Hit@5 | Evidence Hit@5 | MRR@5 | Mean ms |
|---|---:|---:|---:|---:|
| Semantic | 94% | 82% | .92 | 40.92 |
| Keyword | 28% | 24% | .28 | 9.88 |
| Hybrid RRF | 94% | 84% | .92 | 41.33 |
| Hybrid reranked | 98% | 88% | .98 | 1239.56 |

Reranking found the right document for 49 questions and the anchor for 44. Extra latency bought better coverage, but an anchor match alone cannot establish that all relevant conditions were found.

## Reproducible tests

| Run | Passed | Failed or errored | Skipped |
|---|---:|---:|---:|
| Original offline suite | 94 | 0 | 18 |
| Final offline suite | 97 | 0 | 18 |
| Final suite with local PostgreSQL and cached models | 112 | 0 | 3 |

Runs overlap. The expanded run skipped the three Groq tests. Temporary tables or rollback transactions isolated fixture writes. Real local search used the existing index. No corpus vectors were regenerated.

**Scripted workflow success was 15/15 (100%).** [Cases](agentic_test_cases.json) and [results](results.json) use the real graph with fake search and generation. Five cases inject golden answers with actual excerpts. The expense correction injects a second answer with three sources. Other cases reuse regression tests. A case requires every constituent check to pass. These are mechanical checks, not independent quality scores or user satisfaction measurements.

Tests covered pauses at each answer, acceptance, retry history, expanded third search, clarification without increment, insufficient evidence, one labelled general response for an allowed topic, policy escalation after three attempts, immediate assistance and duplicate handling. PostgreSQL checks restored paused graphs and verified a single ticket after replay.

Streamlit AppTest drove sessions, chat, Markdown, source lines, counters, feedback, clarification, fallback, tickets, new conversations, disconnects and timeouts through an in-process FastAPI transport. This covers widget state and API behavior. Browser layout and network deployment were outside the test.

## Live evaluation and evidence review

[Recorded trace](live_results.json) from [the opt-in harness](live.py) uses FastAPI TestClient, real retrieval and generation, and temporary session, checkpoint and ticket tables. Only employee-visible public handbook excerpts matched against original chunks were allowed. Both retry layers were disabled. The cap was ten requests. **Five were sent**, including one successful plan and two rate-limited generations. Three successful calls reported 7,200 prompt and 832 completion tokens (8,032 total). Usage for failures is unknown.

| Action | Search ms | Groq ms | API ms | Outcome |
|---|---:|---:|---:|---|
| Engineering | 11890.15 | 961.63 | 12953.51 | Answer, scripted acceptance in another 26.21 ms |
| Expense | 1592.45 | 852.72 | 2467.40 | Answer, scripted objection |
| Expense correction | 2514.87 | 634.86 plan only | 3250.80 | HTTP 429 during generation |
| PTO | 1709.28 | unavailable | 1810.16 | HTTP 429 during generation |

Mean search time was 4426.69 ms across four searches including first-use overhead. Successful generation averaged 907.18 ms and question-to-answer API time averaged 7710.46 ms across two answers. Timings exclude browser rendering and human wait time. The corrective answer and complete escalation path remain unverified live. No other scenarios were run live.

### Rubric and findings

Qualitative source review by the coding assistant, pending human judgment. Correctness requires a sound conclusion without conflicting qualifications. Completeness requires all decision-changing conditions. Faithfulness requires every material assertion to follow from supplied evidence. Citation validity requires authorized source IDs and matching source spans. Evidence support requires the cited passages to substantiate the claims. Partial means a substantive part is supported but a material omission or unsupported claim remains. Fail means the central claim is wrong or unsupported. Unreturned answers are unscored.

| Answer | Correctness | Completeness | Faithfulness | Valid citations | Evidence support |
|---|---|---|---|---|---|
| Engineering | Partial | Partial | Partial | 1/1 | Partial |
| Expense | Partial | Partial | Partial | 2/2 | Partial |

- **Engineering.** ENG001 lines 15–40 say anyone can propose a revert. The opening was correct. Later wording implied engineering membership was required and added maintainer approval without support in that passage.
- **Expense.** FIN004 line 12 and ACC002 line 57 say claims over 90 days from purchase require Manager approval. The clearly formatted response got the threshold and exception right and avoided an unconditional denial. Its last sentence implied approval settled eligibility. Neither cited span established that. FIN004 line 31 separately requires personal-card expenses to comply with policy. For home-office equipment, ACC002 lines 420–425 describe allowances, prior Compass approval for exceptions and exclusions such as phones. At 100 days, request late approval and check the item and applicable allowance before promising reimbursement. The item was unspecified. The scripted correction preserved this distinction. The live correction could not be scored.

All three citations were structurally valid. Neither answer fully met the rubric. Two answers cannot estimate population accuracy.

## Security, limitations and conclusion

SQL tests exercised parent access groups for both retrieval paths. Restricted text stayed out of mocked model requests, and revoking access blocked resume. Tests rejected cross-session workflows and tickets, stale feedback and invented source IDs. Injection fixtures remained untrusted user data. This checks message boundaries and validation, without proving model resistance to arbitrary instructions.

A temporary Git repository confirmed the ignore rule for .env. A literal scan of 92 files across the project root, app, frontend, tests, evaluation, scripts and demo output found no configured key or password values. The scan excluded .env and bytecode. No application log files were available there. Error sanitization tests passed. Git history and external logs were unavailable for audit.

The strongest result is repeatable workflow control. The largest unresolved risk is a plausible answer that drops a prerequisite or adds a restriction. Next steps are independent human review, more multi-condition evidence labels and a separately approved live retest after rate limits clear. Production use would also require real identity management, retention controls, operational monitoring and a support integration. Profiles and tickets remain simulations.
