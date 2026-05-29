from app.agents.base_agent import BaseAgent
from typing import Dict, List
import json
import re


class VerificationAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            agent_name="verification",
            system_prompt="""You are a verification specialist. Your job is to cross-check a proposed answer against retrieved evidence.
Identify any hallucinations, unsupported claims, or contradictions.
Return a JSON object:
{
  "verified": true|false,
  "confidence_adjustment": -0.3 to 0.1,
  "contradictions": ["list of contradictions found"],
  "hallucination_flags": ["claims not supported by evidence"],
  "verified_claims": ["claims confirmed by evidence"]
}
Then add a brief verification summary."""
        )

    def can_handle(self, query: str) -> float:
        return 0.7  # Always runs as a post-processing step

    def verify(self, original_query: str, proposed_answer: str, contexts: List[Dict]) -> Dict:
        """Verify a proposed answer against retrieved contexts."""
        context_text = "\n\n".join([f"[Evidence {i+1}] {ctx['text']}" for i, ctx in enumerate(contexts)])
        prompt = f"""{self.system_prompt}

Retrieved Evidence:
{context_text}

Original Query: {original_query}

Proposed Answer to Verify:
{proposed_answer}

Verification JSON:"""
        response = self.llm.invoke(prompt).content
        result = {'verified': True, 'contradictions': [], 'hallucination_flags': [], 'verified_claims': [], 'confidence_adjustment': 0.0}
        try:
            match = re.search(r'\{.*?\}', response, re.DOTALL)
            if match:
                result.update(json.loads(match.group()))
        except Exception:
            pass
        return {'agent': self.agent_name, 'response': response, 'verification': result, 'contexts': contexts}

    def process(self, query: str) -> dict:
        contexts = self.retrieve_context(query)
        response = self.generate_response(query, contexts)
        return {'agent': self.agent_name, 'response': response, 'contexts': contexts, 'metadata': {}}
