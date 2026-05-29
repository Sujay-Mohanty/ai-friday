# 02 — The Agentic RAG System

> **Audience:** Engineers building or extending the agent pipeline; demo presenters needing a precise narrative for judges.
>
> **Scope:** Everything between the user's query and the assembled markdown response — ingestion, chunking, embeddings, vector store, the 6 specialised agents, the orchestrator, confidence scoring, and the streaming pipeline.

---

## 1. Domain & framing

**Use case:** Enterprise IT incident resolution. A query like *"P1 — users can't log in after deployment"* must produce: similar past incidents, a root-cause hypothesis, remediation steps, SLA risk, a verified executive summary, and citations.

**Knowledge base:** Kaggle `suraj520/customer-support-ticket-dataset` — ~8.5K real support tickets with subject, description, type, priority, status, product, channel, resolution.

**Why "agentic" instead of one big prompt:** Each domain task (retrieval, RCA, fix, risk, verification, summary) has a different prompt shape, output format, and confidence profile. Splitting them gives:
- **Composability** — orchestrator runs only the agents an intent needs.
- **Visibility** — each agent emits its own SSE events; the visualizer can show progress.
- **Failure isolation** — a hallucinating Risk agent doesn't poison the Resolution.
- **Independent prompts** — easier to iterate on one agent without regression-testing the others.

---

## 2. Data ingestion & chunking

`scripts/ingest_tickets.py` — runs once, populates ChromaDB.

### Pipeline

```
Kaggle CSV  →  pandas DataFrame  →  drop NaN descriptions
            →  build_chunk_text(row)  →  build_metadata(row)
            →  embed_documents (TCS text-embedding-3-large)
            →  ChromaDB upsert  (collection: incident_tickets)
```

Batches of 50 rows. The collection is **dropped and recreated** at the start of each run — keeps the index clean.

### Chunking strategy: one ticket = one chunk

Tickets are **already** the natural semantic unit. Sub-chunking a ticket would split subject from description from resolution and destroy the very co-occurrence the LLM needs.

`build_chunk_text` produces:

```
[Technical issue | Critical Priority | Closed | iPhone 13]
Subject: Cannot log in after iOS update
Channel: Email
Description: After upgrading to iOS 17, the user is unable to authenticate. The login screen accepts credentials but immediately returns to the same screen…
Resolution: Cleared the app cache and re-authenticated via OAuth refresh. Issue resolved within 2 hours.
```

Three deliberate choices:

1. **High-signal header front-loaded.** `[type | priority | status | product]` is the first thing the embedder sees. Embedding models weight early tokens more — putting structured fields first means a query like *"P1 iPhone login issue"* has strong semantic overlap.

2. **Placeholder substitution.** Source data contains `{product_purchased}` literal placeholders. We substitute with the actual product before embedding, then strip any remaining `{...}` template noise. Without this, every ticket would embed near every other ticket on the placeholder string.

3. **Resolution included only for `Closed` tickets** (and only if >20 chars). Open tickets have garbage resolutions. Embedding them poisons retrieval — the LLM would happily quote a resolution that says "see attached" or is empty.

### Metadata schema

Stored alongside each chunk for filtering and citation:

```python
{
  'ticket_id':       'INC-2341',
  'ticket_type':     'Technical issue',
  'ticket_priority': 'Critical',
  'ticket_status':   'Closed',
  'product_purchased':'iPhone 13',
  'ticket_channel':  'Email',
  'ticket_subject':  'Cannot log in after iOS update',
  'customer_satisfaction': '4',
  'has_resolution':  '1',
}
```

The `confidence_scorer` reads `ticket_priority` and `ticket_type` to compute metadata-relevance (see §6). The `_build_sources` method reads `ticket_id` and `ticket_type` for the source-card display.

---

## 3. Embeddings & vector store

### Embeddings — `app/core/embeddings.py`

A single LangChain `OpenAIEmbeddings` configured against the TCS GenAI endpoint:

