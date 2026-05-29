from app.agents.base_agent import BaseAgent
import json
import re


class RiskAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            agent_name="risk",
            system_prompt="""You are an SLA risk and escalation analyst. Based on the incident description and historical data,
assess the risk profile. Return a JSON object with this exact structure:
{
  "risk_level": "CRITICAL|HIGH|MEDIUM|LOW",
  "sla_breach_probability": 0.0-1.0,
  "estimated_resolution_hours": number,
  "escalation_path": ["L1 Support", "L2 Engineering", "..."],
  "business_impact": "brief description",
  "affected_users_estimate": number,
  "priority_recommendation": "P1|P2|P3|P4"
}
After the JSON, add a brief prose explanation (2-3 sentences)."""
        )

    def can_handle(self, query: str) -> float:
        keywords = ['risk', 'sla', 'escalat', 'impact', 'priority', 'breach', 'severity']
        q = query.lower()
        return 0.85 if any(k in q for k in keywords) else 0.5

    def process(self, query: str) -> dict:
        contexts = self.retrieve_context(query)
        response = self.generate_response(query, contexts)
        # Try to extract structured risk data
        risk_data = {}
        try:
            match = re.search(r'\{.*?\}', response, re.DOTALL)
            if match:
                risk_data = json.loads(match.group())
        except Exception:
            pass
        return {
            'agent': self.agent_name,
            'response': response,
            'contexts': contexts,
            'metadata': {'num_contexts': len(contexts), 'risk_data': risk_data}
        }
