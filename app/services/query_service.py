import uuid
import time
import asyncio
import logging
from datetime import datetime
from typing import Dict, AsyncGenerator

from app.guardrails.pii_guardrail import PIIGuardrail
from app.core.config import settings

logger = logging.getLogger(__name__)


def _build_agents():
    from app.agents.retrieval_agent import RetrievalAgent
    from app.agents.root_cause_agent import RootCauseAgent
    from app.agents.resolution_agent import ResolutionAgent
    from app.agents.risk_agent import RiskAgent
    from app.agents.verification_agent import VerificationAgent
    from app.agents.executive_summary_agent import ExecutiveSummaryAgent
    return {
        'retrieval': RetrievalAgent(),
        'root_cause': RootCauseAgent(),
        'resolution': ResolutionAgent(),
        'risk': RiskAgent(),
        'verification': VerificationAgent(),
        'executive_summary': ExecutiveSummaryAgent(),
    }


class QueryService:
    def __init__(self):
        self.pii_guardrail = PIIGuardrail()
        if not settings.USE_MOCK:
            from app.agents.orchestrator import OrchestratorAgent
            from app.core.confidence_scorer import ConfidenceScorer
            from app.core.crag_retry import CRAGRetryEngine
            self.orchestrator = OrchestratorAgent()
            self.agents = _build_agents()
            self.confidence_scorer = ConfidenceScorer()
            self.retry_engine = CRAGRetryEngine()

    # ─────────────────────────────────────────────
    # Synchronous path (REST /query)
    # ─────────────────────────────────────────────
    def process_query(self, query: str) -> Dict:
        if not self.pii_guardrail.validate_safe_aggregation(query):
            return self._blocked_response(query)

        masked_query, _ = self.pii_guardrail.mask_query(query)

        if settings.USE_MOCK:
            return self._mock_response(query)

        routing = self.orchestrator.route_query(masked_query)
        agent_names = routing['agents']

        # conversation bypass — no agents needed
        if routing['intent'] == 'conversation' or not agent_names:
            response = self.orchestrator.handle_conversation(masked_query)
            tokens = int(len(response.split()) * 1.3)
            return {
                'success': True, 'query': query, 'response': response,
                'confidence': {'score': 1.0, 'level': 'HIGH', 'should_retry': False,
                               'breakdown': {'retrieval': 1.0, 'response': 1.0, 'routing': 1.0}},
                'agent': 'orchestrator', 'routing': routing, 'attempts': 1, 'retry_history': [],
                'warning': None, 'query_id': str(uuid.uuid4()), 'timestamp': datetime.now(),
                'contexts': [], 'sources': [], 'tokens_used': tokens,
                'co2_estimate': round(tokens * 0.025 / 1000, 6),
            }

        all_contexts = []
        responses = {}

        for name in agent_names:
            if name == 'verification':
                continue
            agent = self.agents[name]
            result = agent.process(masked_query)
            responses[name] = result['response']
            all_contexts.extend(result['contexts'])

        # Verification pass
        if 'verification' in agent_names and responses:
            combined = "\n\n".join(responses.values())
            ver = self.agents['verification'].verify(masked_query, combined, all_contexts[:5])
            responses['verification'] = ver['response']

        final_response = self._assemble_response(responses, routing['format'])
        retrieval_score = self.confidence_scorer.score_retrieval(all_contexts, masked_query)
        response_score = self.confidence_scorer.score_response(final_response, masked_query, all_contexts)
        confidence = self.confidence_scorer.score_overall(retrieval_score, response_score, routing['confidence'])
        confidence['level'] = confidence['level'].upper()

        sources = self._build_sources(all_contexts)
        tokens = len(final_response.split()) * 1.3
        co2 = round(tokens * 0.025 / 1000, 6)

        return {
            'success': True, 'query': query,
            'response': self.pii_guardrail.mask_response(final_response),
            'confidence': confidence, 'agent': agent_names[-1],
            'routing': routing, 'attempts': 1, 'retry_history': [],
            'warning': None, 'query_id': str(uuid.uuid4()),
            'timestamp': datetime.now(), 'contexts': all_contexts,
            'sources': sources, 'tokens_used': int(tokens), 'co2_estimate': co2,
        }

    # ─────────────────────────────────────────────
    # Streaming path (SSE /explain)
    # ─────────────────────────────────────────────
    async def stream_query(self, query: str, context_id: str = None) -> AsyncGenerator:
        t0 = time.time()

        yield {'type': 'query_received', 'query': query, 'timestamp': t0}

        if not self.pii_guardrail.validate_safe_aggregation(query):
            yield {'type': 'complete', 'error': 'Query blocked by guardrail',
                   'total_ms': int((time.time() - t0) * 1000), 'timestamp': time.time()}
            return

        masked_query, _ = self.pii_guardrail.mask_query(query)

        yield {'type': 'orchestrator_start', 'timestamp': time.time()}

        if settings.USE_MOCK:
            async for event in self._mock_stream(query, t0):
                yield event
            return

        routing = self.orchestrator.route_query(masked_query)
        agent_names = routing['agents']

        yield {
            'type': 'orchestrator_decision',
            'intent': routing['intent'],
            'agents': agent_names,
            'reasoning': routing['reasoning'],
            'format': routing['format'],
            'timestamp': time.time(),
        }

        # ── conversation: bypass all agents, respond directly ──
        if routing['intent'] == 'conversation' or not agent_names:
            conversation_response = self.orchestrator.handle_conversation(masked_query)
            yield {'type': 'assembly_start', 'timestamp': time.time()}
            chunk_size = 80
            for i in range(0, len(conversation_response), chunk_size):
                yield {'type': 'text_delta', 'text': conversation_response[i:i + chunk_size]}
                await asyncio.sleep(0.015)
            yield {
                'type': 'complete', 'total_ms': int((time.time() - t0) * 1000),
                'tokens_used': int(len(conversation_response.split()) * 1.3),
                'co2_estimate': 0.0, 'sources': [], 'confidence': {'score': 1.0, 'level': 'HIGH'},
                'timestamp': time.time(),
            }
            return

        all_contexts = []
        responses = {}

        for name in agent_names:
            if name == 'verification':
                continue

            yield {'type': 'agent_start', 'agent': name,
                   'task': self._agent_task_label(name), 'attempt': 1,
                   'max_attempts': 1, 'timestamp': time.time()}

            agent_t = time.time()
            result = self.agents[name].process(masked_query)
            duration_ms = int((time.time() - agent_t) * 1000)

            all_contexts.extend(result['contexts'])
            responses[name] = result['response']

            if name == 'retrieval':
                sources = self._build_sources(result['contexts'])
                yield {
                    'type': 'rag_retrieval',
                    'docs_found': len(result['contexts']),
                    'context_summary': f"Retrieved {len(result['contexts'])} similar incidents",
                    'sources': sources,
                    'timestamp': time.time(),
                }

            yield {
                'type': 'agent_complete', 'agent': name,
                'duration_ms': duration_ms,
                'summary': f"{name.replace('_', ' ').title()} completed",
                'response': result['response'],
                'confidence': {'score': 0.8, 'level': 'HIGH'},
                'timestamp': time.time(),
            }
            await asyncio.sleep(0.05)

        # Verification
        if 'verification' in agent_names and responses:
            yield {'type': 'agent_start', 'agent': 'verification',
                   'task': 'Cross-checking evidence', 'attempt': 1,
                   'max_attempts': 1, 'timestamp': time.time()}
            combined = "\n\n".join(responses.values())
            ver_t = time.time()
            ver = self.agents['verification'].verify(masked_query, combined, all_contexts[:5])
            responses['verification'] = ver['response']
            yield {
                'type': 'verification_result',
                'verified': ver['verification'].get('verified', True),
                'contradictions': ver['verification'].get('contradictions', []),
                'hallucination_flags': ver['verification'].get('hallucination_flags', []),
                'confidence_adjustment': ver['verification'].get('confidence_adjustment', 0.0),
                'timestamp': time.time(),
            }
            yield {
                'type': 'agent_complete', 'agent': 'verification',
                'duration_ms': int((time.time() - ver_t) * 1000),
                'summary': 'Verification complete',
                'response': ver['response'],
                'confidence': {'score': 0.85, 'level': 'HIGH'},
                'timestamp': time.time(),
            }

        yield {'type': 'assembly_start', 'timestamp': time.time()}

        final_response = self._assemble_response(responses, routing['format'])
        retrieval_score = self.confidence_scorer.score_retrieval(all_contexts, masked_query)
        response_score = self.confidence_scorer.score_response(final_response, masked_query, all_contexts)
        confidence = self.confidence_scorer.score_overall(retrieval_score, response_score, routing['confidence'])
        confidence['level'] = confidence['level'].upper()

        yield {
            'type': 'confidence_check',
            'retrieval_score': retrieval_score,
            'response_score': response_score,
            'overall_score': confidence['score'],
            'level': confidence['level'],
            'should_retry': confidence['should_retry'],
            'breakdown': confidence['breakdown'],
            'timestamp': time.time(),
        }

        # Stream text
        chunk_size = 80
        masked = self.pii_guardrail.mask_response(final_response)
        for i in range(0, len(masked), chunk_size):
            yield {'type': 'text_delta', 'text': masked[i:i + chunk_size]}
            await asyncio.sleep(0.015)

        # Follow-up questions
        followups = await self._generate_followups(masked_query, masked)
        yield {'type': 'followup_questions', 'questions': followups, 'timestamp': time.time()}

        tokens = int(len(masked.split()) * 1.3)
        co2 = round(tokens * 0.025 / 1000, 6)
        sources = self._build_sources(all_contexts)

        yield {
            'type': 'complete',
            'total_ms': int((time.time() - t0) * 1000),
            'tokens_used': tokens,
            'co2_estimate': co2,
            'sources': sources,
            'confidence': confidence,
            'timestamp': time.time(),
        }

    # ─────────────────────────────────────────────
    # Helpers
    # ─────────────────────────────────────────────
    def _assemble_response(self, responses: dict, fmt: str) -> str:
        if not responses:
            return "No response generated."
        # For full_analysis, combine all agent outputs with headers
        parts = []
        order = ['retrieval', 'root_cause', 'resolution', 'risk', 'executive_summary', 'verification']
        headers = {
            'retrieval': '## Similar Incidents Retrieved',
            'root_cause': '## Root Cause Analysis',
            'resolution': '## Recommended Resolution',
            'risk': '## Risk Assessment',
            'executive_summary': '## Executive Summary',
            'verification': '## Verification Notes',
        }
        for key in order:
            if key in responses:
                parts.append(f"{headers.get(key, f'## {key.title()}')}\n\n{responses[key]}")
        return "\n\n---\n\n".join(parts) if parts else list(responses.values())[0]

    def _build_sources(self, contexts: list) -> list:
        sources = []
        for i, ctx in enumerate(contexts[:10]):
            meta = ctx.get('metadata', {})
            dist = ctx.get('distance', 0.5)
            score = round(max(0, 1.0 - (dist or 0.5) / 1.2), 3)
            sources.append({
                'index': i + 1,
                'document': meta.get('ticket_id', f'Ticket-{i+1}'),
                'page': meta.get('ticket_type', 'N/A'),
                'chunk': i,
                'score': score,
                'trust_tier': 'AUTHORITATIVE' if score > 0.75 else 'SECONDARY' if score > 0.5 else 'UNVERIFIED',
                'text': ctx['text'],  # full text — no truncation
                'metadata': meta,
            })
        return sources

    def _agent_task_label(self, name: str) -> str:
        labels = {
            'retrieval': 'Searching similar incidents',
            'root_cause': 'Analysing root cause',
            'resolution': 'Generating resolution steps',
            'risk': 'Assessing SLA risk',
            'verification': 'Cross-checking evidence',
            'executive_summary': 'Drafting executive summary',
        }
        return labels.get(name, name)

    async def _generate_followups(self, query: str, response: str) -> list:
        try:
            from app.core.llm import fast_llm
            prompt = f"""Based on this incident query and response, suggest 3 concise follow-up questions a user might ask next.
Return ONLY a JSON array of 3 strings.

Query: {query}
Response (first 300 chars): {response[:300]}

JSON array:"""
            content = fast_llm.invoke(prompt).content.strip()
            if '```' in content:
                content = content.split('```')[1].replace('json', '').strip()
            import json
            questions = json.loads(content)
            return questions[:3] if isinstance(questions, list) else []
        except Exception:
            return [
                "What is the estimated resolution time?",
                "Which teams should be notified?",
                "Are there any similar open incidents?",
            ]

    def _blocked_response(self, query: str) -> Dict:
        return {
            'success': False, 'query': query,
            'response': 'Query blocked by security guardrail.',
            'confidence': {'score': 0.0, 'level': 'LOW', 'should_retry': False,
                           'breakdown': {'retrieval': 0.0, 'response': 0.0, 'routing': 0.0}},
            'agent': 'guardrail', 'routing': {}, 'attempts': 1, 'retry_history': [],
            'warning': 'Blocked', 'query_id': str(uuid.uuid4()), 'timestamp': datetime.now(),
            'contexts': [], 'sources': [], 'tokens_used': 0, 'co2_estimate': 0.0,
        }

    def _mock_response(self, query: str) -> Dict:
        response = """## Similar Incidents Retrieved

Found 5 similar incidents related to login/authentication failures after deployment.

## Root Cause Analysis

**Primary Root Cause:** Database connection pool exhaustion following deployment of v2.3.1.

## Recommended Resolution

1. **Immediate:** Restart application servers to reset connection pools
2. **Short-term:** Roll back to v2.3.0 if restart fails
3. **Long-term:** Implement connection pool monitoring alerts

## Risk Assessment

- Risk Level: HIGH
- SLA Breach Probability: 0.72
- Estimated Resolution: 2 hours

## Executive Summary

A P1 incident affecting user authentication was triggered by the latest deployment."""
        tokens = int(len(response.split()) * 1.3)
        return {
            'success': True, 'query': query, 'response': response,
            'confidence': {'score': 0.87, 'level': 'HIGH', 'should_retry': False,
                           'breakdown': {'retrieval': 0.88, 'response': 0.86, 'routing': 0.87}},
            'agent': 'executive_summary', 'routing': {'intent': 'full_analysis', 'agents': ['retrieval', 'root_cause', 'resolution', 'risk', 'verification', 'executive_summary']},
            'attempts': 1, 'retry_history': [], 'warning': None,
            'query_id': str(uuid.uuid4()), 'timestamp': datetime.now(),
            'contexts': [], 'sources': [
                {'index': 1, 'document': 'INC-2341', 'page': 'Technical', 'chunk': 0,
                 'score': 0.91, 'trust_tier': 'AUTHORITATIVE',
                 'text': 'Login failure after deployment v2.1.0 — root cause: DB pool exhaustion', 'metadata': {}},
                {'index': 2, 'document': 'INC-1987', 'page': 'Technical', 'chunk': 0,
                 'score': 0.84, 'trust_tier': 'AUTHORITATIVE',
                 'text': 'Authentication timeout — resolved by connection pool restart', 'metadata': {}},
            ],
            'tokens_used': tokens, 'co2_estimate': round(tokens * 0.025 / 1000, 6),
        }

    async def _mock_stream(self, query: str, t0: float):
        mock_agents = ['retrieval', 'root_cause', 'resolution', 'risk', 'verification', 'executive_summary']
        mock_sources = [
            {'index': 1, 'document': 'INC-2341', 'page': 'Technical', 'chunk': 0,
             'score': 0.91, 'trust_tier': 'AUTHORITATIVE',
             'text': 'Login failure after deployment — DB pool exhaustion', 'metadata': {}},
            {'index': 2, 'document': 'INC-1987', 'page': 'Technical', 'chunk': 0,
             'score': 0.84, 'trust_tier': 'AUTHORITATIVE',
             'text': 'Authentication timeout resolved by connection pool restart', 'metadata': {}},
            {'index': 3, 'document': 'INC-3102', 'page': 'Network', 'chunk': 0,
             'score': 0.76, 'trust_tier': 'SECONDARY',
             'text': 'Network latency spike post-deployment — load balancer misconfiguration', 'metadata': {}},
        ]

        yield {
            'type': 'orchestrator_decision',
            'intent': 'full_analysis', 'agents': mock_agents,
            'reasoning': 'Full incident analysis requested', 'format': 'analytical',
            'timestamp': time.time(),
        }
        await asyncio.sleep(0.12)

        for i, name in enumerate(mock_agents):
            yield {'type': 'agent_start', 'agent': name,
                   'task': self._agent_task_label(name), 'attempt': 1,
                   'max_attempts': 1, 'timestamp': time.time()}
            await asyncio.sleep(0.3 + i * 0.1)

            if name == 'retrieval':
                yield {'type': 'rag_retrieval', 'docs_found': 3,
                       'context_summary': 'Retrieved 3 similar incidents',
                       'sources': mock_sources, 'timestamp': time.time()}

            if name == 'verification':
                yield {'type': 'verification_result', 'verified': True,
                       'contradictions': [], 'hallucination_flags': [],
                       'confidence_adjustment': 0.05, 'timestamp': time.time()}

            yield {'type': 'agent_complete', 'agent': name,
                   'duration_ms': 300 + i * 80,
                   'summary': f"{name.replace('_', ' ').title()} completed",
                   'response': f'Mock response from {name}',
                   'confidence': {'score': 0.87, 'level': 'HIGH'},
                   'timestamp': time.time()}

        yield {'type': 'assembly_start', 'timestamp': time.time()}
        await asyncio.sleep(0.1)

        yield {'type': 'confidence_check', 'retrieval_score': 0.88,
               'response_score': 0.86, 'overall_score': 0.87, 'level': 'HIGH',
               'should_retry': False,
               'breakdown': {'retrieval': 0.88, 'response': 0.86, 'routing': 0.87},
               'timestamp': time.time()}

        mock_text = """## Similar Incidents Retrieved

Found **3 similar incidents** related to authentication failures post-deployment.

| Incident | Type | Resolution | Score |
|---|---|---|---|
| INC-2341 | Technical | DB pool restart | 0.91 |
| INC-1987 | Technical | Connection reset | 0.84 |
| INC-3102 | Network | LB reconfiguration | 0.76 |

---

## Root Cause Analysis

**Primary Root Cause:** Database connection pool exhaustion following deployment of v2.3.1.

**Contributing Factors:**
- Insufficient connection pool size for peak load
- Missing health check on deployment pipeline

---

## Recommended Resolution

1. **Immediate (now):** Restart application servers to reset connection pools
2. **Short-term (24h):** Roll back to v2.3.0 if restart fails
3. **Long-term:** Add connection pool monitoring and deployment health gates

---

## Risk Assessment

- **Risk Level:** HIGH
- **SLA Breach Probability:** 72%
- **Estimated Resolution:** 2 hours
- **Escalation Path:** L1 Support → L2 Engineering → Platform Team

---

## Executive Summary

A P1 authentication incident was triggered by deployment v2.3.1. Root cause is DB connection pool exhaustion. Immediate restart recommended. SLA breach risk is HIGH at 72%."""

        chunk_size = 80
        for i in range(0, len(mock_text), chunk_size):
            yield {'type': 'text_delta', 'text': mock_text[i:i + chunk_size]}
            await asyncio.sleep(0.015)

        yield {'type': 'followup_questions',
               'questions': [
                   'What is the rollback procedure for v2.3.1?',
                   'Which teams need to be notified for a P1 incident?',
                   'How can we prevent connection pool exhaustion in future deployments?',
               ], 'timestamp': time.time()}

        tokens = int(len(mock_text.split()) * 1.3)
        yield {
            'type': 'complete',
            'total_ms': int((time.time() - t0) * 1000),
            'tokens_used': tokens,
            'co2_estimate': round(tokens * 0.025 / 1000, 6),
            'sources': mock_sources,
            'confidence': {'score': 0.87, 'level': 'HIGH', 'should_retry': False,
                           'breakdown': {'retrieval': 0.88, 'response': 0.86, 'routing': 0.87}},
            'timestamp': time.time(),
        }
