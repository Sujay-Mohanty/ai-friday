"""
Financial Data Chunking Strategy
Optimized for personal finance transaction data
"""
import pandas as pd
from typing import List, Dict
from datetime import datetime

class FinancialDataChunker:
    """
    Chunk financial transaction data for optimal retrieval
    Strategy: Group transactions by time period and category for semantic coherence
    """
    
    def __init__(self, chunk_strategy='monthly_category'):
        """
        chunk_strategy options:
        - 'monthly_category': Group by month + category
        - 'weekly': Group by week
        - 'category': Group by category only
        - 'individual': Each transaction as separate chunk (for detailed queries)
        """
        self.chunk_strategy = chunk_strategy
    
    def chunk_transactions(self, df: pd.DataFrame) -> List[Dict]:
        """
        Convert transaction dataframe into chunks with metadata
        Returns list of chunks with text and metadata
        """
        if self.chunk_strategy == 'monthly_category':
            return self._chunk_by_monthly_category(df)
        elif self.chunk_strategy == 'weekly':
            return self._chunk_by_week(df)
        elif self.chunk_strategy == 'category':
            return self._chunk_by_category(df)
        elif self.chunk_strategy == 'individual':
            return self._chunk_individual(df)
        else:
            raise ValueError(f"Unknown chunk strategy: {self.chunk_strategy}")
    
    def _chunk_by_monthly_category(self, df: pd.DataFrame) -> List[Dict]:
        """Group transactions by month and category"""
        chunks = []
        
        # Convert date to datetime
        df['date'] = pd.to_datetime(df['date'])
        df['year_month'] = df['date'].dt.to_period('M')
        
        # Group by month and category
        for (year_month, category), group in df.groupby(['year_month', 'category']):
            # Create summary text
            total_amount = group['amount'].sum()
            count = len(group)
            avg_amount = group['amount'].mean()
            
            # Transaction types breakdown
            type_counts = group['transaction_type'].value_counts().to_dict()
            
            # Payment methods breakdown
            payment_counts = group['payment_method'].value_counts().to_dict()
            
            text = f"""
Period: {year_month}
Category: {category}
Total Transactions: {count}
Total Amount: ${total_amount:.2f}
Average Amount: ${avg_amount:.2f}
Transaction Types: {type_counts}
Payment Methods: {payment_counts}

Transaction Details:
"""
            # Add individual transactions (without PII)
            for _, row in group.iterrows():
                text += f"- {row['date'].strftime('%Y-%m-%d')}: ${row['amount']:.2f} ({row['transaction_type']}) via {row['payment_method']}\n"
            
            chunks.append({
                'text': text.strip(),
                'metadata': {
                    'year_month': str(year_month),
                    'category': category,
                    'total_amount': float(total_amount),
                    'transaction_count': int(count),
                    'avg_amount': float(avg_amount),
                    'chunk_type': 'monthly_category'
                }
            })
        
        return chunks
    
    def _chunk_by_week(self, df: pd.DataFrame) -> List[Dict]:
        """Group transactions by week"""
        chunks = []
        
        df['date'] = pd.to_datetime(df['date'])
        df['year_week'] = df['date'].dt.to_period('W')
        
        for year_week, group in df.groupby('year_week'):
            total_amount = group['amount'].sum()
            count = len(group)
            
            # Category breakdown
            category_summary = group.groupby('category')['amount'].agg(['sum', 'count']).to_dict()
            
            text = f"""
Week: {year_week}
Total Transactions: {count}
Total Amount: ${total_amount:.2f}

Category Breakdown:
"""
            for category in group['category'].unique():
                cat_data = group[group['category'] == category]
                text += f"- {category}: ${cat_data['amount'].sum():.2f} ({len(cat_data)} transactions)\n"
            
            chunks.append({
                'text': text.strip(),
                'metadata': {
                    'year_week': str(year_week),
                    'total_amount': float(total_amount),
                    'transaction_count': int(count),
                    'chunk_type': 'weekly'
                }
            })
        
        return chunks
    
    def _chunk_by_category(self, df: pd.DataFrame) -> List[Dict]:
        """Group all transactions by category"""
        chunks = []
        
        df['date'] = pd.to_datetime(df['date'])
        
        for category, group in df.groupby('category'):
            total_amount = group['amount'].sum()
            count = len(group)
            avg_amount = group['amount'].mean()
            
            # Time range
            date_range = f"{group['date'].min().strftime('%Y-%m-%d')} to {group['date'].max().strftime('%Y-%m-%d')}"
            
            text = f"""
Category: {category}
Total Transactions: {count}
Total Amount: ${total_amount:.2f}
Average Amount: ${avg_amount:.2f}
Date Range: {date_range}

Monthly Breakdown:
"""
            # Monthly breakdown
            monthly = group.groupby(group['date'].dt.to_period('M'))['amount'].agg(['sum', 'count'])
            for month, row in monthly.iterrows():
                text += f"- {month}: ${row['sum']:.2f} ({int(row['count'])} transactions)\n"
            
            chunks.append({
                'text': text.strip(),
                'metadata': {
                    'category': category,
                    'total_amount': float(total_amount),
                    'transaction_count': int(count),
                    'avg_amount': float(avg_amount),
                    'chunk_type': 'category'
                }
            })
        
        return chunks
    
    def _chunk_individual(self, df: pd.DataFrame) -> List[Dict]:
        """Each transaction as individual chunk (for detailed queries)"""
        chunks = []
        
        df['date'] = pd.to_datetime(df['date'])
        
        for _, row in df.iterrows():
            text = f"""
Date: {row['date'].strftime('%Y-%m-%d')}
Category: {row['category']}
Amount: ${row['amount']:.2f}
Transaction Type: {row['transaction_type']}
Payment Method: {row['payment_method']}
"""
            
            chunks.append({
                'text': text.strip(),
                'metadata': {
                    'date': row['date'].strftime('%Y-%m-%d'),
                    'category': row['category'],
                    'amount': float(row['amount']),
                    'transaction_type': row['transaction_type'],
                    'payment_method': row['payment_method'],
                    'chunk_type': 'individual'
                }
            })
        
        return chunks
    
    def create_multi_strategy_chunks(self, df: pd.DataFrame) -> List[Dict]:
        """
        Create chunks using multiple strategies for comprehensive coverage
        Useful for handling diverse query types
        """
        all_chunks = []
        
        # Monthly + Category (for spending analysis)
        monthly_cat_chunks = self._chunk_by_monthly_category(df)
        all_chunks.extend(monthly_cat_chunks)
        
        # Category summary (for category-specific queries)
        category_chunks = self._chunk_by_category(df)
        all_chunks.extend(category_chunks)
        
        # Weekly (for recent activity queries)
        weekly_chunks = self._chunk_by_week(df)
        all_chunks.extend(weekly_chunks)
        
        return all_chunks
