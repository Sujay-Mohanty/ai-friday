from app.agents.base_agent import BaseAgent


class ResolutionAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            agent_name="resolution",
            system_prompt="""You are an incident resolution specialist. Based on historical ticket resolutions retrieved,
recommend concrete remediation steps for the described incident.
Structure your response as:
1. **Immediate Actions** (do now, within 1 hour)
2. **Short-term Fix** (within 24 hours)
3. **Long-term Prevention** (process/system improvements)
Each step must be actionable and specific. Reference similar resolved tickets where applicable."""
        )

    def can_handle(self, query: str) -> float:
        keywords = ['fix', 'resolve', 'solution', 'how to', 'remediat', 'steps', 'repair']
        q = query.lower()
        return 0.85 if any(k in q for k in keywords) else 0.6
