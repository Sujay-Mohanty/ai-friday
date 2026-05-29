# 03 — Application Context

> **Audience:** Anyone joining the project — engineers, product, demo presenters. This is the master reference. The other two docs (`01-visualizer.md`, `02-agentic-rag-system.md`) go deeper on their respective halves; this one ties everything together.

---

## 1. The product

**Operations Intelligence Agent** — an enterprise AI copilot for IT operations and customer support teams.

**One-line pitch:** *"Describe an incident; the agent retrieves similar historical cases, diagnoses the root cause, recommends a fix, scores SLA risk, verifies for hallucinations, and writes an executive summary — and shows you every step of its reasoning live."*

**Why it matters:** Most copilots are black boxes. This one is a glass box — every retrieval, every agent, every confidence score is exposed in the right-side visualizer. Trust comes from transparency, not from the model's name.

---

## 2. Architecture at a glance

```
┌──────────────────────────────────────────────────────────────────────────┐
│                          Browser (Vite + React)                          │
│  ┌──────────┬───────────────────────┬────────────────────────────────┐   │
│  │ Sessions │       ChatThread      │   Intelligence Panel           │   │
│  │ (Left)   │   (Markdown + meta)   │   (TraceCanvas + EventLog)     │   │
│  └──────────┴───────────────────────┴────────────────────────────────┘   │
│                              │                                           │
│                  fetch / SSE  │   axios (REST)                            │
└──────────────────────────────│───────────────────────────────────────────┘
                               ▼
┌──────────────────────────────────────────────────────────────────────────┐
│                          FastAPI (Uvicorn :8000)                          │
│   /api/v1/explain  (SSE stream)    /api/v1/query  (sync)                  │
│   /api/v1/stats    /api/v1/health  /api/v1/feedback                       │
│                                                                          │
│   QueryService                                                           │
│     ├─ PIIGuardrail          (mask in/out)                               │
│     ├─ Orchestrator          (intent → agent list, fast LLM)             │
│     ├─ 6 Agents              (each: retrieve → generate, main LLM)       │
│     ├─ ConfidenceScorer      (retrieval × response × routing)            │
│     └─ CRAGRetryEngine       (built, unwired)                            │
└──────────────────────────────────────────────────────────────────────────┘
                               │
              ┌────────────────┼────────────────┐
              ▼                ▼                ▼
       ┌───────────┐    ┌────────────┐   ┌────────────────┐
       │ ChromaDB  │    │ TCS GenAI  │   │ Kaggle dataset │
       │ (local)   │    │ (DeepSeek- │   │ (one-time      │
       │ ~8.5K     │    │  V3 + 4o-  │   │  ingest)       │
       │ tickets   │    │  mini +    │   └────────────────┘
       └───────────┘    │  embed-3)  │
                        └────────────┘
```

**Three runtime concerns:**
1. **Frontend** — Vite dev server on `:5173`, proxies `/api → :8000`.
2. **Backend** — Uvicorn on `:8000`, FastAPI app, single Python process.
3. **External** — TCS GenAI endpoint (`https://genailab.tcs.in`, OpenAI-compatible).

**One artefact per developer machine:** `data/chroma_incidents/chroma.sqlite3` plus per-collection HNSW index folders. ~100 MB after ingest.

---

## 3. Tech stack

### Backend (Python 3.11)