```python
return OpenAIEmbeddings(
    base_url=settings.BASE_URL,                       # https://genailab.tcs.in
    model=settings.TCS_EMBED_MODEL,                   # text-embedding-3-large
    api_key=settings.TCS_API_KEY,
    http_client=httpx.Client(verify=False),
    tiktoken_model_name="text-embedding-3-large",
)
```

The TCS endpoint is OpenAI-compatible, so the standard `OpenAIEmbeddings` class works with just `base_url` overridden. `verify=False` is needed because the corporate certificate chain isn't in Python's default truststore.

**Key constraint:** the embedding model used at *ingestion* time must equal the one at *query* time. Switching models requires a full re-ingest — there is no auto-detection.

### Vector store — `app/core/vectorstore.py`

```python
chromadb.PersistentClient(path="data/chroma_incidents",
                          settings=Settings(anonymized_telemetry=False))
```

ChromaDB is local-disk persistent. Why ChromaDB over Pinecone/Weaviate/PgVector:
- **Zero ops** — no server, no auth, no network. Just a folder.
- **Pythonic** — `collection.query(query_embeddings=…, n_results=…, where={…})`.
- **LangChain-native** — drop-in.
- **Hackathon-fit** — the demo runs offline once ingested.

For production, the same code pattern moves to a hosted vector DB by swapping the client.

---

## 4. The BaseAgent pattern

`app/agents/base_agent.py` — every agent inherits this. It owns the LLM, the embedder, the Chroma collection, and the `retrieve → generate` loop.

```python
class BaseAgent(ABC):
    def __init__(self, agent_name, system_prompt):
        self.agent_name = agent_name
        self.system_prompt = system_prompt
        self.llm = main_llm                       # DeepSeek-V3 via TCS
        self.embedding_model = embedding_model
        self.chroma_client = chromadb.PersistentClient(
            path="data/chroma_incidents", settings=Settings(anonymized_telemetry=False))
        self.collection = self.chroma_client.get_or_create_collection("incident_tickets")

    @abstractmethod
    def can_handle(self, query: str) -> float: ...

    def retrieve_context(self, query, n_results=5, filters=None) -> list[dict]:
        emb = self.embedding_model.embed_query(query)
        kwargs = {"query_embeddings": [emb], "n_results": n_results}
        if filters: kwargs["where"] = filters
        results = self.collection.query(**kwargs)
        return [
            {'text': results['documents'][0][i],
             'metadata': results['metadatas'][0][i],
             'distance': results['distances'][0][i],
             'id': results['ids'][0][i]}
            for i in range(len(results['documents'][0]))
        ]

    def generate_response(self, query, contexts, extra_instruction=""):
        ctx = "\n\n".join(f"[Ticket {i+1}] {c['text']}" for i, c in enumerate(contexts))
        prompt = f"""{self.system_prompt}
{extra_instruction}

Retrieved Incident Context:
{ctx}

User Query: {query}

Respond concisely and accurately based on the context above."""
        return self.llm.invoke(prompt).content

    def process(self, query):
        contexts = self.retrieve_context(query)
        response = self.generate_response(query, contexts)
        return {'agent': self.agent_name, 'response': response,
                'contexts': contexts, 'metadata': {'num_contexts': len(contexts)}}
```

**Why this shape:**
- The same `retrieve → generate` skeleton works for every agent. Agents differ only in `system_prompt` and (optionally) overridden `process()`.
- `can_handle` returns a 0–1 score — currently advisory only (orchestrator drives routing); could be used for dynamic agent selection later.
- Contexts are returned alongside the response so the pipeline can pool all retrieved chunks (`all_contexts`) for verification and citation.

---

## 5. The six specialised agents

Each is a thin subclass with a tightly-scoped persona. The prompts are the *product* — most of the agent quality lives there.

### 5.1 RetrievalAgent — `retrieval_agent.py`

> *"Incident retrieval specialist. Summarize the most relevant historical tickets, highlighting patterns, common causes, and resolutions. Present as a structured list."*

- **Retrieves 8 chunks** (vs 5 for the others) — first stage, casts the wider net.
- Always runs first in any non-conversational intent.
- Output is the prose summary the user sees as *Similar Incidents Retrieved*; its `contexts` are also pooled and reused by every downstream agent.

