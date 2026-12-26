# Nexus final evaluation · Phase 18.2

**Evaluated checkpoint** · `v1.0-pre-final`

**Recommendation — Keep Streamlit available for now.** React completed the demonstrated chat and support workflows. One PostgreSQL integration test still fails, and the live Okta answers contain claims their citations do not establish. Both interfaces share the answer service.

This report reconstructs the Phase 18.2 checks from the recorded test results and review notes. It describes the evaluated checkpoint, including its known limitations.

## Storage and knowledge base

PostgreSQL 18.7 and pgvector 1.0.0 passed read-only checks. The [repository verifier](app/database/repository.py) matched the stored records to the documents and local exports, including vector values, input hashes, source URLs, access groups, line ranges and character offsets.

| Department | Documents | Chunks |
| --- | ---: | ---: |
| Accounts | 5 | 240 |
| Engineering | 5 | 207 |
| Finance | 5 | 173 |
| HR | 5 | 266 |
| IT support | 5 | 60 |
| **Total** | **25** | **946** |

All 946 chunk IDs were unique. Every document had chunks and every chunk had a parent. All 946 embeddings matched the exported 384-dimensional vectors. The identical-vector cosine check returned 1.0. No ingestion or permanent database changes were needed.

## Automated checks

| Run | Passed | Failed | Skipped |
| --- | ---: | ---: | ---: |
| Python default suite | 138 | 0 | 20 |
| Python with local integrations enabled | 154 | 1 | 3 |
| React browser suite | 40 | 0 | 0 |

The Python rows cover the same 158 tests. Of the 17 additional local checks, 16 passed. They exercised cached BGE models, retrieval, storage, access controls, PostgreSQL checkpoints, API sessions and tickets. Database fixture writes used temporary tables or forced rollback. The three live Groq tests were skipped because the separate live scenarios had a bounded request budget. TypeScript compilation and the production build passed.

### Unresolved MFA test

