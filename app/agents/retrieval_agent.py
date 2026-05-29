from app.agents.base_agent import BaseAgent


class RetrievalAgent(BaseAgent):
    def __init__(self):
        super().__init__(
            agent_name="retrieval",
            system_prompt="""You are an incident retrieval specialist. Given a user query about an IT or customer support incident, 
summarize the most relevant historical tickets retrieved, highlighting patterns, common causes, and resolutions found.
Present findings as a structured list of similar incidents with their key details."""
        )

    def can_handle(self, query: str) -> float:
        return 0.9  # Always runs first in the pipeline

    def process(self, query: str) -> dict:
        contexts = self.retrieve_context(query, n_results=8)
        response = self.generate_response(query, contexts)
        return {
            'agent': self.agent_name,
            'response': response,
            'contexts': contexts,
            'metadata': {'num_contexts': len(contexts)}
        }