### 5.2 RootCauseAgent — `root_cause_agent.py`

> *"Root cause analysis expert. Output as: (1) Primary Root Cause with confidence level, (2) Contributing Factors, (3) Evidence — which retrieved tickets support this diagnosis."*

- Forces a **chain-of-thought** structure — no "it might be X" hand-waving.
- Demands evidence per claim. This is what makes the verification step possible later.
- `can_handle` boosts on keywords: `why · cause · reason · root · failing · error`.

### 5.3 ResolutionAgent — `resolution_agent.py`

> *"Incident resolution specialist. Output as: (1) Immediate Actions (within 1 hour), (2) Short-term Fix (within 24 hours), (3) Long-term Prevention. Each step actionable and specific."*

- **Three time horizons.** This is the single most useful structure for an incident operator.
- `can_handle` boosts on: `fix · resolve · solution · how to · remediat · steps · repair`.

### 5.4 RiskAgent — `risk_agent.py`

> *"SLA risk and escalation analyst. Return a JSON object with: risk_level, sla_breach_probability, estimated_resolution_hours, escalation_path[], business_impact, affected_users_estimate, priority_recommendation. Then a brief prose explanation."*

- **Structured JSON inside the markdown response.** The agent extracts the JSON with a regex (`re.search(r'\{.*?\}', response, re.DOTALL)`) and stores it in `metadata.risk_data`.
- The JSON schema is fixed — the frontend (when wired) can render a structured risk card without re-parsing prose.
- `can_handle` boosts on: `risk · sla · escalat · impact · priority · breach · severity`.

### 5.5 VerificationAgent — `verification_agent.py`

> *"Verification specialist. Cross-check a proposed answer against retrieved evidence. Identify hallucinations, unsupported claims, contradictions. Return JSON: { verified, confidence_adjustment, contradictions[], hallucination_flags[], verified_claims[] }."*

- **Runs last**, after all other agents. Receives the *combined* response and the pooled context.
- Has its own `verify(query, proposed_answer, contexts)` method (separate from the inherited `process()`) — orchestrator calls this directly.
- The `confidence_adjustment` (range -0.3 to +0.1) is captured in the SSE `verification_result` event but is **not yet applied** to the final confidence score (gap — see §11).

### 5.6 ExecutiveSummaryAgent — `executive_summary_agent.py`

> *"Executive communications specialist. Generate a stakeholder-grade summary. Sections: Incident Summary, Impact Assessment, Root Cause, Resolution Status & Next Steps, Key Metrics."*

- **Stakeholder-friendly tone**, no jargon.
- Final agent in `full_analysis`.
- `can_handle` boosts on: `summary · report · executive · stakeholder · overview · brief`.

---

## 6. The orchestrator — intent classification & routing

`app/agents/orchestrator.py` is the dispatcher. Two responsibilities: classify the query's intent, and respond directly to off-topic queries.

### 6.1 Persona

```python
SYSTEM_PERSONA = """You are the Operations Intelligence Agent — an enterprise AI copilot built by TCS for IT operations and customer support teams.
Your capabilities:
- Retrieve and analyse historical support tickets and incidents
- Diagnose root causes of technical failures
- Recommend step-by-step resolutions
- Assess SLA breach risk and escalation paths
- Generate executive summaries and RCA reports
…
For general questions about yourself, respond helpfully and in character."""
```

This persona is reused both for intent classification (system prefix) and for the `conversation` bypass (direct chitchat response).

### 6.2 Intent → agent mapping

```python
INTENT_AGENTS = {
  'full_analysis':    ['retrieval', 'root_cause', 'resolution', 'risk', 'verification', 'executive_summary'],
  'quick_resolution': ['retrieval', 'resolution'],
  'risk_assessment':  ['retrieval', 'risk'],
  'root_cause':       ['retrieval', 'root_cause', 'verification'],
  'summary':          ['retrieval', 'executive_summary'],
  'comparison':       ['retrieval', 'root_cause'],
  'conversation':     [],  # No agents — direct persona response
}
```