| Component       | Choice                              | Why                                                  |
|-----------------|-------------------------------------|------------------------------------------------------|
| HTTP framework  | **FastAPI**                         | Native async, Pydantic models, OpenAPI auto-docs, built-in SSE via `StreamingResponse` |
| ASGI server     | **Uvicorn**                         | Standard FastAPI pairing; `--reload` for dev         |
| LLM SDK         | **LangChain** + `langchain-openai`  | LLM-agnostic interface; OpenAI-compatible endpoint configurable via `base_url` |
| LLM provider    | **TCS GenAI**                       | DeepSeek-V3 (main), gpt-4o-mini (fast), text-embedding-3-large |
| Vector store    | **ChromaDB** (persistent)           | Zero-ops, file-backed, drop-in for hosted later       |
| Validation      | **Pydantic v2** + `pydantic-settings` | Type-safe `.env` loading; request/response models    |
| HTTP client     | **httpx** (`verify=False`)           | Required for the corporate TCS endpoint               |
| Data loading    | **pandas** + `kagglehub`            | One-shot dataset download + transform                 |
| PII             | Custom regex (`pii_guardrail.py`)    | No external dep needed for the patterns we cover      |
| Logging         | `logging` (stdlib) — `structlog` queued for rebuild | Pragmatic for now |

### Frontend (Node 18+)

| Component       | Choice                              | Why                                                  |
|-----------------|-------------------------------------|------------------------------------------------------|
| Build tool      | **Vite 5**                          | <1s cold start; fast HMR; native ESM                  |
| UI framework    | **React 18**                        | Concurrent rendering smooths SSE deltas               |
| Language        | **TypeScript 5**                    | Type-safety on the SSE event protocol                 |
| Styling         | **Tailwind 3 + CSS variables**      | Utility classes + theme-token vars (dark mode)        |
| Markdown        | **react-markdown + remark-gfm**     | Real React tree (no `dangerouslySetInnerHTML`); GFM tables |
| HTTP client     | **axios** (REST), native `fetch` (SSE) | Axios for ergonomic REST; fetch+ReadableStream needed for POST-body SSE |
| State           | `useState` + custom reducer hook    | One stream at a time; no global store needed          |
| Animations      | SVG SMIL + CSS keyframes            | Zero JS animation lib; native browser primitives      |

### What we deliberately did not use

- **Redux / Zustand / Jotai** — overkill for one stream at a time.
- **react-query / SWR** — SSE doesn't fit the cache model.
- **Radix / shadcn / MUI / Chakra** — custom design language; UI kits would fight our CSS.
- **Framer Motion** — SVG SMIL + CSS keyframes are enough.
- **Recharts / d3 / Cytoscape** — fixed pipeline graph, hand-rolled SVG is lighter.
- **WebSockets** — one-way server-to-client; SSE is the right protocol.
- **react-router** — single route. Share = `window.location.href`.
- **zod / io-ts** — small, well-known SSE contract; `try/catch JSON.parse` is acceptable.

---

## 4. Request lifecycle — what happens when the user hits Enter

```mermaid
sequenceDiagram
    participant U as User
    participant FE as React App
    participant API as FastAPI /explain
    participant QS as QueryService
    participant Orch as Orchestrator (fast LLM)
    participant Agents as 6 Agents (main LLM)
    participant Chroma as ChromaDB
    participant Conf as ConfidenceScorer

    U->>FE: types query, Enter
    FE->>FE: openRight(), reset(), append UserBubble
    FE->>API: POST /api/v1/explain { query }
    API->>QS: stream_query(query)

    QS-->>FE: query_received
    QS->>QS: pii_guardrail.mask_query
    QS->>Orch: route_query(masked)
    Orch->>Orch: classify_query (fast LLM, JSON)
    Orch-->>QS: { intent, agents[], format }
    QS-->>FE: orchestrator_decision

    alt conversation intent
        QS->>Orch: handle_conversation (main LLM)
        QS-->>FE: text_delta × N + complete
    else
        loop each agent (sequentially)
            QS-->>FE: agent_start
            QS->>Agents: agent.process(masked)
            Agents->>Chroma: query(embedding, n_results)
            Chroma-->>Agents: contexts[]
            Agents->>Agents: generate_response (main LLM)
            Agents-->>QS: { response, contexts }
            opt agent == retrieval
                QS-->>FE: rag_retrieval (sources[])
            end
            QS-->>FE: agent_complete (duration, summary)
        end

        QS->>Agents: verification.verify(combined, contexts)
        QS-->>FE: verification_result
        QS-->>FE: agent_complete (verification)

        QS->>Conf: score_overall(retrieval, response, routing)
        QS-->>FE: confidence_check
        QS-->>FE: text_delta × N (final markdown)
        QS->>Orch: generate followups (fast LLM)
        QS-->>FE: followup_questions
        QS-->>FE: complete (totals, sources, confidence)
    end

    FE->>FE: commit assistant message, persist session
```

