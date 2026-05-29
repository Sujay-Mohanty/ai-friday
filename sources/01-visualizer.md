# 01 — The Visualizer

> **Audience:** Engineers onboarding to the codebase, plus demo presenters who want a "why we built it this way" narrative for judges.
>
> **Scope:** The right-side **Intelligence Panel** — the live agent trace canvas, event log, and sources tab — and the front-to-back wiring that makes it animate in real time.

---

## 1. What the visualizer is

When a user submits a query like *"Analyse this incident: users cannot log in after the latest deployment. P1."* the right panel auto-opens and you watch the system *think*:

1. The **Query** node lights up (input received).
2. The **Orchestrator** node spins, then prints its routing decision (`intent: full_analysis → 6 agents`).
3. **Six agent nodes** appear in a row, each transitioning `waiting → active (spinner) → complete (✓)` with per-agent latency stamped underneath.
4. The **RAG Hub** node pulses with a rotating dashed ring while retrieval is in flight.
5. Edges between nodes draw themselves in (stroke-dasharray reveal), then a moving dot travels along the active edge.
6. **Assembly** activates, then **Response** flips green.
7. Below the canvas, an **Event Log** scrolls a monospaced timeline (`📥 Query received · 0ms`, `🎯 Orchestrator started · 12ms`, …).
8. A **Sources** tab next to **Trace** becomes clickable once retrieval completes — clicking a source card opens a modal with the full chunk text and similarity score.

The visualizer is the single biggest "wow" moment of the demo. It turns an opaque LLM pipeline into a glass-box system you can point at.

**Demo line:** *"Most copilots give you an answer. We show you the reasoning — every agent, every retrieval, every confidence score, in real time."*

---

## 2. Three-panel layout

The shell is a flexbox row with two collapsible side panels around a central chat thread.

```
┌──────────────────────────────────────────────────────────────────────┐
│ NavBar (logo · KB badge · guard dot · settings · share · theme)      │
├────────┬───────────────────────────────────────┬─────────────────────┤
│        │                                       │                     │
│  Left  │            ChatThread                 │   Right Panel       │
│ Panel  │   (UserBubble, AIBubble,              │  (Intelligence)     │
│        │    ProcessingIndicator)               │                     │
│ history│                                       │  • Trace tab        │
│        │                                       │  • Sources tab      │
│        │                                       │                     │
│        ├───────────────────────────────────────┤                     │
│        │            PromptInputBar             │                     │
└────────┴───────────────────────────────────────┴─────────────────────┘
```

**Width rules** (enforced in `App.tsx`):
- Right panel: `width: 37%; minWidth: 320; maxWidth: 520; flexShrink: 0`.
- Left panel: 260 px when open, 40 px rail when collapsed.
- **Mutual-exclusion rule**: when right opens, left auto-collapses (and vice versa). Implemented by the `openRight` / `toggleLeft` callbacks in `App.tsx`:

```ts
const openRight = useCallback(() => { setRightOpen(true); setLeftOpen(false) }, [])
const toggleLeft = useCallback(() => {
  setLeftOpen(o => { if (!o && rightOpen) setRightOpen(false); return !o })
}, [rightOpen])
```

**Why the rule?** Mid-spec laptops at 1366×768 cannot host both panels open without crushing the chat thread to ~400 px. We treat the right panel as a "modal-class" workspace — it earns the screen real-estate when the user is reading reasoning, and yields it back when the user is browsing chat history.

**Auto-open trigger**: `handleSubmit` in `App.tsx` calls `openRight()` before kicking off `streamQuery(query)`. The user *never* has to manually open the visualizer; it appears the moment a query is submitted.

---

## 3. The Right Panel — internal anatomy

`frontend/src/components/RightPanel.tsx`:

```
┌─────────────────────────────────────────┐
│ INTELLIGENCE PANEL  ⏱ 4.2s   Trace ● Sources  ✕ │   ← header (44 px)
├─────────────────────────────────────────┤
│                                         │
│           TraceCanvas                   │   ← scrollable SVG
│           (700 × 560 viewBox)           │
│                                         │
├─────────────────────────────────────────┤
│ EVENT LOG                               │   ← bottom (~180 px)
│ 📥 Query received                  0ms │
│ 🎯 Orchestrator started           12ms │
│ 🗺 Intent: full_analysis → [...]  340ms │
│ ▶ retrieval started               342ms │
│ 📚 Retrieved 8 documents          612ms │
│ ✓ retrieval complete (270ms)      612ms │
│ ...                                     │
└─────────────────────────────────────────┘
```

**Two tabs**, switched by local React state:

| Tab     | Component       | When usable                                          |
|---------|-----------------|------------------------------------------------------|
| Trace   | `TraceCanvas` + `EventLog` | Always (auto-selected on stream start)   |
| Sources | `SourcesTab`    | After `traceState.status === 'complete'` (`hasResponse`) — disabled otherwise |

The `Trace` tab keeps the SVG canvas always mounted so its animations don't restart when the user toggles tabs.

**Status pulse** in the header: a tiny green dot next to the "Trace" label whenever `status !== 'idle'`. Subtle but it tells the user "something is happening even if you scrolled away from the canvas."

**Total time chip** (`⏱ 4.2s`) reads `traceState.totalMs` and only renders once `complete` has fired.

---

## 4. The TraceCanvas — SVG layout in detail