| Intent             | Example query                                          | Pipeline cost       |
|--------------------|--------------------------------------------------------|---------------------|
| `full_analysis`    | "Analyse this incident, give me a full RCA"            | All 6 agents        |
| `quick_resolution` | "How do I fix login timeouts?"                          | 2 agents, fast      |
| `risk_assessment`  | "What's the SLA risk for this P1?"                      | 2 agents, JSON-heavy|
| `root_cause`       | "Why is the payment gateway failing?"                   | 3 agents            |
| `summary`          | "Summarise this week's network incidents"              | 2 agents            |
| `comparison`       | "Compare INC-1234 vs INC-5678"                          | 2 agents            |
| `conversation`     | "Hi", "What can you do?", "Who built you?"             | **0 agents** — bypass|

### 6.3 Classification — uses the *fast* model

```python
class OrchestratorAgent:
    def __init__(self):
        self.llm = fast_llm                          # gpt-4o-mini

    def classify_query(self, query):
        prompt = f"""{SYSTEM_PERSONA}
        Classify the following user query into one of these intents:
        - full_analysis: comprehensive incident RCA, resolution, risk, and exec summary
        - quick_resolution: user wants fix/remediation steps only
        - risk_assessment: SLA risk, escalation path, business impact
        - root_cause: why something failed, cause analysis
        - summary: executive summary, report, overview
        - comparison: compare two or more incidents
        - conversation: greetings, questions about you, off-topic

        Return ONLY a JSON object:
        {{ "intent": "...", "confidence": 0.0-1.0, "reasoning": "...", "format": "..." }}

        Query: {query}
        JSON:"""
        # robust JSON extraction (handles ```json fences)
        ...
```

**Why fast model for classification:** It's a tight, well-bounded task with clear output. `gpt-4o-mini` runs in ~300ms vs ~2s for DeepSeek-V3. The orchestrator decision is on the critical path of every query — every saved millisecond is visible to the user.

### 6.4 Conversation bypass

If the intent is `conversation`, `route_query` returns an empty agents list. `query_service` then calls `orchestrator.handle_conversation(query)` — a direct persona response from `main_llm`, no retrieval, no agents, no SSE agent events. Just `assembly_start → text_delta × N → complete` with `tokens_used` and an empty `sources` list.

This is what makes "Hi" feel snappy instead of running 6 agents over 5 seconds.

---

## 7. The confidence scorer

`app/core/confidence_scorer.py` produces three numbers and a level.

### 7.1 Retrieval score (3 signals averaged)

1. **Distance similarity** — ChromaDB returns cosine distance; map `[0, 1.2]` → `[1.0, 0.0]` linearly. Average across all retrieved chunks.
2. **Result count** — `min(len(contexts) / 5, 1.0)`. 5+ retrievals → full score.
3. **Metadata relevance** — does the query mention a priority (`P1 · critical · low`) or type (`billing · technical · refund`) that the retrieved tickets actually match? If the query is generic, default to 0.75.

### 7.2 Response score (4 signals averaged)

1. **Length** — penalises <20 words (vague), <50 words (thin); rewards 50–600 (sweet spot).
2. **Specificity** — checks for numbers, domain terms (`ticket · incident`), priority words, action verbs (`resolution · fix · step`).
3. **Grounding** — extracts product/subject/type tokens from the retrieved metadata; checks how many appear in the response. Filters stop-words. Caps at 1.0.
4. **Uncertainty penalty** — counts hedging phrases (`I don't know · not sure · unclear · cannot determine`); subtracts 0.25 each.

### 7.3 Overall

```python
overall = retrieval * 0.4 + response * 0.4 + routing_confidence * 0.2
```

| Threshold      | Level   | should_retry |
|----------------|---------|--------------|
| ≥ 0.80         | HIGH    | False        |
| ≥ 0.55         | MEDIUM  | False        |
| < 0.55         | LOW     | **True**     |

The `should_retry` flag is emitted in the `confidence_check` SSE event. The C-RAG retry engine is supposed to act on it — but doesn't yet (gap, §11).