Total time end-to-end: ~5s for `full_analysis`, <1s for `conversation`, ~1.5–2s for the smaller intents.

---

## 5. Project structure

```
project-2/
├── .env                              # provider, API keys, USE_MOCK
├── README.md
├── IMPLEMENTATION_PLAN.md            # original design doc
├── requirements.txt                  # python deps
├── sources/                          # ← these reference docs
│   ├── 01-visualizer.md
│   ├── 02-agentic-rag-system.md
│   └── 03-application-context.md
│
├── app/
│   ├── main.py                       # FastAPI app, CORS, route registration
│   ├── core/
│   │   ├── config.py                 # Pydantic settings (.env)
│   │   ├── llm.py                    # main_llm + fast_llm (TCS GenAI)
│   │   ├── embeddings.py             # text-embedding-3-large (TCS)
│   │   ├── vectorstore.py            # ChromaDB persistent client
│   │   ├── confidence_scorer.py      # 3-signal retrieval + 4-signal response
│   │   ├── crag_retry.py             # built, unwired (gap)
│   │   └── chunking_strategy.py      # dead code, finance domain (gap)
│   ├── agents/
│   │   ├── base_agent.py             # abstract: retrieve_context + generate_response
│   │   ├── orchestrator.py           # intent classifier + persona bypass
│   │   ├── retrieval_agent.py
│   │   ├── root_cause_agent.py
│   │   ├── resolution_agent.py
│   │   ├── risk_agent.py             # JSON-in-prose
│   │   ├── verification_agent.py     # cross-check pass
│   │   └── executive_summary_agent.py
│   ├── guardrails/
│   │   └── pii_guardrail.py          # regex masking (finance-domain blocker — gap)
│   ├── services/
│   │   └── query_service.py          # the pipeline + SSE generator + mock mode
│   ├── models/
│   │   └── api_models.py             # Pydantic request/response schemas
│   └── api/
│       └── routes/
│           ├── query_api.py          # POST /api/v1/query
│           ├── explain.py            # POST /api/v1/explain (SSE)
│           ├── stats_api.py          # GET  /api/v1/stats
│           ├── health.py             # GET  /api/v1/health
│           └── feedback_api.py       # POST /api/v1/feedback (in-memory)
│
├── scripts/
│   └── ingest_tickets.py             # Kaggle CSV → ChromaDB
│
├── data/
│   ├── customer_support_tickets.csv  # optional local copy
│   └── chroma_incidents/             # vector store (created on ingest)
│
└── frontend/
    ├── package.json                  # react, axios, react-markdown
    ├── vite.config.ts                # /api proxy to :8000
    ├── tailwind.config.js
    ├── index.html
    └── src/
        ├── main.tsx                  # React 18 root
        ├── App.tsx                   # 3-panel shell + session state
        ├── index.css                 # CSS variables, keyframes, prose styles
        ├── types/
        │   ├── trace.ts              # TraceState, TraceEvent, Source
        │   └── index.ts              # Message, Session
        ├── hooks/
        │   ├── useTraceStream.ts     # SSE fetch + reducer
        │   └── useTheme.ts           # data-theme attribute toggle
        ├── services/
        │   └── api.ts                # axios client
        └── components/
            ├── NavBar.tsx
            ├── LeftPanel.tsx         # session history + search
            ├── ChatThread.tsx
            ├── UserBubble.tsx
            ├── AIBubble.tsx          # markdown + metadata row
            ├── ProcessingIndicator.tsx
            ├── ConfidenceBadge.tsx
            ├── CitationChips.tsx
            ├── SourceDialog.tsx      # full-chunk modal
            ├── GoGreenBox.tsx        # CO₂ estimate
            ├── FollowUpChips.tsx
            ├── ResponseActionRow.tsx # copy / export
            ├── PromptInputBar.tsx    # textarea + voice + upload
            ├── RightPanel.tsx        # tabs: trace | sources
            ├── TraceCanvas.tsx       # SVG pipeline graph
            ├── TraceNode.tsx         # foreignObject HTML card
            ├── TraceEdge.tsx         # bezier + animation
            ├── EventLog.tsx          # monospaced timeline
            ├── SourcesTab.tsx
            ├── SettingsSlideover.tsx # decorative — gap
            └── ThemeToggle.tsx
```