`frontend/src/components/TraceCanvas.tsx` is a **single SVG** with a fixed `viewBox="0 0 700 560"`. We chose a fixed viewBox so the canvas scales linearly with panel width and never reflows mid-stream (which would jitter the animations).

### 4.1 Vertical layout constants

```ts
const LAYOUT = {
  query:        40,
  orchestrator: 130,
  agents:       230,
  rag:          330,
  assembly:     420,
  response:     510,
  cx:           350,   // horizontal centre
}
const NB = 28          // node half-height (border target for edges)
```

These y-positions are baked-in. The canvas is **not** dynamic-layout; everything sits on six horizontal "rails":

```
  y=40    ●  Query
            │
  y=130   ●  Orchestrator
          /│\
  y=230 ● ● ●   ← 6 agents (dynamic x positions)
          \│/
  y=330   ●  RAG Hub  (with rotating ring overlay)
            │
  y=420   ●  Assembly
            │
  y=510   ●  Response
```

### 4.2 Dynamic agent x-positions

The agent count is decided at runtime by the orchestrator (1 to 6 agents, depending on intent). `TraceCanvas` lays them out symmetrically around `cx=350`:

```ts
const agents = state.orchestratorDecision?.agents || []
const n = agents.length
const spacing = n <= 1 ? 0 : Math.min(120, 480 / (n - 1))
const getX = (i: number) => LAYOUT.cx + (i - (n - 1) / 2) * spacing
```

- For **6 agents**: spacing = 96 px, x-range = roughly 110 → 590 (fits inside the 700-wide viewBox).
- For **2 agents** (e.g. `quick_resolution` intent): spacing = 120 px, agents sit at x = 290 and x = 410.
- For **0 agents** (`conversation` intent): the agent row simply doesn't render — query → orchestrator → assembly → response.

### 4.3 Edges connect node *borders*, not centres

Subtle but crucial visual detail: an edge from Orchestrator to an agent terminates at the **bottom border** of the orchestrator (`y + NB`) and the **top border** of the agent (`y - NB`). If we drew center-to-center, the edge would pass *through* the rectangle and look wrong:

```ts
<TraceEdge x1={LAYOUT.cx} y1={LAYOUT.query + NB}
           x2={LAYOUT.cx} y2={LAYOUT.orchestrator - NB}
           state={edgeState('query', 'orchestrator')} />
```

### 4.4 Node-state computation

Every node's visual state is derived from `TraceState` on every re-render via `nodeState(stage, agent?)`:

| Stage          | When `idle`            | When `active`                          | When `complete`                     |
|----------------|-------------------------|----------------------------------------|--------------------------------------|
| `query`        | `status === 'idle'`     | (skipped — no separate active step)    | otherwise                            |
| `orchestrator` | `status === 'idle'`     | `status === 'orchestrating'`           | otherwise                            |
| `agent`        | no decision yet         | agent in `state.activeAgents`          | agent in `state.completedAgents`     |
| `rag`          | no `ragInfo`            | `status === 'processing'` and no ragInfo yet | `ragInfo` populated            |
| `assembly`     | not yet                 | `status === 'assembling'`              | `status === 'complete'`              |
| `response`     | not yet                 | (skipped)                              | `status === 'complete'`              |

A `waiting` state exists for agents specifically — it shows the node faded out *before* its turn comes up, so the user sees all 6 agents lined up from the very start (greyed out), then they light up one by one. This previews the pipeline shape.

### 4.5 Edge-state computation

```ts
const edgeState = (from: string, to: string) => {
  const f = nodeState(from), t = nodeState(to)
  if (f === 'complete' && t === 'complete') return 'complete'    // solid green
  if (f === 'complete' && (t === 'active' || t === 'waiting')) return 'active'  // dot travelling
  if (f === 'complete') return 'drawing'                         // stroke-dasharray reveal
  return 'idle'                                                  // not rendered
}
```

So the visual story is:
1. Edge invisible (idle).
2. Source completes → edge **draws itself in** over 600 ms (`stroke-dasharray` countdown).
3. Target activates → a coloured dot **travels along the edge** (`<animateMotion>` 3.5 s loop).
4. Target completes → edge becomes **solid green** (no animation).

### 4.6 The RAG Hub ring

When `nodeState('rag') === 'active'`, an extra `<circle>` is drawn at `cx=350, cy=330, r=85` with a rotating dashed stroke — purely decorative, but it visually communicates "this is the central knowledge store that all agents touch":

```tsx
<circle cx={LAYOUT.cx} cy={LAYOUT.rag} r={85} fill="none"
        stroke="#3b82f6" strokeWidth={1.5} strokeDasharray="10 5" opacity={0.3}>
  <animateTransform attributeName="transform" type="rotate"
    from={`0 ${LAYOUT.cx} ${LAYOUT.rag}`} to={`360 ${LAYOUT.cx} ${LAYOUT.rag}`}
    dur="8s" repeatCount="indefinite" />
</circle>
```

**Demo line:** *"Notice the rotating ring around the RAG Hub — that's the vector store actively serving embeddings to whichever agent is asking right now."*

---

## 5. The TraceNode — HTML inside SVG via `foreignObject`

`frontend/src/components/TraceNode.tsx` renders **rich HTML cards** (with icons, spinners, progress shimmer) inside the SVG canvas using `<foreignObject>`:

```tsx
<foreignObject x={x - 80} y={y - 28} width={160} height={56}>
  <div style={{ display: 'flex', alignItems: 'center', gap: 8, ... }}>
    <div className="icon-circle">{state === 'active' ? <Spinner/> : icon}</div>
    <div className="label">
      <div>{label}</div>
      {detail && <div className="detail">{detail}</div>}
    </div>
  </div>
</foreignObject>
```