---

## 8. The pipeline — `query_service.stream_query`

`app/services/query_service.py` orchestrates everything. Roughly 200 lines for the streaming path. The shape:

```python
async def stream_query(self, query: str) -> AsyncGenerator:
    yield {'type': 'query_received', 'query': query, 'timestamp': t0}

    if not self.pii_guardrail.validate_safe_aggregation(query):
        yield {'type': 'complete', 'error': 'Query blocked by guardrail', ...}
        return

    masked_query, _ = self.pii_guardrail.mask_query(query)

    yield {'type': 'orchestrator_start'}

    if settings.USE_MOCK:
        async for event in self._mock_stream(query, t0): yield event
        return

    routing = self.orchestrator.route_query(masked_query)
    yield {'type': 'orchestrator_decision',
           'intent': routing['intent'], 'agents': routing['agents'], ...}

    # CONVERSATION BYPASS
    if routing['intent'] == 'conversation' or not routing['agents']:
        text = self.orchestrator.handle_conversation(masked_query)
        yield {'type': 'assembly_start'}
        for chunk in chunked(text, 80):
            yield {'type': 'text_delta', 'text': chunk}
        yield {'type': 'complete', 'tokens_used': ..., 'sources': [], ...}
        return

    # AGENT LOOP (sequential)
    all_contexts, responses = [], {}
    for name in routing['agents']:
        if name == 'verification': continue          # runs last, separately

        yield {'type': 'agent_start', 'agent': name, 'task': self._agent_task_label(name)}
        result = self.agents[name].process(masked_query)
        all_contexts.extend(result['contexts'])
        responses[name] = result['response']

        if name == 'retrieval':
            yield {'type': 'rag_retrieval',
                   'docs_found': len(result['contexts']),
                   'sources': self._build_sources(result['contexts'])}

        yield {'type': 'agent_complete', 'agent': name, 'duration_ms': ..., ...}
        await asyncio.sleep(0.05)                    # paces the visualizer

    # VERIFICATION (last, sees everything)
    if 'verification' in routing['agents']:
        yield {'type': 'agent_start', 'agent': 'verification', ...}
        ver = self.agents['verification'].verify(masked_query,
                                                 "\n\n".join(responses.values()),
                                                 all_contexts[:5])
        yield {'type': 'verification_result', **ver['verification']}
        yield {'type': 'agent_complete', 'agent': 'verification', ...}

    # ASSEMBLE + STREAM
    yield {'type': 'assembly_start'}
    final_text = self._assemble_response(responses, routing['format'])

    confidence = self.confidence_scorer.score_overall(
        retrieval=score_retrieval(all_contexts, masked_query),
        response=score_response(final_text, masked_query, all_contexts),
        routing_confidence=routing['confidence'])

    yield {'type': 'confidence_check', **confidence}

    masked = self.pii_guardrail.mask_response(final_text)
    for chunk in chunked(masked, 80):
        yield {'type': 'text_delta', 'text': chunk}
        await asyncio.sleep(0.015)

    followups = await self._generate_followups(masked_query, masked)
    yield {'type': 'followup_questions', 'questions': followups}

    tokens = int(len(masked.split()) * 1.3)
    yield {'type': 'complete',
           'total_ms': ..., 'tokens_used': tokens,
           'co2_estimate': round(tokens * 0.025 / 1000, 6),
           'sources': self._build_sources(all_contexts),
           'confidence': confidence}
```

### 8.1 Response assembly — fixed section order

`_assemble_response` ignores the orchestrator's `format` field today and always concatenates in this order, with markdown headers:

```python
order = ['retrieval', 'root_cause', 'resolution', 'risk', 'executive_summary', 'verification']
headers = {
  'retrieval':         '## Similar Incidents Retrieved',
  'root_cause':        '## Root Cause Analysis',
  'resolution':        '## Recommended Resolution',
  'risk':              '## Risk Assessment',
  'executive_summary': '## Executive Summary',
  'verification':      '## Verification Notes',
}
return "\n\n---\n\n".join(f"{headers[k]}\n\n{responses[k]}" for k in order if k in responses)
```

