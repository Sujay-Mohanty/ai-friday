"""
PII Detection and Masking Guardrail
Prevents personal financial data from being exposed to LLM
"""
import re
from typing import Dict, List, Tuple

class PIIGuardrail:
    """Detect and mask PII in queries and responses"""
    
    # Patterns for PII detection
    PATTERNS = {
        'transaction_id': r'TXN\d{6,}',
        'account_number': r'\b\d{10,16}\b',
        'ssn': r'\b\d{3}-\d{2}-\d{4}\b',
        'credit_card': r'\b\d{4}[\s-]?\d{4}[\s-]?\d{4}[\s-]?\d{4}\b',
        'phone': r'\b\d{3}[-.]?\d{3}[-.]?\d{4}\b',
        'email': r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b',
        'routing_number': r'\b\d{9}\b',
    }
    
    # Sensitive fields that should be masked
    SENSITIVE_FIELDS = [
        'transaction_id', 'merchant', 'account_number', 
        'ssn', 'credit_card', 'phone', 'email', 'routing_number'
    ]
    
    def __init__(self):
        self.detected_pii = []
    
    def mask_query(self, query: str) -> Tuple[str, List[Dict]]:
        """
        Mask PII in user query
        Returns: (masked_query, detected_pii_list)
        """
        masked_query = query
        detected = []
        
        for pii_type, pattern in self.PATTERNS.items():
            matches = re.finditer(pattern, query)
            for match in matches:
                original = match.group()
                masked = self._mask_value(original, pii_type)
                masked_query = masked_query.replace(original, masked)
                detected.append({
                    'type': pii_type,
                    'original': original,
                    'masked': masked
                })
        
        self.detected_pii = detected
        return masked_query, detected
    
    def mask_context(self, context: str) -> str:
        """
        Mask PII in retrieved context before sending to LLM
        """
        masked_context = context
        
        for pii_type, pattern in self.PATTERNS.items():
            masked_context = re.sub(pattern, f'[{pii_type.upper()}]', masked_context)
        
        return masked_context
    
    def mask_response(self, response: str) -> str:
        """
        Mask any PII that might have leaked into response
        """
        masked_response = response
        
        for pii_type, pattern in self.PATTERNS.items():
            masked_response = re.sub(pattern, f'[{pii_type.upper()}]', masked_response)
        
        return masked_response
    
    def sanitize_metadata(self, metadata: Dict) -> Dict:
        """
        Remove sensitive fields from metadata
        """
        sanitized = metadata.copy()
        
        for field in self.SENSITIVE_FIELDS:
            if field in sanitized:
                if field == 'transaction_id':
                    # Keep first 3 chars for reference
                    sanitized[field] = sanitized[field][:3] + '***'
                elif field == 'merchant':
                    # Keep merchant but mask specific identifiers
                    sanitized[field] = self._mask_merchant(sanitized[field])
                else:
                    sanitized[field] = '[REDACTED]'
        
        return sanitized
    
    def _mask_value(self, value: str, pii_type: str) -> str:
        """Mask a specific PII value"""
        if pii_type == 'transaction_id':
            return value[:3] + '***'
        elif pii_type == 'credit_card':
            return '**** **** **** ' + value[-4:]
        elif pii_type == 'ssn':
            return '***-**-' + value[-4:]
        elif pii_type == 'phone':
            return '***-***-' + value[-4:]
        elif pii_type == 'email':
            parts = value.split('@')
            return parts[0][:2] + '***@' + parts[1]
        else:
            return '[REDACTED]'
    
    def _mask_merchant(self, merchant: str) -> str:
        """Mask merchant name partially"""
        if len(merchant) <= 3:
            return merchant
        return merchant[:3] + '*' * (len(merchant) - 3)
    
    def validate_safe_aggregation(self, query: str) -> bool:
        """
        Check if query is asking for safe aggregated data
        (e.g., total spending, category analysis) vs specific transactions
        """
        safe_keywords = [
            'total', 'average', 'sum', 'spending', 'category',
            'trend', 'budget', 'analysis', 'how much', 'monthly'
        ]
        
        unsafe_keywords = [
            'transaction id', 'merchant name', 'specific transaction',
            'account number', 'card number'
        ]
        
        query_lower = query.lower()
        
        # Check for unsafe patterns
        for keyword in unsafe_keywords:
            if keyword in query_lower:
                return False
        
        # Check for safe patterns
        for keyword in safe_keywords:
            if keyword in query_lower:
                return True
        
        # Default to safe if unclear
        return True
    
    def get_safe_summary(self, data: Dict) -> Dict:
        """
        Create a safe summary of financial data for LLM
        Only includes aggregated, non-identifiable information
        """
        return {
            'total_amount': data.get('amount', 0),
            'category': data.get('category', 'Unknown'),
            'transaction_type': data.get('transaction_type', 'Unknown'),
            'date': data.get('date', 'Unknown'),
            'payment_method': data.get('payment_method', 'Unknown'),
            # Exclude: transaction_id, merchant, description
        }