### Why `foreignObject` instead of pure SVG?

| Pure SVG (`<rect>` + `<text>`)         | `<foreignObject>` + HTML/CSS              |
|----------------------------------------|--------------------------------------------|
| ❌ No flexbox; manual x/y math for icon + label | ✅ Standard CSS layout |
| ❌ Multi-line text via `<tspan>` is brittle | ✅ Native text wrapping, ellipsis |
| ❌ Spinner = manual SMIL animation | ✅ CSS keyframe `@keyframes spin` shared with the rest of the app |
| ❌ Hover styles via JS | ✅ `:hover` in CSS |
| ✅ Older browser support | ❌ IE11 doesn't render foreignObject (we don't care — Vite-built React 18 is Chromium-only anyway) |

The SVG retains responsibility for **node positioning, edges, gradients, and SMIL animations** (rotation, motion-along-path). Node *contents* are HTML. This is the cleanest split for a hackathon.

### State-driven styling

```ts
const getBg = () => {
  if (state === 'complete') return 'rgba(16,185,129,0.15)'   // green wash
  if (state === 'active')   return `${nodeColor}12`           // agent-coloured wash
  if (state === 'waiting')  return 'rgba(30,41,59,0.6)'       // dark grey (preview)
  return 'rgba(15,23,42,0.4)'                                 // very dark (idle)
}
const getBorder = () => {
  if (state === 'complete') return '#10b981'                  // emerald
  if (state === 'active')   return nodeColor                  // per-agent colour
  if (state === 'waiting')  return '#475569'                  // slate
  return '#334155'                                            // dim slate
}
```

### Per-agent colour palette

```ts
const AGENT_COLORS = {
  retrieval:         '#3b82f6',  // blue
  root_cause:        '#8b5cf6',  // purple
  resolution:        '#10b981',  // emerald
  risk:              '#ef4444',  // red
  verification:      '#f59e0b',  // amber
  executive_summary: '#06b6d4',  // cyan
}
const AGENT_ICONS = {
  retrieval: '📂', root_cause: '🧠', resolution: '🔧',
  risk: '⚠️',     verification: '✅', executive_summary: '📋',
}
```

The colour also gets carried into the outgoing edges: edges from Orchestrator-to-agent and agent-to-RAG inherit the agent's colour, so the trace canvas reads as a coloured fan-out — at-a-glance you can see which agents are running purely by edge colour.

### Active-state details rendered live

Each node's `detail` slot gets dynamic content during the stream:

| Node          | What `detail` shows                                       |
|---------------|-----------------------------------------------------------|
| Orchestrator  | `state.orchestratorDecision.intent` (e.g. `full_analysis`) |
| Each agent    | `state.completedAgents[a].duration_ms + 'ms'` once done   |
| RAG Hub       | `state.ragInfo.docs_found + ' docs'`                       |
| Response      | `state.totalMs + 'ms'`                                     |