Sections present depend on which agents ran. The frontend renders this verbatim with `react-markdown + remark-gfm`.

### 8.2 Source building & trust tiers

`_build_sources` formats up to 10 contexts into the SSE `sources` payload:

```python
score = round(max(0, 1.0 - (distance or 0.5) / 1.2), 3)
trust_tier = 'AUTHORITATIVE' if score > 0.75 \
        else 'SECONDARY'    if score > 0.5  \
        else 'UNVERIFIED'
```

Each source carries `index`, `document` (from `metadata.ticket_id`), `page` (ticket type), `score`, `trust_tier`, the **full `text`** (no truncation), and `metadata`. The frontend's SourceDialog shows the full text — no extra round-trip needed.

### 8.3 Follow-up question generation

After the main response, the fast model generates 3 follow-ups in one shot:

```python
prompt = f"""Based on this incident query and response, suggest 3 concise follow-up
questions a user might ask next. Return ONLY a JSON array of 3 strings.

Query: {query}
Response (first 300 chars): {response[:300]}

JSON array:"""
```

If the JSON parse fails, three sensible defaults are returned (`"What is the estimated resolution time?"` etc.) so the UI never has a blank chip row.

### 8.4 Token & CO₂ estimate

Word-count × 1.3 → tokens. Tokens × 0.025g / 1000 → kg CO₂e. Both numbers are rounded and shipped in the `complete` event for the GoGreenBox.

These are **estimates**, calibrated to the order of magnitude of OpenAI-class models on Azure East US. Honest disclosure for the demo.

---

## 9. PII guardrail

`app/guardrails/pii_guardrail.py` — regex-based mask before LLM, regex-based mask after LLM.

### What it does

- `mask_query(query)` — masks `transaction_id`, `account_number`, `ssn`, `credit_card`, `phone`, `email`, `routing_number` with type-specific masks (last-4 visible for cards/SSN/phone; emails as `ab***@domain`).
- `mask_response(response)` — same patterns, replaces matches with `[TYPE]`.
- `validate_safe_aggregation(query)` — blocks queries that explicitly ask for PII (e.g. *"give me transaction id 12345"*).

### Status — partially incident-domain-aligned

This module is a project-1 carry-over (personal finance domain). The regex patterns are still useful (`email`, `phone`, `credit_card` apply universally), but `validate_safe_aggregation` still keys off finance terms (`merchant name · transaction id · account number`). It works defensively — it errs on the side of "safe" — but its block-list isn't tuned to the incident domain.

**Rebuild action:** Rewrite `validate_safe_aggregation` against incident-domain unsafe queries (e.g. asking for raw customer emails / SSN from tickets). Keep the masker; replace the blocker.

---

## 10. C-RAG retry engine — built but unwired

`app/core/crag_retry.py` exists. It implements three query refinement strategies on a confidence miss:

| Attempt | Strategy             | Effect                                  | n_results |
|---------|----------------------|-----------------------------------------|-----------|
| 1       | Query Expansion      | Add related terms / synonyms (fast LLM) | 7         |
| 2       | Query Simplification | Strip to core intent                    | 5         |
| 3       | Query Rephrasing     | Different wording, same meaning         | 10        |

**It is never invoked.** `query_service.stream_query` computes confidence, emits the `confidence_check` event with `should_retry`, and stops. No retry loop fires.

