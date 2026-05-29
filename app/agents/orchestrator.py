from typing import Dict
import json
from app.core.llm import fast_llm, main_llm

SYSTEM_PERSONA = """You are the Operations Intelligence Agent — an enterprise AI copilot built by TCS for IT operations and customer support teams.

Your capabilities:
- Retrieve and analyse historical support tickets and incidents
- Diagnose root causes of technical failures
- Recommend step-by-step resolutions
- Assess SLA breach risk and escalation paths
- Generate executive summaries and RCA reports

You are powered by a multi-agent RAG system backed by a knowledge base of customer support tickets.
When users ask about incidents, technical issues, or support problems, you activate specialised agents to analyse the knowledge base.
For general questions about yourself, respond helpfully and in character."""

INTENT_AGENTS = {
    'full_analysis':     ['retrieval', 'root_cause', 'resolution', 'risk', 'verification', 'executive_summary'],
    'quick_resolution':  ['retrieval', 'resolution'],
    'risk_assessment':   ['retrieval', 'risk'],
    'root_cause':        ['retrieval', 'root_cause', 'verification'],
    'summary':           ['retrieval', 'executive_summary'],
    'comparison':        ['retrieval', 'root_cause'],
    'conversation':      [],  # No agents — direct persona response
}

INTENT_FORMAT = {
    'full_analysis': 'analytical', 'quick_resolution': 'list',
    'risk_assessment': 'data', 'root_cause': 'analytical',
    'summary': 'summary', 'comparison': 'comparison', 'conversation': 'prose',
}


class OrchestratorAgent:
    def __init__(self):
        self.llm = fast_llm

    def classify_query(self, query: str) -> Dict:
        prompt = f"""{SYSTEM_PERSONA}

Classify the following user query into one of these intents:
- full_analysis: comprehensive incident RCA, resolution, risk, and executive summary
- quick_resolution: user wants fix/remediation steps only
- risk_assessment: SLA risk, escalation path, business impact
- root_cause: why something failed, cause analysis
- summary: executive summary, report, overview
- comparison: compare two or more incidents or issues
- conversation: greetings, questions about you/your capabilities, off-topic, or anything not related to incidents/support tickets

Return ONLY a JSON object:
{{
  "intent": "full_analysis|quick_resolution|risk_assessment|root_cause|summary|comparison|conversation",
  "confidence": 0.0-1.0,
  "reasoning": "brief explanation",
  "format": "analytical|list|data|summary|comparison|prose"
}}

Query: {query}

JSON:"""
        try:
            content = self.llm.invoke(prompt).content.strip()
            if '```' in content:
                content = content.split('```')[1].replace('json', '').strip()
            return json.loads(content)
        except Exception:
            return {'intent': 'full_analysis', 'confidence': 0.6, 'reasoning': 'Default fallback', 'format': 'analytical'}

    def handle_conversation(self, query: str) -> str:
        """Direct persona response for off-topic / greeting queries."""
        prompt = f"""{SYSTEM_PERSONA}

The user has sent a message that is not about a specific incident or support ticket.
Respond helpfully, in character as the Operations Intelligence Agent.
Be concise (2-4 sentences max). Do not make up incident data.

User: {query}
Response:"""
        return main_llm.invoke(prompt).content.strip()

    def route_query(self, query: str) -> Dict:
        classification = self.classify_query(query)
        intent = classification.get('intent', 'full_analysis')
        agents = INTENT_AGENTS.get(intent, INTENT_AGENTS['full_analysis'])
        fmt = classification.get('format') or INTENT_FORMAT.get(intent, 'analytical')
        return {
            'query': query, 'intent': intent, 'agents': agents,
            'format': fmt, 'confidence': classification.get('confidence', 0.7),
            'reasoning': classification.get('reasoning', ''),
        }