---

## 6. Backend — at a glance

### 6.1 Configuration

`.env`:
```
PROVIDER=tcs
TCS_API_KEY=sk-...
BASE_URL=https://genailab.tcs.in
TCS_MAIN_MODEL=azure_ai/genailab-maas-DeepSeek-V3-0324
TCS_FAST_MODEL=azure/genailab-maas-gpt-4o-mini
TCS_EMBED_MODEL=azure/genailab-maas-text-embedding-3-large
USE_MOCK=false
```

Loaded via `app/core/config.py` (Pydantic Settings). All other modules import `from app.core.config import settings`.

### 6.2 LLM construction — `app/core/llm.py`

```python
import httpx
from langchain_openai import ChatOpenAI
client = httpx.Client(verify=False)

main_llm = ChatOpenAI(base_url=settings.BASE_URL, model=settings.TCS_MAIN_MODEL,
                     api_key=settings.TCS_API_KEY, http_client=client, temperature=0.2)

fast_llm = ChatOpenAI(base_url=settings.BASE_URL, model=settings.TCS_FAST_MODEL,
                     api_key=settings.TCS_API_KEY, http_client=client, temperature=0.1)
```

**Two LLMs, one provider:**
- `main_llm` — DeepSeek-V3, temperature 0.2 — used by all 6 domain agents.
- `fast_llm` — gpt-4o-mini, temperature 0.1 — used for orchestrator intent classification and follow-up generation. These tasks are bounded and latency-sensitive.

**Why TCS GenAI:** The endpoint is OpenAI-compatible. Swap models with one env var; no code changes.

### 6.3 Routes — `app/main.py`

```python
app.add_middleware(CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173"], ...)

app.include_router(query_router,    prefix="/api/v1", tags=["Query"])
app.include_router(explain_router,  prefix="/api/v1", tags=["Explain"])
app.include_router(stats_router,    prefix="/api/v1", tags=["Stats"])
app.include_router(health_router,   prefix="/api/v1", tags=["Health"])
app.include_router(feedback_router, prefix="/api/v1", tags=["Feedback"])
```

| Method | Path                | Purpose                                                    |
|--------|---------------------|------------------------------------------------------------|
| POST   | `/api/v1/explain`   | **SSE stream** — full agent trace + answer (the core endpoint) |
| POST   | `/api/v1/query`     | Synchronous JSON response — for clients that don't want streaming |
| GET    | `/api/v1/stats`     | KB stats: ticket count + ingestion status                  |
| GET    | `/api/v1/health`    | Liveness check                                             |
| POST   | `/api/v1/feedback`  | Records (currently in-memory) thumbs/rating per `query_id` |

### 6.4 The SSE generator — `app/api/routes/explain.py`

```python
@router.post("/explain")
async def explain_query(request: ExplainRequest):
    async def event_generator():
        async for event in get_service().stream_query(request.query, request.context_id):
            yield f"data: {json.dumps(event)}\n\n"

    return StreamingResponse(event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache",
                 "Connection": "keep-alive",
                 "X-Accel-Buffering": "no"})       # disable proxy buffering
```

The `X-Accel-Buffering: no` header tells reverse proxies (nginx) not to buffer the stream — critical for sub-second event delivery.

### 6.5 The pipeline — `app/services/query_service.py`

