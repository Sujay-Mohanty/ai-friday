from typing import Dict, List
import re


class ConfidenceScorer:
    HIGH_CONFIDENCE = 0.80
    MEDIUM_CONFIDENCE = 0.55

    def score_retrieval(self, contexts: List[Dict], query: str) -> float:
        if not contexts:
            return 0.0
        scores = []

        # 1. Similarity score from ChromaDB distance (cosine distance → similarity)
        distances = [c.get('distance') for c in contexts if c.get('distance') is not None]
        if distances:
            # ChromaDB cosine distance: 0=identical, 2=opposite. Typical good match: 0.2-0.6
            avg_dist = sum(distances) / len(distances)
            # Map [0, 1.5] → [1.0, 0.0] with a gentler curve
            sim = max(0.0, 1.0 - (avg_dist / 1.2))
            scores.append(sim)

        # 2. Result count (5+ is full score)
        scores.append(min(len(contexts) / 5.0, 1.0))

        # 3. Metadata relevance — check if retrieved tickets match query intent
        scores.append(self._score_metadata_relevance(contexts, query))

        return sum(scores) / len(scores)

    def score_response(self, response: str, query: str, contexts: List[Dict]) -> float:
        scores = [
            self._score_length(response),
            self._score_specificity(response, query),
            self._score_grounding(response, contexts),
            self._score_uncertainty(response),
        ]
        return sum(scores) / len(scores)

    def score_overall(self, retrieval_score: float, response_score: float,
                      routing_confidence: float = 1.0) -> Dict:
        overall = retrieval_score * 0.4 + response_score * 0.4 + routing_confidence * 0.2
        overall = min(1.0, overall)
        if overall >= self.HIGH_CONFIDENCE:
            level, should_retry = 'high', False
        elif overall >= self.MEDIUM_CONFIDENCE:
            level, should_retry = 'medium', False
        else:
            level, should_retry = 'low', True
        return {
            'score': round(overall, 3), 'level': level, 'should_retry': should_retry,
            'breakdown': {
                'retrieval': round(retrieval_score, 3),
                'response': round(response_score, 3),
                'routing': round(routing_confidence, 3),
            }
        }

    def _score_metadata_relevance(self, contexts: List[Dict], query: str) -> float:
        q = query.lower()
        # Check priority keywords
        priority_map = {'critical': 'Critical', 'high': 'High', 'medium': 'Medium', 'low': 'Low',
                        'p1': 'Critical', 'p2': 'High', 'p3': 'Medium'}
        type_map = {'billing': 'Billing inquiry', 'technical': 'Technical issue',
                    'refund': 'Refund request', 'cancellation': 'Cancellation request',
                    'product': 'Product inquiry', 'network': 'Technical issue',
                    'login': 'Technical issue', 'payment': 'Billing inquiry'}

        wanted_priorities = [v for k, v in priority_map.items() if k in q]
        wanted_types = [v for k, v in type_map.items() if k in q]

        if not wanted_priorities and not wanted_types:
            # No specific filter in query — all retrieved docs are relevant
            return 0.75

        relevant = 0
        for ctx in contexts:
            meta = ctx.get('metadata', {})
            p_match = not wanted_priorities or meta.get('ticket_priority', '') in wanted_priorities
            t_match = not wanted_types or meta.get('ticket_type', '') in wanted_types
            if p_match and t_match:
                relevant += 1

        return relevant / len(contexts)

    def _score_length(self, response: str) -> float:
        wc = len(response.split())
        if wc < 20: return 0.3
        if wc < 50: return 0.65
        if wc <= 600: return 1.0
        return 0.85  # Very long responses still good

    def _score_specificity(self, response: str, query: str) -> float:
        """Check if response contains specific, concrete information."""
        indicators = [
            bool(re.search(r'\d+', response)),                          # any number
            bool(re.search(r'ticket|incident|issue|error', response, re.I)),  # domain terms
            bool(re.search(r'priority|critical|high|medium|low', response, re.I)),  # priority
            bool(re.search(r'resolution|resolved|fix|solution|step', response, re.I)),  # action
        ]
        return sum(indicators) / len(indicators)

    def _score_grounding(self, response: str, contexts: List[Dict]) -> float:
        """
        Check if response is grounded in retrieved context.
        Uses product names and ticket subjects (concrete nouns) rather than common words.
        """
        if not contexts:
            return 0.5

        rl = response.lower()
        # Extract product names and subjects from metadata (more reliable than raw text words)
        grounding_terms = set()
        for ctx in contexts:
            meta = ctx.get('metadata', {})
            product = meta.get('product_purchased', '').lower()
            subject = meta.get('ticket_subject', '').lower()
            t_type = meta.get('ticket_type', '').lower()
            if product and len(product) > 3:
                grounding_terms.update(product.split())
            if subject and len(subject) > 3:
                grounding_terms.update(w for w in subject.split() if len(w) > 3)
            if t_type:
                grounding_terms.update(t_type.split())

        # Filter out stop words
        stop = {'with', 'that', 'this', 'from', 'have', 'been', 'were', 'they', 'their',
                'issue', 'problem', 'request', 'inquiry'}
        grounding_terms -= stop

        if not grounding_terms:
            return 0.65  # Can't verify, give benefit of doubt

        matches = sum(1 for t in grounding_terms if t in rl)
        ratio = matches / len(grounding_terms)
        # Even 20% match is reasonable — response synthesises across multiple tickets
        return min(1.0, ratio * 3.0)

    def _score_uncertainty(self, response: str) -> float:
        phrases = ["i don't know", "not sure", "unclear", "cannot determine",
                   "insufficient information", "no information", "unable to find"]
        rl = response.lower()
        count = sum(1 for p in phrases if p in rl)
        return max(0.0, 1.0 - count * 0.25)