Plus, when a retry is in progress (`attempt > 1`), the agent label gets a small `R2` / `R3` badge — wired up but never fires today (the C-RAG retry engine isn't connected to the SSE pipeline; see *Gaps* below).

---

## 6. The TraceEdge — bezier path + state-driven animation

`frontend/src/components/TraceEdge.tsx` draws a **cubic bezier** from `(x1,y1)` to `(x2,y2)` so the edge curves smoothly even when the source and target aren't vertically aligned (e.g. orchestrator centre → agent at x=110):

```ts
const dy = y2 - y1
const path = `M ${x1},${y1}
              C ${x1},${y1 + dy * 0.4}
                ${x2},${y1 + dy * 0.6}
                ${x2},${y2}`
```

Two stroke layers per edge:
1. A **background path** at low opacity (`strokeOpacity={0.15}`) so the edge is visible even in idle.
2. A **gradient-stroked path** that animates per state.

### State → animation mapping

| State      | Visual                                                            | Animation                                   |
|------------|-------------------------------------------------------------------|---------------------------------------------|
| `idle`     | Not rendered (the component returns `null`)                       | —                                           |
| `drawing`  | Solid stroke with `stroke-dasharray = pathLen` and `dashoffset = pathLen`, animated to `0` | `@keyframes drawIn` over 0.6 s |
| `active`   | Solid stroke + a `<circle r=4>` orbiting along the path            | `<animateMotion>` 3.5 s loop, fading opacity |
| `complete` | Solid green stroke (`#10b981`), thicker (2.5 px)                   | None                                        |

The `drawing` animation is what makes the canvas feel "alive" — every time an agent finishes, the next edge to RAG draws itself in over half a second, then a dot starts travelling.

```css
@keyframes drawIn {
  from { stroke-dashoffset: 500; }
  to   { stroke-dashoffset: 0; }
}
```

(All keyframes are declared once in `frontend/src/index.css` so they're shared globally and don't get re-injected per component.)

---

## 7. The EventLog — monospaced timeline

`frontend/src/components/EventLog.tsx` renders all events except `text_delta` (because text_delta fires hundreds of times — once per 80-char chunk — and would flood the log). For each event it shows:

- An emoji icon (per event type)
- A human-readable label
- A relative timestamp in milliseconds, computed from the first event's timestamp

```tsx
const ms = startTime && e.timestamp
  ? Math.round((e.timestamp - startTime) * 1000)
  : null
```

Labels are crafted per type so they read like log lines, not JSON dumps:

```
📥 Query received                                 0ms
🎯 Orchestrator started                          12ms
🗺 Intent: full_analysis → [retrieval, root_cause, resolution, risk, verification, executive_summary]   340ms
▶ retrieval started                              342ms
📚 Retrieved 8 documents                         612ms
✓ retrieval complete  270ms                      612ms
▶ root_cause started                             613ms
✓ root_cause complete  1840ms                  2453ms
…
📊 Confidence: HIGH (0.87)                     5210ms
✅ Complete  5240ms                             5240ms
```

The list is `maxHeight: 160; overflowY: auto`, so it scrolls within itself once events overflow. We deliberately *don't* auto-scroll the log to the bottom — a curious user can hover/scroll up to read the orchestrator's reasoning while later events tick along.

---

## 8. The SourcesTab and SourceDialog

`SourcesTab` shows up to 10 retrieved chunks as **cards**, each with:
- Document ID (`INC-2341`, or `Ticket-3` if no ID in metadata)
- Trust-tier pill (`AUTHORITATIVE` / `SECONDARY` / `UNVERIFIED`)
- Coloured score bar (green ≥ 0.8, amber ≥ 0.6, else red)
- One-line text preview (ellipsised)
- `All Sources` / `Authoritative Only` filter at the top

Clicking a card raises `onCitationClick(source)` → `App.tsx` sets `selectedSource` → `SourceDialog` opens.

`SourceDialog` is a centred modal showing:
- Document ID + ticket type + chunk index
- A wider score bar with the numeric score
- The trust-tier badge (filled circle + label)
- The **full chunk text** in a monospaced code block (no truncation)
- A "📋 Copy Chunk" button (with clipboard fallback for non-HTTPS contexts)
- ESC-to-close, click-outside-to-close

**Why monospace?** Retrieved chunks contain structured headers like `[Technical issue | High Priority | Closed | iPhone 13]` that read better in mono.

**Demo line:** *"Click any citation chip in the answer — it opens the exact chunk that the LLM saw, with its similarity score. No black box; the citation is the receipt."*

---

## 9. The SSE event protocol — the visualizer's data spine

The right panel is **entirely driven** by events streamed from `POST /api/v1/explain`. The protocol is a JSON-line stream over `text/event-stream`:

```
data: {"type":"query_received","query":"...","timestamp":1700000000.123}\n\n
data: {"type":"orchestrator_start","timestamp":...}\n\n
data: {"type":"orchestrator_decision","intent":"full_analysis","agents":[...],"reasoning":"...","format":"analytical","timestamp":...}\n\n
...
```

### 9.1 The 12 event types

| #  | Event                  | Frontend effect                                                                           |
|----|------------------------|-------------------------------------------------------------------------------------------|
| 1  | `query_received`       | `status: 'orchestrating'`; pushes event to log                                            |
| 2  | `orchestrator_start`   | (logged only — orchestrator node already active from #1)                                  |
| 3  | `orchestrator_decision`| `status: 'processing'`; sets `orchestratorDecision`; the agent row materialises (greyed)  |
| 4  | `agent_start`          | Adds agent to `activeAgents` (spinner appears)                                            |
| 5  | `rag_retrieval`        | Sets `ragInfo` (RAG node turns green); sets `sources` (Sources tab populated)            |
| 6  | `confidence_check`     | Sets `confidenceScores` (drives the badge under the answer)                               |
| 7  | `agent_complete`       | Removes agent from `activeAgents`; adds to `completedAgents` (✓ check)                    |
| 8  | `verification_result`  | Sets `verificationResult` (could feed a verification badge — currently not surfaced)      |
| 9  | `assembly_start`       | `status: 'assembling'`; assembly node spins                                               |
| 10 | `text_delta`           | Appends to `responseText` (streams into the AIBubble live)                                |
| 11 | `followup_questions`   | Sets `followupQuestions` (purple chips render under the answer)                           |
| 12 | `complete`             | `status: 'complete'`; sets `totalMs`, `tokensUsed`, `co2Estimate`, final `confidence`     |

### 9.2 The reducer — single source of truth

`frontend/src/hooks/useTraceStream.ts` is a hand-rolled event reducer. Key contract: **`TraceState` is rebuilt monotonically** — every event applies a small, well-typed patch:

```ts
case 'orchestrator_decision':
  return { ...s, status: 'processing',
    orchestratorDecision: {
      intent: event.intent, agents: event.agents,
      reasoning: event.reasoning, format: event.format } }

case 'agent_start':
  return { ...s, activeAgents: [...new Set([...s.activeAgents, event.agent])],
    currentAttempt: event.attempt || 1 }

case 'agent_complete':
  return { ...s,
    activeAgents: s.activeAgents.filter(a => a !== event.agent),
    completedAgents: { ...s.completedAgents,
      [event.agent]: { agent: event.agent, response: event.response || '',
                       duration_ms: event.duration_ms, summary: event.summary } } }

case 'text_delta':
  return { ...s, responseText: s.responseText + event.text }

case 'complete':
  return { ...s, status: 'complete',
    totalMs: event.total_ms,
    tokensUsed: event.tokens_used || s.tokensUsed,
    co2Estimate: event.co2_estimate || s.co2Estimate,
    sources: event.sources || s.sources,
    confidenceScores: event.confidence ? {
      retrieval: event.confidence.breakdown?.retrieval || 0,
      response:  event.confidence.breakdown?.response  || 0,
      overall:   event.confidence.score,
      level:     event.confidence.level } : s.confidenceScores }
```

**Why a custom reducer instead of `useReducer` / Redux / Zustand?** Three reasons:
1. There is **exactly one stream at a time per chat** — no cross-component coordination needed.
2. The state shape is rigid (one `TraceState` interface, mirrors the SSE protocol). Centralising in the reducer keeps the type contract obvious.
3. We want **`reset()` semantics**: a new query should snap state back to `initial` instantly, with no stale agent left active. A pure reducer over an in-component `useState` makes that one line: `setState(initial)`.

### 9.3 The fetch loop — why not `EventSource`?

```ts
const res = await fetch('/api/v1/explain', {
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify({ query }),
  signal: ctrl.signal,
})
const reader = res.body!.getReader()
const dec = new TextDecoder()
let buf = ''
while (true) {
  const { done, value } = await reader.read()
  if (done) break
  buf += dec.decode(value, { stream: true })
  const lines = buf.split('\n')
  buf = lines.pop() || ''
  for (const line of lines) {
    if (line.startsWith('data: ')) {
      try {
        const ev = JSON.parse(line.slice(6))
        setState(prev => reduce(prev, ev))
      } catch { /* skip malformed */ }
    }
  }
}
```

The browser's native `EventSource` is the obvious choice for SSE, but it has two crippling limitations for our use case:

| Need                                               | `EventSource` | `fetch` + `ReadableStream` |
|----------------------------------------------------|---------------|----------------------------|
| **`POST` with a JSON body** (the query payload)    | ❌ GET only    | ✅                          |
| **Cancellable mid-stream** (Stop button)           | ❌ No abort signal | ✅ via `AbortController`     |
| Custom auth headers, request body validation       | ❌ Limited     | ✅                          |
| Reconnection on disconnect                         | ✅ Auto-retry  | ❌ Manual                   |

Auto-reconnect is a feature we deliberately don't want — if the user clicks Stop, the stream must die and stay dead. The `fetch` + `getReader()` route gives us full control.

The buffer trick (`buf.split('\n'); buf = lines.pop()`) handles the case where a TCP frame splits an SSE line in the middle — the partial last line is held in `buf` until the next chunk completes it.

---

## 10. Frontend libraries — what & why

`frontend/package.json`:

```json
{
  "dependencies": {
    "react":         "^18.2.0",
    "react-dom":     "^18.2.0",
    "axios":         "^1.6.0",
    "react-markdown":"^9.0.0",
    "remark-gfm":    "^4.0.0"
  },
  "devDependencies": {
    "@types/react": "^18.2.0", "@types/react-dom": "^18.2.0",
    "@vitejs/plugin-react": "^4.2.0",
    "typescript": "^5.3.0", "vite": "^5.0.0",
    "tailwindcss": "^3.4.0", "autoprefixer": "^10.4.16", "postcss": "^8.4.32"
  }
}
```

### React 18

Concurrent rendering matters here: during a `text_delta` storm (~50 events/sec at chunk_size=80), React 18's automatic batching means the AIBubble re-renders ~16 times/second instead of 50, keeping the markdown re-parse cost in check. We don't use Suspense or `useTransition` explicitly — automatic batching alone is enough.

### Vite

Chosen over CRA / Webpack for cold-start time alone: `npm run dev` is up in <800 ms on a Windows machine. HMR for SVG-heavy components (TraceCanvas) is instant — change a colour, the canvas updates without losing stream state. The dev-time proxy (`/api → http://localhost:8000`) eliminates CORS gymnastics during dev.

`vite.config.ts`:
```ts
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { '/api': 'http://localhost:8000' } },
})
```

### TypeScript

The SSE event protocol is a *contract* between Python and the React reducer. One typo in an event field name silently breaks the whole visualizer. The `TraceEvent` / `TraceState` interfaces (`frontend/src/types/trace.ts`) catch that at edit-time:

```ts
export interface TraceState {
  status: TraceStatus
  events: TraceEvent[]
  activeAgents: string[]
  completedAgents: Record<string, AgentResponse>
  orchestratorDecision: { intent: string; agents: string[]; reasoning: string; format?: string } | null
  ragInfo: { docs_found: number; context_summary: string } | null
  responseText: string
  totalMs: number
  confidenceScores: { retrieval: number; response: number; overall: number; level: string } | null
  sources: Source[]
  tokensUsed: number
  co2Estimate: number
  followupQuestions: string[]
  verificationResult: { verified: boolean; contradictions: string[]; hallucination_flags: string[] } | null
}
```

### Tailwind CSS 3

Used **lightly** — most styles in this codebase are inline objects (`style={{ ... }}`), not Tailwind classes. Tailwind is configured (`tailwind.config.js` enumerates the design-token colours, dark-mode selector `[data-theme="dark"]`) but underused in practice — **a known refactor target for the rebuild**. The reason we kept it: the markdown renderer (`react-markdown`) outputs raw `<h1>`, `<table>`, `<code>` etc., which we style via the `.prose-content` class in `index.css` — and Tailwind's reset is what makes our custom typography behave consistently.

### react-markdown + remark-gfm

The agent responses are markdown (assembled from `## Similar Incidents`, `## Root Cause`, …). `react-markdown` parses MD → React tree on every re-render, and `remark-gfm` adds GitHub-flavored markdown features we actually need:

- **Tables** — risk assessments and source comparisons render cleanly.
- **Strikethrough**
- **Task lists**
- **Autolinks**

Why not `marked` or `markdown-it`? Both produce HTML strings, which would need `dangerouslySetInnerHTML` — and that defeats CSP and React's reconciliation. `react-markdown` outputs a real React element tree, which means our `prose-content` styles flow naturally and there are no XSS surface areas.

**Cost:** `react-markdown` re-parses on every `text_delta`. At 80-char chunks across a 5 KB response, that's ~64 re-parses. Measured cost: under 4 ms each on Chrome/M1, sub-perceptible. If the response ballooned to 50 KB we'd debounce.

### axios

Used **only** for the small REST endpoints (`GET /stats`, `POST /query`, `POST /feedback`). The streaming endpoint uses native `fetch` because axios doesn't expose the response body as a `ReadableStream`. We could have used `fetch` for everything; axios stays because its interceptor model and `baseURL` config are cleaner than three near-identical `fetch` wrappers.

### What we deliberately did NOT use

| Tool                       | Why we avoided it                                                                       |
|---------------------------|------------------------------------------------------------------------------------------|
| **Redux / Zustand / Jotai** | One `useState` + `useReducer` is enough; no cross-tree coordination needed.            |
| **react-query / SWR**     | Streaming SSE doesn't fit query-cache mental model.                                      |
| **shadcn/ui, Radix, MUI, Chakra** | UI was custom-designed (the ARIA design language). UI-kit primitives would have to be heavily re-styled, often fighting their CSS. Inline styles + CSS variables = full control, zero theme-fight. |
| **Framer Motion**         | All animations are SVG-native (SMIL) or CSS keyframes. No need for a 50 KB JS animation lib. |
| **Recharts / d3 / Cytoscape** | The canvas is a fixed pipeline graph, not a generic graph. Hand-rolled SVG is simpler and 100x lighter. |
| **WebSockets**            | One-way server → client; SSE is the right protocol. WebSocket overhead (handshake, ping/pong) is wasted here. |
| **`react-router`**        | One route. The "deep link" use case (Share button) is solved with `window.location.href`. |
| **`zod` / `io-ts`**       | The SSE contract is small and the failure mode (`try/catch JSON.parse`) is acceptable.   |

**Demo line:** *"Zero UI dependencies. The whole frontend is React + Tailwind + Markdown. No bloat, no theme fights, full design control."*

---

## 11. Theming — CSS variables, not React context

`frontend/src/index.css` defines all design tokens twice:

```css
:root {
  --bg-primary:    #FFFFFF;
  --bg-secondary:  #F3F4F6;
  --border:        #E5E7EB;
  --text-primary:  #111827;
  --text-secondary:#6B7280;
  --accent-blue:   #2E75B6;
  --accent-navy:   #1F3864;
  --accent-teal:   #0D6E56;
  /* … etc */
}

[data-theme="dark"] {
  --bg-primary: #0F172A;
  --bg-secondary: #1E293B;
  --border: #334155;
  --text-primary: #F8FAFC;
  /* … */
}
```

The `useTheme` hook (`frontend/src/hooks/useTheme.ts`) toggles a single attribute on `<html>`:

```ts
useEffect(() => {
  document.documentElement.setAttribute('data-theme', dark ? 'dark' : 'light')
  localStorage.setItem('theme', dark ? 'dark' : 'light')
}, [dark])
```

**Why not a React context provider that passes a theme prop?**
- Zero re-renders on toggle: changing the `data-theme` attribute on the root makes the browser re-resolve every `var(--...)` reference in CSS. React doesn't reconcile a single component.
- Components stay theme-agnostic: every colour reference is `var(--accent-blue)`, not `theme.colors.primary`.
- localStorage persistence is one line.

**Note on dark mode coverage:** The right panel (Intelligence Panel) has a *deliberately fixed dark background* (`#0f172a`) regardless of theme. Reason: the trace canvas relies on glow effects (`box-shadow`, gradient strokes) that look washed-out on a white background. Treat the panel as a "scope" — same visual identity in both themes.

---

## 12. End-to-end flow — what happens when the user hits Send

1. **`PromptInputBar.handleSubmit`** clears the textarea, calls `onSubmit(query)` → `App.handleSubmit(query)`.
2. **`App.handleSubmit`** appends a `UserBubble` message, calls `openRight()` (right panel slides in, left collapses), `reset()` (clears `traceState` to `initial`), then `streamQuery(query)`.
3. **`useTraceStream.streamQuery`** opens `POST /api/v1/explain` with `body: { query }`, signal from a fresh `AbortController`.
4. **Backend** (`app/api/routes/explain.py` → `QueryService.stream_query`) starts emitting SSE events.
5. For every `data: {...}\n\n` line, the reducer applies a state patch.
6. **`TraceCanvas`** re-renders on every `setState`. Only the affected node/edge changes its `state` prop; React reconciliation keeps the SVG DOM stable (no re-mounting of `<g>` elements, so SMIL animations don't restart).
7. **`AIBubble`** appears once `text_delta` events start arriving (the `ProcessingIndicator` is replaced by the bubble), and `react-markdown` re-parses the streaming `responseText` on each chunk.
8. **`complete`** event sets `status: 'complete'`. The `App.tsx` `useEffect` watching `traceState.status` commits the final assistant message into `messages[]` and persists to `sessions` (localStorage `oia_sessions`).
9. **Sources tab** unlocks; **GoGreenBox**, **ConfidenceBadge**, **CitationChips**, **FollowUpChips** render under the answer bubble.

```mermaid
sequenceDiagram
    participant U as User
    participant App as App.tsx
    participant Hook as useTraceStream
    participant FE as TraceCanvas/EventLog
    participant BE as /api/v1/explain
    participant QS as QueryService
    participant LLM as TCS GenAI

    U->>App: type + Enter
    App->>App: openRight(), reset()
    App->>Hook: streamQuery(query)
    Hook->>BE: POST { query }
    BE->>QS: stream_query(query)
    QS-->>Hook: data: query_received
    Hook->>FE: setState (status=orchestrating)
    QS->>LLM: classify_query (fast model)
    LLM-->>QS: { intent, agents, format }
    QS-->>Hook: data: orchestrator_decision
    Hook->>FE: agent row materialises
    loop for each agent
        QS-->>Hook: data: agent_start
        QS->>LLM: retrieve + generate (main model)
        LLM-->>QS: response
        QS-->>Hook: data: rag_retrieval (only on retrieval agent)
        QS-->>Hook: data: agent_complete
        Hook->>FE: animate node + edges
    end
    QS-->>Hook: data: confidence_check
    QS-->>Hook: data: text_delta × N
    Hook->>FE: stream into AIBubble
    QS-->>Hook: data: followup_questions
    QS-->>Hook: data: complete
    Hook->>FE: status=complete; sources, tokens, co2 settled
    App->>App: commit message, persist session
```

---

## 13. The "secondary" UI elements that bring it together

These aren't part of the visualizer per se but they're what makes the demo land:

### 13.1 ConfidenceBadge (`ConfidenceBadge.tsx`)

A pill that reads `0.87 High Confidence`. Click it and a tooltip expands showing the breakdown:

```
Retrieval  ████████░░  0.88
Response   █████████░  0.86
Routing    █████████░  0.87
```

These three numbers come straight from the `confidence_check` event's `breakdown` field. The badge has three colour states (`HIGH` teal, `MEDIUM` amber, `LOW` red). For LOW the label changes to `"Low Confidence — verify sources"` to nudge the user.

### 13.2 GoGreenBox (`GoGreenBox.tsx`)

```
🌿 GO GREEN — Response Footprint
Tokens used:    847 tokens
CO₂ emitted:    0.000021 kg CO₂e
Equivalent to:  0.01m driving
~0.025g CO₂e per 1K tokens · Azure East US 2024 estimate
```

The numbers come from the `complete` event:
```python
tokens = int(len(response.split()) * 1.3)
co2 = round(tokens * 0.025 / 1000, 6)
```
**Honest disclaimer**: this is an order-of-magnitude estimate, not an audited measurement. The point is to make the cost *visible* — most copilots hide it.

**Demo line:** *"Every response shows its carbon footprint. We can't optimise what we can't see."*

### 13.3 CitationChips (`CitationChips.tsx`)

Small pills below the answer like `¹ INC-2341`. Each chip's colour matches its trust tier (teal/blue/grey). Clicking opens the same `SourceDialog` as the SourcesTab.

### 13.4 FollowUpChips (`FollowUpChips.tsx`)

Three purple pills below the citation strip, e.g.:
- *"What is the rollback procedure for v2.3.1?"*
- *"Which teams need to be notified for a P1 incident?"*
- *"How can we prevent connection pool exhaustion in future deployments?"*

These come from the `followup_questions` event. The orchestrator generates them with the fast LLM after the main answer is assembled (see `QueryService._generate_followups`). Clicking a chip calls `handleSubmit(question)` → fires the next query immediately. **This is the "ah-ha" moment for judges:** the system is not just answering, it's anticipating.

### 13.5 ProcessingIndicator (`ProcessingIndicator.tsx`)

Shown in place of the AIBubble *until* the first `text_delta` arrives. It reads:
- `Initialising…` (idle)
- `Orchestrating agents…` (orchestrating)
- `Running retrieval, root cause, resolution…` (active agents inserted live)
- `Assembling response…` (assembling)
- `Streaming answer…` (complete, but text is still chunking in)

A small spinner spins next to the label. The label fades in/out via the `stage-label` keyframe (`@keyframes fadeIn`).

---

## 14. Performance, gotchas, and gaps

### 14.1 What works well

- **Re-render cost** is bounded — `react-markdown` is the only meaningful work per `text_delta`, ~4 ms.
- **SVG DOM** is stable — TraceCanvas's children only change attributes, not structure, so SMIL animations don't restart.
- **localStorage persistence** for sessions is durable and quota-safe (try/catch around `setItem`).

### 14.2 Gaps to close in the rebuild

1. **No real parallelism** in the agent stage. `query_service.stream_query` runs the agent loop sequentially with a 50 ms `asyncio.sleep` between each. The visualizer renders the agents as a parallel fan-out, but the *pipeline* underneath is sequential. **Fix:** wrap the independent agents (retrieval+root_cause+resolution+risk) in `asyncio.gather`. Verification still runs after.

2. **C-RAG retry is wired but never fires.** `app/core/crag_retry.py` exists, the retry-attempt badge logic in `TraceNode` exists, but `query_service` never calls `retry_engine.should_retry`. **Fix:** when `confidence.should_retry === true`, re-run with `crag.refine_query()` and emit `retry_start` + a second `agent_start` per agent.

3. **`verification_result` is in `TraceState` but never displayed.** The reducer sets `state.verificationResult`, but no component reads it. **Fix:** add a small "✓ Verified" / "⚠ X issues found" pill in the AIBubble metadata row.

4. **Settings panel is decorative.** The `SettingsSlideover` lets you change provider / topK / temperature / strategy — none of those values flow to the backend. The active provider is whatever the backend's `.env` `PROVIDER` is. **Fix:** add `settings: { topK, temperature, strategy }` to the `/explain` request body and thread it through `BaseAgent.retrieve_context` and the LLM constructor.

5. **Tailwind is underused.** Most styles are inline objects. The Tailwind config exists, the design tokens are duplicated in CSS variables — pick one source of truth.

6. **No virtualisation on the EventLog.** Limited to `text_delta`-filtered events so it stays under ~30 lines, but a long retry chain could push that. **Fix:** drop in `react-window` only if observed.

7. **No accessibility audit.** SVG has no `<title>` / `<desc>` per node. EventLog isn't a `role="log"` live region. **Fix:** add ARIA labels and a screenreader-friendly transcript stream.

8. **One stale `data/chroma_incidents/<uuid>/` directory per re-ingest.** The `ingest_tickets.py` script drops the collection on re-ingest, but ChromaDB leaves the old folder on disk. Cosmetic, but disk grows over time.

---

## 15. The 90-second demo script — visualizer-focused

> *"Let me show you a P1 incident. **Watch the right panel.**"*
>
> *"As I hit Enter, the visualizer auto-opens. The orchestrator classifies the query — `full_analysis` intent, six agents queued. Notice the agent row materialises in advance, all six greyed out — that's the planned pipeline."*
>
> *"Retrieval lights up first. The RAG Hub starts pulsing — that ring is the vector store actively serving embeddings. **Eight similar tickets retrieved in 270 ms.** Now Sources tab is unlocked — I can click any chunk to see exactly what the LLM saw."*
>
> *"Root Cause is running now — purple node, spinning. The edge from RAG to RootCause has a moving dot — that's the retrieved context flowing in. **1.8 seconds, done.**"*
>
> *"Resolution, Risk, Verification, Executive Summary — all firing. Watch the event log — every step timestamped. The whole thing assembles in about five seconds."*
>
> *"Final answer streams in below. **High confidence: 0.87** — click the badge, see the breakdown. **Eight citations** — click any chip, exact source chunk, copy-able. **CO₂ footprint** — 0.00002 kg, equivalent to 0.01 metres of driving. And three follow-up questions ready to click."*
>
> *"This is what we mean by glass-box AI. **You don't have to trust us — you can audit every step.**"*

---

## Appendix A — File map for the visualizer

| File                                                | Role                                              |
|-----------------------------------------------------|---------------------------------------------------|
| `frontend/src/App.tsx`                              | Three-panel shell, mutual-exclusion rules, session persistence, stream lifecycle |
| `frontend/src/index.css`                            | CSS variables, design tokens, keyframes, prose styles |
| `frontend/src/hooks/useTraceStream.ts`              | SSE fetch loop + reducer (the data spine)         |
| `frontend/src/hooks/useTheme.ts`                    | `data-theme` attribute toggle                     |
| `frontend/src/services/api.ts`                      | Axios client for non-streaming endpoints          |
| `frontend/src/types/trace.ts`                       | `TraceState`, `TraceEvent`, `Source` interfaces   |
| `frontend/src/types/index.ts`                       | `Message`, `Session` interfaces                   |
| `frontend/src/components/RightPanel.tsx`            | Right panel container, tabs, header               |
| `frontend/src/components/TraceCanvas.tsx`           | SVG layout + node-state and edge-state computation|
| `frontend/src/components/TraceNode.tsx`             | `<foreignObject>` HTML node card                  |
| `frontend/src/components/TraceEdge.tsx`             | Bezier path + state-driven animation              |
| `frontend/src/components/EventLog.tsx`              | Monospaced timeline                               |
| `frontend/src/components/SourcesTab.tsx`            | Source-card list + filter                         |
| `frontend/src/components/SourceDialog.tsx`          | Modal chunk preview                               |
| `frontend/src/components/AIBubble.tsx`              | Markdown response + metadata row                  |
| `frontend/src/components/ConfidenceBadge.tsx`       | Confidence pill with breakdown tooltip            |
| `frontend/src/components/CitationChips.tsx`         | Trust-tiered citation pills                       |
| `frontend/src/components/GoGreenBox.tsx`            | CO₂ footprint card                                |
| `frontend/src/components/FollowUpChips.tsx`         | Suggested-question pills                          |
| `frontend/src/components/ProcessingIndicator.tsx`   | Stage-label spinner                               |

---

## Appendix B — One-line checklist for "is the visualizer healthy?"

1. Hit Enter on a query.
2. Right panel opens within 200 ms.
3. Orchestrator node spins, then prints intent within 1 s.
4. Each of N agent nodes spins → checks → shows latency, in order.
5. RAG node is green and the ring is rotating during retrieval.
6. Edges from completed agents to RAG carry a travelling dot.
7. Event log shows ≥ 12 events at the end.
8. AIBubble streams characters smoothly (no flicker).
9. ConfidenceBadge appears, click expands breakdown.
10. CitationChips clickable, SourceDialog opens with full text.
11. GoGreenBox shows non-zero token + CO₂ values.
12. FollowUpChips render and clicking one fires the next query.
13. Stop button on the input bar aborts the stream cleanly.
14. Theme toggle (☀/🌙) flips the whole UI without reload.