(Detailed in `02-agentic-rag-system.md` §8.) Summary of the streaming path:

1. Validate + mask the query (PII guardrail).
2. Classify intent (fast LLM).
3. If `conversation`, persona reply directly. Done.
4. Else, for each agent in `routing.agents` (sequential, with `asyncio.sleep(0.05)` between), call `agent.process()`. Pool all contexts.
5. Run verification on the combined response + pooled contexts.
6. Compute confidence (3 retrieval signals × 4 response signals × routing).
7. Stream the assembled markdown in 80-char chunks (15 ms apart).
8. Generate 3 follow-up questions (fast LLM).
9. Emit `complete` with totals.

**Mock mode** (`USE_MOCK=true`): `_mock_stream` emits the same event sequence with realistic timings, no LLM calls. For demos with flaky network.

---

## 7. Frontend — at a glance

(Detailed in `01-visualizer.md`.) Three panels:

### 7.1 Left panel — session history

`LeftPanel.tsx`. Collapsible (40px rail when closed, 260px when open). Persists sessions to `localStorage` under `oia_sessions`. Groups by Today / Yesterday / Older. Search box filters by title (the first 40 chars of the query).

### 7.2 Centre — chat thread

`ChatThread.tsx` + `PromptInputBar.tsx`. The thread renders `UserBubble`s and `AIBubble`s. While a stream is in flight, a `ProcessingIndicator` (or the live-streaming `AIBubble` once `text_delta`s start) appears at the bottom.

`AIBubble` renders the markdown response via `react-markdown + remark-gfm`, with a metadata row below: `ConfidenceBadge` · `CitationChips` · `GoGreenBox` · `FollowUpChips` · `ResponseActionRow` (copy, export).

`PromptInputBar` has:
- Auto-resizing textarea (max 160 px).
- File-attach button (decorative — appends `[Attached: filename]` to the input).
- Voice input via `webkitSpeechRecognition`.
- Send / Stop button (Stop calls `abort()` on the SSE stream).
- `Enter` to send, `Shift+Enter` for newline.

### 7.3 Right panel — Intelligence Panel

`RightPanel.tsx`. Opens automatically when a query is submitted (`openRight` in `App.tsx`). Two tabs:

- **Trace** — `TraceCanvas` (SVG pipeline graph) + `EventLog` (monospaced timeline).
- **Sources** — `SourcesTab` cards; click any → `SourceDialog` modal with full chunk text.

The **mutual exclusion rule** (`right open → left auto-collapses`) keeps the central thread breathable on smaller screens.

### 7.4 The data spine — `useTraceStream`

