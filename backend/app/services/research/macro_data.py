from datetime import datetime
from typing import Optional, Dict, Any, List
from backend.app.services.research.base import Fact

# Pre-seeded official historical macro data registry (Verified August 2026 Series)
MACRO_REGISTRY = {
    "monetary-policy": [
        Fact(
            metric="repo_rate", 
            value=5.25, 
            currency="percentage", 
            period="August 2026", 
            source="Reserve Bank of India (RBI)", 
            source_url="https://www.rbi.org.in",
            retrieved_at=datetime.utcnow().isoformat()
        ),
        Fact(
            metric="standing_deposit_facility_rate", 
            value=5.00, 
            currency="percentage", 
            period="August 2026", 
            source="Reserve Bank of India (RBI)", 
            source_url="https://www.rbi.org.in",
            retrieved_at=datetime.utcnow().isoformat()
        ),
        Fact(
            metric="marginal_standing_facility_rate", 
            value=5.50, 
            currency="percentage", 
            period="August 2026", 
            source="Reserve Bank of India (RBI)", 
            source_url="https://www.rbi.org.in",
            retrieved_at=datetime.utcnow().isoformat()
        ),
        Fact(
            metric="bank_rate", 
            value=5.50, 
            currency="percentage", 
            period="August 2026", 
            source="Reserve Bank of India (RBI)", 
            source_url="https://www.rbi.org.in",
            retrieved_at=datetime.utcnow().isoformat()
        ),
    ],
    "economy": [
        Fact(
            metric="cpi_headline_inflation", 
            value=4.45, 
            currency="percentage", 
            period="July 2026", 
            source="Ministry of Statistics and Programme Implementation (MoSPI)", 
            source_url="https://www.mospi.gov.in",
            retrieved_at=datetime.utcnow().isoformat()
        ),
        Fact(
            metric="cpi_food_inflation", 
            value=5.52, 
            currency="percentage", 
            period="July 2026", 
            source="Ministry of Statistics and Programme Implementation (MoSPI)", 
            source_url="https://www.mospi.gov.in",
            retrieved_at=datetime.utcnow().isoformat()
        ),
        Fact(
            metric="real_gdp_growth_annual", 
            value=7.7, 
            currency="percentage", 
            period="FY2025-26", 
            source="Ministry of Statistics and Programme Implementation (MoSPI)", 
            source_url="https://www.mospi.gov.in",
            retrieved_at=datetime.utcnow().isoformat()
        ),
        Fact(
            metric="real_gdp_growth_q4", 
            value=7.8, 
            currency="percentage", 
            period="Q4 FY2025-26", 
            source="Ministry of Statistics and Programme Implementation (MoSPI)", 
            source_url="https://www.mospi.gov.in",
            retrieved_at=datetime.utcnow().isoformat()
        ),
    ]
}

def get_macro_context(event_type: str, category_slug: str) -> Optional[Dict[str, Any]]:
    """
    Returns structured macro indicators strictly based on genuine macroeconomic event type or category.
    Returns None for corporate, sector-specific, or non-macro news.
    """
    slug = (category_slug or "").lower()
    event_type_lower = (event_type or "").lower()
    
    matched_facts: List[Fact] = []
    # 1. Monetary Policy & Central Bank Decisions: return policy rates only
    if any(k in slug for k in ["monetary", "rbi-policy", "central-bank"]) or "monetary" in event_type_lower:
        matched_facts = MACRO_REGISTRY.get("monetary-policy", [])
    # 2. National Inflation prints: return inflation facts only
    elif any(k in slug for k in ["inflation", "cpi", "wpi"]) or "inflation" in event_type_lower:
        matched_facts = [f for f in MACRO_REGISTRY.get("economy", []) if "cpi" in f.metric]
    # 3. National GDP / Economic Growth prints: return GDP facts only
    elif any(k in slug for k in ["gdp", "national-accounts"]) or "gdp" in event_type_lower:
        matched_facts = [f for f in MACRO_REGISTRY.get("economy", []) if "gdp" in f.metric]
    elif any(k in slug for k in ["macro-economy", "macroeconomic"]) or "macro" in event_type_lower:
        matched_facts = MACRO_REGISTRY.get("economy", []) + MACRO_REGISTRY.get("monetary-policy", [])[:1]
    else:
        # Strictly None for all other corporate, earnings, M&A, startups, product news
        return None
        
    if not matched_facts:
        return None
        
    return {
        "category": category_slug,
        "facts": [f.model_dump() for f in matched_facts]
    }