[The PostgreSQL test](tests/test_api_postgres.py#L88) expects immediate escalation after rejection of a restored third answer with insufficient evidence. The response was HTTP 200 with `awaiting_feedback`. The third attempt and its new action ID had been restored correctly.

The [fallback classifier](app/agent/fallback.py) treated the MFA reset and backup-code clarification as eligible for public troubleshooting guidance. An isolated replay returned the same General AI action on duplicate feedback, kept the RAG count at three and created no ticket at that stage. Rejecting General AI twice with the same request ID produced exactly one ticket.

Confirm the intended policy for this wording. If public guidance is appropriate, update the test to check the General AI feedback step before escalation and keep separate coverage for explicit requests to disclose codes. The test and classifier remain unchanged.

## Retrieval benchmark

[Raw results](evaluation/phase18_2_retrieval.txt) · [Phase 7 reference](docs/implementation.md#L538) · [Runner](evaluation/retrieval.py) · [Golden dataset](evaluation/golden_dataset.json)

The runner used 50 answerable questions, ten per department, with the supplied role and no department hint. Each question has one expected document, so recall equals hit rate. MRR uses the first correct document rank among five chunks. Evidence requires the correct document and anchor line. Timing includes database connection overhead and excludes one warm-up per strategy. The methodology matches Phase 7.

| Strategy | Recall@5 | Hit@5 | MRR@5 | Evidence Hit@5 | Mean ms | Phase 7 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Semantic | 94% | 94% | 0.92 | 82% | 42.49 | 40.92 |
| Keyword | 28% | 28% | 0.28 | 24% | 15.16 | 9.88 |
| Hybrid RRF | 94% | 94% | 0.92 | 84% | 42.33 | 41.33 |
| Hybrid + cross-encoder | 98% | 98% | 0.98 | 88% | 1,296.00 | 1,239.56 |

All four quality metrics matched Phase 7. Reranking found the expected document for 49 questions and the anchor for 44. It added about 1.25 seconds per query over hybrid RRF. One timing run cannot establish a lasting latency regression. The benchmark measures retrieval only.

## Authorization and isolation

[Document metadata](data/metadata.json) and [profile groups](app/api/auth.py) determined expected access. Seventeen documents were shared with employees and eight had narrower access. All expected golden documents were valid for their supplied roles.

| Profile | Allowed documents | Excluded documents | Semantic chunks checked | Keyword chunks checked |
| --- | ---: | ---: | ---: | ---: |
| Employee | 17 | 8 | 606 | 495 |
| Engineering | 19 | 6 | 666 | 538 |
| Finance | 19 | 6 | 664 | 527 |
| HR | 18 | 7 | 702 | 572 |
| IT support | 18 | 7 | 617 | 505 |
| Accounts | 19 | 6 | 721 | 598 |

Separate broad queries checked 7,211 results across profiles and search methods. Both SQL paths returned exactly the expected document sets. In 150 profile/document checks, only permitted synthetic markers reached the mocked model. Two independent sessions per department confirmed workflow and ticket ownership. Feedback could not change assigned groups.

No authorization bypass was observed. Demo profiles still simulate identity. The earlier Finance answer about incident review used unrelated legal and vendor material. That case illustrates a grounding risk and was not rerun live.

## Mocked end-to-end workflows

The production React build ran in Chrome against FastAPI and LangGraph with isolated memory storage, simulated search and mocked generation. The checks covered first-answer acceptance, all three attempts, clarification across refresh, accepting and rejecting General AI, policy-based fallback skipping, direct escalation, ticket details and chat switching. Duplicate clicks did not create duplicate tickets. A simulated 429 required manual retry. A lost feedback response recovered through a status read without repeating generation.

## Live verification

One dedicated Employee session used real read-only retrieval, local BGE models and Groq. Workflow state, sessions and simulated tickets stayed in memory. PostgreSQL restart behavior was verified separately with temporary tables.

**7 of 12 approved requests were used.** Four grounded generations, two query plans and one General AI response returned HTTP 200. No provider retries or formatting corrections occurred.

- **Golden Q001** asked who can propose reverting a GitLab merge request. Attempt 1 displayed two citations. Yes resolved the conversation.
- **SSO and Okta** asked about SSO benefits and how it works with Okta. Three rejections led to labelled General AI guidance with its own feedback prompt. Rejecting that guidance created one simulated triage ticket, visible in My Tickets and its detail view. No clarification was requested live.
- **Restoration** at Attempt 3 preserved history, citations, visible answers, the action ID and feedback controls after reloading and switching to the resolved chat and back. These reads used zero Groq requests.

### Manual answer review

| Response | Finding |
| --- | --- |
| Q001 | Direct and correct. [ENG001 lines 18–19](data/knowledge_base/engineering/ENG001_workflow.md#L18-L19) support the answer. [ENG002 line 41](data/knowledge_base/engineering/ENG002_code_review.md#L41) concerns code review and adds little to revert eligibility. |
| Okta 1 | The clear benefits list used [IT002 lines 12–13](data/knowledge_base/it_support/IT002_authentication.md#L12-L13) and [line 26](data/knowledge_base/it_support/IT002_authentication.md#L26) for consolidated login and the dashboard. The citations did not establish the productivity gains, reduced attack surface or detailed token exchange. |
| Okta 2 | It responded to the request for a dashboard explanation but repeated itself. Lines 12 and 26 do not establish the proposed identity-store flow or phishing reduction. The answer needed clearer uncertainty. |
| Okta 3 | It followed the feedback to separate user and administrator benefits. Two citations were headings. [Lines 27–34](data/knowledge_base/it_support/IT002_authentication.md#L27-L34) offer stronger evidence for provisioning and MFA. The claim that every sign-in and access change is logged exceeded the cited evidence. |
| General AI | Relevant and clearly labelled unverified, though dense. Centralized logging needed qualification. The phrase “OAuth ID token” was imprecise. [OpenID Connect Core §2](https://openid.net/specs/openid-connect-core-1_0.html#IDToken) defines the ID token as an OpenID Connect extension to OAuth 2.0. |

[Reference validation](app/llm/answer_generator.py) checks formatting and authorized source IDs. It cannot ensure that each claim follows from the cited lines. These samples do not establish an overall answer accuracy rate.

## Before retiring Streamlit

1. Resolve the MFA policy expectation and rerun the isolated regression test.
2. Use the Okta answers to evaluate whether future answers cite substantive lines and acknowledge missing implementation details.
3. Review Streamlit’s department filter and the two clients’ session behavior. React history is tab-local. Cross-device discovery and production authentication were outside this evaluation.
