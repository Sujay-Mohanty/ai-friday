from app.agents.base_agent import BaseAgent


class RootCauseAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            agent_name="root_cause",
            system_prompt="""You are a root cause analysis expert for IT and customer support incidents.
Using the retrieved historical tickets as evidence, infer the most probable root cause(s) of the described incident.
Structure your response as:
1. **Primary Root Cause** — most likely cause with confidence level
2. **Contributing Factors** — secondary causes or conditions
3. **Evidence** — which retrieved tickets support this diagnosis
Be specific and technical. Avoid vague answers."""
        )

    def can_handle(self, query: str) -> float:
        keywords = ['why', 'cause', 'reason', 'root', 'failing', 'error', 'issue', 'problem']
        q = query.lower()
        return 0.85 if any(k in q for k in keywords) else 0.5