`frontend/src/hooks/useTraceStream.ts`. A custom hook that:
- Opens a `fetch` POST to `/api/v1/explain` with an `AbortController`.
- Reads the response body via `getReader()`, splits SSE lines on `\n`, parses `data: {...}`.
- Reduces every event into a single `TraceState` (the visualizer's state shape).
- Exposes `streamQuery`, `abort`, `reset`, plus the live `state` and `isStreaming` flag.

Why a custom reducer (not Redux): one stream at a time, fixed event protocol, types are exhaustive. Ten cases in a switch statement.

---

## 8. Cross-cutting concerns

### 8.1 Streaming protocol

12 SSE event types: `query_received`, `orchestrator_start`, `orchestrator_decision`, `agent_start`, `rag_retrieval`, `confidence_check`, `agent_complete`, `verification_result`, `assembly_start`, `text_delta`, `followup_questions`, `complete`.

Frontend reducer fully exhaustive over the protocol. Backend emits in a strict order. Adding a new event type requires: (1) backend emit, (2) `TraceEvent` type, (3) reducer case.

### 8.2 State management

| Scope             | Where                                               |
|-------------------|-----------------------------------------------------|
| Live stream state | `useTraceStream.state` (reducer)                    |
| Chat history      | `App.tsx` `messages: Message[]`                     |
| Sessions          | `App.tsx` `sessions: Session[]` + `localStorage`    |
| Theme             | `useTheme` (`data-theme` attribute on `<html>`)     |
| Settings          | `App.tsx` `settings` (frontend-only, unused — gap)  |

### 8.3 Theming

CSS variables defined twice in `index.css` — once under `:root` (light), once under `[data-theme="dark"]`. `useTheme` toggles the attribute. Zero React re-renders on theme change; the browser re-resolves `var(--…)` references natively.

The right panel has a fixed dark background regardless of theme — the trace canvas glow effects need it.

### 8.4 Persistence

- **Sessions** → `localStorage["oia_sessions"]` (JSON-serialized array of `Session`).
- **Theme** → `localStorage["theme"]` (`"dark"` | `"light"`).
- **Backend feedback** → in-memory list (`_feedback_store`). Lost on restart. **Rebuild action: persist to disk or DB.**
- **Chat history** is **not** sent to the backend per query. Each query is independent — no conversation memory in the agents today. **Rebuild action: thread `context_id` through and let agents see prior turns.**

### 8.5 PII handling

Regex-based masking before LLM (`mask_query`) and after (`mask_response`). Patterns cover credit cards, SSN, phone, email, account numbers, transaction IDs. Type-specific masks (last-4 visible). Currently includes a finance-domain blocker that's a project-1 carry-over (gap — see §10).

### 8.6 Confidence scoring

Per-response, three numbers + a level (HIGH ≥ 0.80, MEDIUM ≥ 0.55, LOW < 0.55):
- **Retrieval** — distance-similarity + result count + metadata relevance.
- **Response** — length + specificity + grounding (vs retrieved metadata) + uncertainty penalty.
- **Routing** — orchestrator's self-reported confidence in the intent classification.

Surfaced in the SSE `confidence_check` event and again in `complete.confidence`. Drives the UI badge with a click-to-expand breakdown.

### 8.7 CO₂ estimate

`tokens × 0.025g / 1000 → kg CO₂e`. Order-of-magnitude estimate, not an audit. Goal: make the cost visible. Renders in the GoGreenBox under each response.

---

## 9. Configuration & environment

### 9.1 Environment variables (`.env`)

| Var               | Default                                              | Purpose                              |
|-------------------|------------------------------------------------------|---------------------------------------|
| `PROVIDER`        | `tcs`                                                | Provider toggle (kept for legacy)     |
| `TCS_API_KEY`     | (set per developer)                                  | TCS GenAI key                         |
| `BASE_URL`        | `https://genailab.tcs.in`                            | TCS endpoint                          |
| `TCS_MAIN_MODEL`  | `azure_ai/genailab-maas-DeepSeek-V3-0324`            | Main reasoning model (agents)         |
| `TCS_FAST_MODEL`  | `azure/genailab-maas-gpt-4o-mini`                    | Fast model (orchestrator + followups) |
| `TCS_EMBED_MODEL` | `azure/genailab-maas-text-embedding-3-large`         | Embeddings for retrieval              |
| `USE_MOCK`        | `false`                                              | If true, bypass agents with a scripted demo response |

### 9.2 First-time setup

```bash
# Backend
cd project-2
python -m venv venv
venv\Scripts\activate                  # Windows
pip install -r requirements.txt
python scripts/ingest_tickets.py       # Kaggle → ChromaDB (~10 min on first run)
uvicorn app.main:app --reload --port 8000

# Frontend
cd frontend
npm install
npm run dev                             # http://localhost:5173
```

### 9.3 Smoke tests

- `GET http://localhost:8000/api/v1/health` → `{"status": "ok"}`
- `GET http://localhost:8000/api/v1/stats` → `{"total_tickets": 8469, ...}`
- Open `http://localhost:5173`, type any query, watch the right panel light up.

---

## 10. Design decisions — quick rationale

| Decision                                        | Rationale                                                       |
|-------------------------------------------------|------------------------------------------------------------------|
| **Multi-agent over single big prompt**          | Composability, visibility, failure isolation, prompt-iteration  |
| **Separate fast LLM for orchestrator + followups** | Latency-sensitive bounded tasks; saves seconds end-to-end     |
| **One ticket = one chunk**                      | Ticket is the natural semantic unit; sub-chunking destroys context |
| **High-signal header at front of chunk**        | Embedding models weight early tokens; drives semantic match     |
| **ChromaDB persistent local**                   | Zero ops for the demo; swappable to hosted (Pinecone/Weaviate)  |
| **SSE over WebSockets**                         | One-way server→client; no handshake / ping overhead              |
| **POST + ReadableStream over EventSource**      | EventSource is GET-only and not abortable — both deal-breakers   |
| **Hand-rolled SSE reducer over Redux**          | One stream at a time; fixed protocol; types are exhaustive       |
| **CSS variables + `data-theme` over React context** | Zero re-renders on theme toggle; pure browser CSS resolution |
| **`foreignObject` HTML inside SVG canvas**      | Native flexbox, ellipsis, hover, shared keyframes — instead of SVG `<text>` math |
| **react-markdown over `dangerouslySetInnerHTML`** | Safe React tree; reconciliation works; no XSS surface         |
| **Verification last, on combined response**     | Hallucinations easier to spot in the synthesised whole          |
| **Confidence as 0.4·R + 0.4·Resp + 0.2·Routing** | Each weights captures a different failure mode                  |
| **Mock mode toggle**                            | Demo resilience + frontend-only iteration                       |
| **No UI kit (shadcn / Radix / MUI)**            | Custom design language; full CSS control; zero bundle bloat     |

---

## 11. Known gaps & rebuild actions

These are all **artefacts of hackathon velocity**, not principled design choices. The rebuild should fix each.

### Backend gaps

| #  | Gap                                                       | Action                                                            |
|----|------------------------------------------------------------|--------------------------------------------------------------------|
| 1  | Agents run **sequentially** despite the visualizer suggesting parallel | Wrap independents (retrieval + root_cause + resolution + risk) in `asyncio.gather`. Verification still runs after. |
| 2  | **C-RAG retry never fires**                                | After `confidence_check`, if `should_retry`, call `crag.refine_query` and re-run the agent loop. Cap at 3 attempts. |
| 3  | `verification.confidence_adjustment` is **ignored**        | Apply the delta to the final score before emitting `confidence_check`. |
| 4  | PII guardrail's blocker is **finance-domain**              | Rewrite `validate_safe_aggregation` for incident-domain unsafe queries (raw customer PII from tickets). |
| 5  | `app/core/chunking_strategy.py` is **dead code**           | Delete or move to `legacy/`.                                       |
| 6  | **No conversation memory** — every query is independent    | Thread `context_id` through `/explain`; let agents see prior turns. |
| 7  | Feedback store is **in-memory**                            | Persist to a small table (`feedback.jsonl` or SQLite).             |
| 8  | Stale `data/chroma_incidents/<uuid>/` folders accumulate   | `shutil.rmtree(CHROMA_PATH)` before re-creating client in `ingest_tickets.py`. |
| 9  | `risk_data` JSON extracted but **not surfaced** in UI      | Render a structured Risk Card in `AIBubble`.                       |
| 10 | No structured logging                                      | Replace stdlib `logging` with `structlog` (already in requirements). |
| 11 | No agent eval harness                                      | Golden-set of incident queries + expected sections / citations.    |

### Frontend gaps

| #  | Gap                                                     | Action                                                              |
|----|----------------------------------------------------------|----------------------------------------------------------------------|
| 12 | `SettingsSlideover` is **decorative** — settings don't reach the backend | Add `settings` field to `/explain` request body; thread to `BaseAgent.retrieve_context` and LLM constructor. |
| 13 | `verificationResult` is in `TraceState` but **never displayed** | Add a "✓ Verified" / "⚠ X issues" pill in the metadata row.   |
| 14 | **Tailwind is underused** — most styles are inline objects | Pick one source of truth: either fully Tailwind classes or fully inline + variables. |
| 15 | **No accessibility audit** — SVG nodes lack `<title>`, EventLog isn't `role="log"` | Add ARIA labels; make the trace canvas screenreader-friendly. |
| 16 | File attach in `PromptInputBar` is **decorative**       | Wire to a `/api/v1/upload` endpoint; embed file content in the query. |
| 17 | Voice input has **no error UI** if the browser doesn't support `webkitSpeechRecognition` | Hide the mic button when unsupported. |
| 18 | No **virtualisation** on EventLog or session list      | If lists grow, drop in `react-window`.                              |
| 19 | No **share** beyond URL copy                            | Generate a stable `query_id`-based shareable link.                  |

---

## 12. Demo script (5 minutes)

> *"Operations Intelligence Agent — an enterprise incident copilot built on TCS GenAI."*
>
> **[Open the app]** *"Clean three-panel layout, light mode by default. Knowledge base shows 8,469 tickets indexed."*
>
> **[Type:]** *"Analyse this incident: users cannot log in after the latest deployment. Priority P1."*
>
> **[Hit Enter]** *"Watch the right panel auto-open. The orchestrator classifies — `full_analysis` intent — and queues all six agents. They light up in sequence."*
>
> **[Point to RAG Hub]** *"Retrieval finds 8 similar tickets in 270 ms. The rotating ring is the vector store actively serving."*
>
> **[Point to RootCause node]** *"Root Cause builds a hypothesis with evidence. Resolution stages immediate, short-term, long-term fixes. Risk produces a structured JSON — SLA breach probability, escalation path, business impact. Verification cross-checks the whole answer."*
>
> **[Final answer streams in]** *"Markdown formatted, sectioned. **Confidence 0.87 — High.** Click the badge — see the breakdown. Three breakdowns: how well we retrieved, generated, routed."*
>
> **[Click a citation chip]** *"Exact source chunk, with similarity score. No black box — every claim has a receipt."*
>
> **[Point to GoGreenBox]** *"Every response shows its CO₂ footprint. 0.000021 kg — order of magnitude, but visible."*
>
> **[Click a follow-up]** *"It's already anticipated three follow-ups. Click one — fires the next query."*
>
> **[Settings panel]** *"Provider toggle, retrieval strategy, top-K, temperature."*  *(privately to the team: today the panel is decorative; the rebuild wires it up)*
>
> **[Theme toggle]** *"Light/dark — instant, full UI."*
>
> *"Most copilots give you an answer. **We show you the reasoning.** Every agent, every retrieval, every score — live. **Trust comes from transparency.**"*

---

## 13. References

- `01-visualizer.md` — frontend deep dive (SVG canvas, SSE reducer, library choices).
- `02-agentic-rag-system.md` — backend deep dive (ingestion, agents, orchestrator, pipeline).
- `IMPLEMENTATION_PLAN.md` — the original design doc (kept for historical reference; some details have drifted).
- `README.md` — short setup guide (this doc supersedes it for engineering depth).

---

## 14. The one-paragraph summary

> Operations Intelligence Agent is a multi-agent RAG copilot for IT incident resolution, built on FastAPI + ChromaDB + TCS GenAI on the backend, and Vite + React + TypeScript on the frontend. A user query is classified by an orchestrator (fast LLM) into one of seven intents, then routed to a subset of six specialised agents (retrieval, root cause, resolution, risk, verification, executive summary — main LLM), each grounded in a vector store of 8.5K real support tickets. Every step streams over SSE to a custom React reducer that drives a live SVG trace canvas, a monospaced event log, and a sources-with-citations panel. The end-to-end flow takes ~5 seconds for a full analysis, surfaces confidence and CO₂ cost honestly, and is fully observable — the visualizer turns the black box into a glass box. The codebase has known gaps (sequential agents, decorative settings panel, unwired retry engine, finance-domain PII blocker) — this doc lists them all so the rebuild can fix them by design.
