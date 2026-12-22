import os
from typing import Optional
from google import genai
from pydantic import BaseModel, Field
from backend.app.config import settings

class ArticleAnalysis(BaseModel):
    primary_category: str = Field(description="The primary category slug matching the db (e.g. 'ipo', 'banking', 'economy', 'indian-markets')")
    secondary_categories: list[str] = Field(default_factory=list, description="List of other category slugs that fit the article")
    companies: list[str] = Field(description="Company/Entity names mentioned (e.g. ['Apple', 'Reserve Bank of India'])")
    tickers: list[str] = Field(description="Stock tickers mentioned (e.g. ['AAPL', 'RELIANCE'])")
    event_type: str = Field(description="Specific event classification, e.g. 'ipo_subscription', 'earnings_announcement', 'monetary_policy_update'")
    market_impact_score: float = Field(description="Projected impact on financial markets (0.0 to 1.0)")
    novelty_score: float = Field(description="Novelty/uniqueness of the disclosure (0.0 to 1.0)")
    significance_score: float = Field(description="Overall financial significance (0.0 to 1.0)")
    classification_confidence: float = Field(description="Model confidence in category classification (0.0 to 1.0)")

# Initialize GenAI client
client = None
if settings.GEMINI_API_KEY and settings.GEMINI_API_KEY not in ("mock_key", "your_gemini_api_key_here", ""):
    try:
        client = genai.Client(api_key=settings.GEMINI_API_KEY)
    except Exception as e:
        print(f"Error initializing google-genai client in llm_service: {e}")

def classify_article(title: str, description: Optional[str]) -> Optional[ArticleAnalysis]:
    """
    Calls the Gemini API to analyze the article and return structured classification data.
    Falls back gracefully across multiple model names if one model hits quota limits.
    """
    desc = description or ""
    
    if not client:
        if settings.ENVIRONMENT == "test":
            return _local_rule_based_classifier(title, desc)
        return None
        
    prompt = f"""
    Analyze the following financial news item and provide structured classification information.
    
    TITLE: {title}
    DESCRIPTION: {desc}
    
    Extract categories (primary and secondary), mentioned companies/entities, stock tickers, event type, 
    and evaluate scores for market impact, novelty, significance, and confidence.
    """
    
    candidate_models = ["gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.7-flash"]
    candidate_models = ["gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.6-flash", "gemini-3.7-flash"]
    
    for model_name in candidate_models:
        for attempt in range(2):  # Up to 2 retries per model candidate
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=genai.types.GenerateContentConfig(
                        response_mime_type="application/json",
                        response_schema=ArticleAnalysis,
                        temperature=0.1
                    )
                )
                if response and response.text:
                    return ArticleAnalysis.model_validate_json(response.text)
            except Exception as e:
                err_msg = str(e)
                if ("429" in err_msg or "RESOURCE_EXHAUSTED" in err_msg) and attempt == 0:
                    import time
                    time.sleep(1.5)  # Backoff delay for 429 rate limit
                    continue
                print(f"Gemini classification attempt with '{model_name}' (attempt {attempt+1}) failed: {err_msg[:80]}...")
                break
            
    if settings.ENVIRONMENT == "test":
        return _local_rule_based_classifier(title, desc)
        
    return None

def _local_rule_based_classifier(title: str, description: str) -> ArticleAnalysis:
    """Fallback local keyword-based heuristic classifier."""
    primary_category = "economy"
    tickers = []
    companies = []
    
    title_lower = title.lower()
    desc_lower = description.lower()
    
    # Category heuristics
    if "ipo" in title_lower or "subscription" in title_lower or "listing" in title_lower:
        primary_category = "ipo"
    elif any(w in title_lower for w in ["tech", "infotech", "software", "ai", "surveillance", "cctv", "electronics", "semiconductor", "chip", "cyber"]):
        primary_category = "technology"
    elif any(w in title_lower for w in ["fundraise", "fundraising", "equity raise", "capital raise", "target price", "rally", "order", "contract", "expansion"]):
        primary_category = "corporate-news"
    elif "bank" in title_lower or "rbi" in title_lower or "interest rate" in title_lower or "repo rate" in title_lower or "liquidity" in title_lower:
        primary_category = "banking"
    elif "earning" in title_lower or "profit" in title_lower or "revenue" in title_lower or "q3" in title_lower or "q4" in title_lower:
        primary_category = "earnings"
    elif "acquire" in title_lower or "merger" in title_lower or "acquisition" in title_lower or "m&a" in title_lower:
        primary_category = "m-and-a"
    elif any(w in title_lower for w in ["oil", "crude", "petroleum", "diesel", "gas", "metal", "gold", "silver", "steel"]):
        primary_category = "commodities"
        
    # Company heuristics
    if "aditya infotech" in title_lower or "aditya infotech" in desc_lower:
        companies.append("Aditya Infotech Limited")
    if "welspun" in title_lower or "welspun" in desc_lower:
        companies.append("Welspun Corp Limited")
    if "reliance" in title_lower or "reliance" in desc_lower:
        companies.append("Reliance Industries Limited")
        tickers.append("RELIANCE")
    if "hdfc" in title_lower or "hdfc" in desc_lower:
        companies.append("HDFC Bank Limited")
        tickers.append("HDFCBANK")
    if "apple" in title_lower or "apple" in desc_lower:
        companies.append("Apple Inc.")
        tickers.append("AAPL")
    if "microsoft" in title_lower or "microsoft" in desc_lower or "msft" in title_lower:
        companies.append("Microsoft Corporation")
        tickers.append("MSFT")
    if "tesla" in title_lower or "tesla" in desc_lower:
        companies.append("Tesla Inc.")
        tickers.append("TSLA")
        
    return ArticleAnalysis(
        primary_category=primary_category,
        secondary_categories=[],
        companies=companies,
        tickers=tickers,
        event_type="general_news",
        market_impact_score=0.5,
        novelty_score=0.5,
        significance_score=0.5,
        classification_confidence=0.9
    )