**Rebuild action:** After `confidence_check`, if `should_retry`, call `crag.refine_query(query, attempt)`, re-run the agent loop, emit `retry_start` and a fresh `agent_start` cycle (the visualizer's `R2`/`R3` badge logic already supports this). Cap at `MAX_RETRIES=3`.

---

## 11. Mock mode — instant demos without the LLM

`USE_MOCK=true` in `.env` triggers `_mock_stream`. It emits the **exact same SSE event sequence** with realistic timings (`agent_start → 0.3-1s sleep → agent_complete`) and a hand-crafted markdown response. Three pre-built sources, scripted follow-ups.

Why this matters:
- **Demo resilience** — if the TCS endpoint is slow or unreachable on conference Wi-Fi, the demo still works.
- **Frontend dev** — UI engineers can iterate without touching the backend agents.
- **Snapshot testing** — deterministic outputs make it easy to assert visualizer behaviour.

`USE_MOCK=false` (default) routes through the real agents.

---

## 12. End-to-end flow — mermaid

```mermaid
sequenceDiagram
    participant Client
    participant API as /api/v1/explain
    participant QS as QueryService
    participant Guard as PIIGuardrail
    participant Orch as Orchestrator
    participant Ret as RetrievalAgent
    participant Sub as Sub-agents (RC/Res/Risk/Exec)
    participant Ver as VerificationAgent
    participant Conf as ConfidenceScorer
    participant LLM as TCS GenAI

    Client->>API: POST { query }
    API->>QS: stream_query(query)
    QS-->>Client: query_received
    QS->>Guard: validate + mask
    Guard-->>QS: masked_query
    QS->>Orch: route_query(masked)
    Orch->>LLM: classify (fast model)
    LLM-->>Orch: { intent, agents, format }
    Orch-->>QS: routing
    QS-->>Client: orchestrator_decision

    alt intent = conversation
        QS->>Orch: handle_conversation
        Orch->>LLM: persona response (main)
        LLM-->>Orch: text
        QS-->>Client: text_delta × N + complete
    else
        loop each agent
            QS-->>Client: agent_start
            QS->>Ret/Sub: process(masked)
            Ret/Sub->>LLM: embed + query + generate
            LLM-->>Ret/Sub: response + contexts
            QS-->>Client: rag_retrieval (only on Retrieval)
            QS-->>Client: agent_complete
        end
        QS->>Ver: verify(combined, contexts)
        Ver->>LLM: cross-check
        LLM-->>Ver: { verified, contradictions, … }
        QS-->>Client: verification_result + agent_complete

        QS->>Conf: score_overall(retrieval, response, routing)
        Conf-->>QS: { score, level, breakdown }
        QS-->>Client: confidence_check
        QS-->>Client: text_delta × N
        QS->>LLM: generate followups (fast model)
        LLM-->>QS: 3 questions
        QS-->>Client: followup_questions
        QS-->>Client: complete (totals, sources, confidence)
    end
```

---

## 13. Design decisions — quick rationale table

| Decision                                          | Rationale                                                       |
|---------------------------------------------------|------------------------------------------------------------------|
| One ticket = one chunk                             | Tickets are atomic semantic units; sub-chunking destroys co-occurrence |
| Front-loaded `[type \| priority \| status \| product]` header | Embedders weight early tokens; this drives semantic match |
| Resolution only for Closed tickets                 | Open-ticket resolutions are noise / placeholders               |
| Separate fast LLM for orchestrator + follow-ups    | Tight, bounded tasks; latency on critical path                 |
| Single main LLM for all 6 domain agents            | Consistent voice and reasoning quality                         |
| ChromaDB persistent local                          | Zero ops, hackathon-fit, swappable for hosted later            |
| Sequential agent execution (today)                 | Simplicity; verification needs all priors. **Rebuild: parallelise the independents** |
| Verification last, on combined response           | Hallucinations are easier to spot in the final synthesis        |
| Confidence as 3-signal blend (0.4·R + 0.4·Resp + 0.2·Routing) | Each captures a different failure mode             |
| Word-count × 1.3 for token estimate                | Pragmatic; avoids a tokenizer dependency on critical path      |
| Mock mode toggle in `.env`                         | Demo resilience + frontend dev independence                    |

---

## 14. Gaps & rebuild actions

| #  | Gap                                                   | Rebuild action                                                |
|----|--------------------------------------------------------|----------------------------------------------------------------|
| 1  | Agents run sequentially despite the visualizer implying parallel execution | `asyncio.gather` for retrieval + root_cause + resolution + risk; verification still runs last |
| 2  | C-RAG retry never fires                                | After `confidence_check`, call `retry_engine` if `should_retry`; emit `retry_start` events; cap at 3 attempts |
| 3  | `verification_result.confidence_adjustment` ignored    | Apply to the confidence score before `confidence_check` is emitted |
| 4  | PII guardrail's blocker is finance-domain              | Rewrite `validate_safe_aggregation` for ticket-domain unsafe queries |
| 5  | `app/core/chunking_strategy.py` is dead code           | Delete or move to `legacy/` |
| 6  | Frontend `SettingsSlideover` doesn't actually configure the backend | Add `settings` field to `/explain` request body; thread through `BaseAgent.retrieve_context` and LLM constructor |
| 7  | Stale `data/chroma_incidents/<uuid>/` folders accumulate | Add `shutil.rmtree(CHROMA_PATH)` before re-creating client in ingest script |
| 8  | `risk_data` extracted but not surfaced in UI           | Render a structured Risk Card in the AIBubble |
| 9  | No agent-level evaluation harness                      | Add a small set of golden incident queries with expected sections / citations |
| 10 | No structured logging                                  | Replace bare `logger = logging.getLogger(__name__)` with `structlog` (already in `requirements.txt`) |

---

## 15. Demo talking points (90 seconds, RAG-focused)

> *"The system has six specialised agents. **Each one has a single job.** Retrieval finds 8 similar tickets in milliseconds. Root Cause builds a hypothesis with evidence. Resolution gives you immediate, short-term, long-term steps. Risk produces a structured JSON — SLA breach probability, escalation path, business impact. Verification cross-checks the whole answer for hallucinations. Executive Summary writes a stakeholder report."*
>
> *"They're orchestrated by a fast classifier — a 7-intent router. Ask 'Hi' and it bypasses every agent and just chats. Ask for a P1 incident analysis and it runs all six. **No wasted tokens, no wasted seconds.**"*
>
> *"Every retrieval is grounded — the citations are real ticket IDs, the chunks are pulled directly from the vector store. Every response gets a confidence score with three breakdowns: how well we retrieved, how well we generated, how confident the routing was. **If confidence drops below 0.55, the system knows it's wobbly and surfaces that — instead of pretending."*
>
> *"And it all streams. You don't wait 5 seconds and get a wall of text — you watch it think, agent by agent, in the right panel."*

---

## 16. File map

| File                                          | Role                                              |
|-----------------------------------------------|---------------------------------------------------|
| `scripts/ingest_tickets.py`                   | Kaggle CSV → ChromaDB; chunking + metadata        |
| `app/core/config.py`                          | `.env` → Pydantic settings                        |
| `app/core/llm.py`                             | TCS GenAI `main_llm` (DeepSeek-V3) + `fast_llm` (gpt-4o-mini) |
| `app/core/embeddings.py`                      | TCS `text-embedding-3-large`                      |
| `app/core/vectorstore.py`                     | ChromaDB persistent client + `incident_tickets` collection |
| `app/core/confidence_scorer.py`               | 3-signal retrieval + 4-signal response + overall  |
| `app/core/crag_retry.py`                      | Query refinement strategies (built, **unwired**)  |
| `app/core/chunking_strategy.py`               | **Dead code** — finance-domain, unused            |
| `app/agents/base_agent.py`                    | Abstract base with `retrieve_context` + `generate_response` |
| `app/agents/orchestrator.py`                  | Intent classifier + conversation bypass           |
| `app/agents/retrieval_agent.py`               | 8-doc retrieval + summary                         |
| `app/agents/root_cause_agent.py`              | Primary cause + factors + evidence                |
| `app/agents/resolution_agent.py`              | Immediate / short-term / long-term steps          |
| `app/agents/risk_agent.py`                    | Structured JSON + prose                           |
| `app/agents/verification_agent.py`            | Cross-check, JSON output                          |
| `app/agents/executive_summary_agent.py`       | Stakeholder summary                               |
| `app/guardrails/pii_guardrail.py`             | Regex mask + (legacy) finance blocker             |
| `app/services/query_service.py`               | Pipeline orchestrator + SSE generator + mock mode |
