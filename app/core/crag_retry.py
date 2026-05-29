"""
C-RAG Retry Mechanism
Automatically improves low-confidence responses
"""
from typing import Dict

from app.core.llm import fast_llm


class CRAGRetryEngine:
    """Corrective RAG with retry mechanism"""

    MAX_RETRIES = 3

    def __init__(self):
        self.llm = fast_llm

    def refine_query(self, original_query: str, attempt: int) -> str:
        """Refine query for better retrieval. Different strategy per attempt."""
        if attempt == 1:
            return self._expand_query(original_query)
        elif attempt == 2:
            return self._simplify_query(original_query)
        else:
            return self._rephrase_query(original_query)

    def _expand_query(self, query: str) -> str:
        prompt = f"""Expand this query by adding relevant financial terms and synonyms.
Keep it concise (1-2 sentences).

Original: {query}

Expanded query:"""
        return self.llm.invoke(prompt).content.strip()

    def _simplify_query(self, query: str) -> str:
        prompt = f"""Simplify this query to its core intent. Remove unnecessary details.
Keep it short and focused.

Original: {query}

Simplified query:"""
        return self.llm.invoke(prompt).content.strip()

    def _rephrase_query(self, query: str) -> str:
        prompt = f"""Rephrase this query in a different way while keeping the same meaning.

Original: {query}

Rephrased query:"""
        return self.llm.invoke(prompt).content.strip()

    def apply_strategy(self, strategy: Dict, current_query: str, response: str = '', contexts: list = None) -> str:
        """Apply a retry strategy and return the refined query."""
        attempt = strategy.get('attempt', 1)
        return self.refine_query(current_query, attempt)

    def should_retry(self, confidence_result: Dict, attempt: int) -> bool:
        if attempt >= self.MAX_RETRIES:
            return False
        return confidence_result.get('should_retry', False)

    def get_retry_strategy(self, attempt: int) -> Dict:
        strategies = {
            1: {'name': 'Query Expansion', 'description': 'Expanding query with related terms', 'n_results': 7},
            2: {'name': 'Query Simplification', 'description': 'Simplifying query to core intent', 'n_results': 5},
            3: {'name': 'Query Rephrasing', 'description': 'Rephrasing query completely', 'n_results': 10}
        }
        return strategies.get(attempt, strategies[1])
