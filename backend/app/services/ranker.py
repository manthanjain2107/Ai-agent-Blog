from datetime import datetime
from sqlalchemy.orm import Session
from backend.app.config import settings
from backend.app.db.models import Event, Article, Source, Company

import re

# Configure weights
WEIGHTS = {
    "recency": 0.20,
    "market_impact": 0.20,
    "source_reliability": 0.15,
    "cross_source": 0.15,
    "company_importance": 0.10,
    "novelty": 0.10,
    "category_relevance": 0.10
}

def calculate_event_score(
    db: Session, 
    event: Event, 
    articles: list[Article]
) -> float:
    """
    Calculates the final importance score (0.0 to 100.0) for an Event.
    Includes:
    1. 7-factor weighted algorithm
    2. Official Source Trampoline (statutory regulatory dispatches get 100% trust & cross-source pass)
    3. Breaking News Velocity Boost (+15 pts for stories < 90 mins old)
    4. Deterministic Fast-Track Overrides for critical financial events (rates, enforcement, mega-deals)
    """
    if not articles:
        return 0.0
        
    now = datetime.utcnow()
    
    # Check if primary official regulatory source is present
    is_official_source = any(
        (a.source and (a.source.source_type == "official" or a.source.connector_type in ("sec_edgar", "rbi_official", "sebi_official")))
        for a in articles
    )
    
    # 1. Recency Score (20%) - Linear decay over 3 days (72 hours)
    latest_art_time = max((a.published_at for a in articles if a.published_at), default=now)
    hours_diff = max(0.0, (now - latest_art_time).total_seconds() / 3600.0)
    recency_score = max(0.0, 100.0 * (1.0 - (hours_diff / 72.0)))
    
    # 2. Market Impact (20%)
    valid_impacts = [a.market_impact_score for a in articles if a.market_impact_score is not None]
    avg_impact = sum(valid_impacts) / len(valid_impacts) if valid_impacts else 0.5
    market_impact_score = avg_impact * 100.0
    
    # 3. Source Reliability (15%) - Official sources guaranteed 100
    source_trusts = [a.source.trust_score for a in articles if a.source is not None]
    if is_official_source:
        source_reliability_score = 100.0
    else:
        max_trust = max(source_trusts) if source_trusts else 0.8
        source_reliability_score = max_trust * 100.0
    
    # 4. Cross-Source Confirmation (15%)
    unique_sources = {a.source_id for a in articles if a.source_id}
    unique_source_count = len(unique_sources)
    if is_official_source:
        # Statutory authority announcements don't need 4 bloggers to be credible
        cross_source_score = 90.0 if unique_source_count <= 1 else 100.0
    elif unique_source_count == 1:
        cross_source_score = 50.0
    elif unique_source_count == 2:
        cross_source_score = 75.0
    elif unique_source_count == 3:
        cross_source_score = 90.0
    else:
        cross_source_score = 100.0
        
    # 5. Company Importance (10%)
    company_score = 50.0
    if event.company:
        if event.company.tier == "large_cap":
            company_score = 100.0
        elif event.company.tier == "mid_cap":
            company_score = 50.0
        elif event.company.tier == "small_cap":
            company_score = 20.0
                
    # 6. Novelty (10%)
    valid_novelty = [a.novelty_score for a in articles if a.novelty_score is not None]
    avg_novelty = sum(valid_novelty) / len(valid_novelty) if valid_novelty else 0.5
    novelty_score = avg_novelty * 100.0
    
    # 7. Category Relevance / Significance (10%)
    valid_sig = [a.significance_score for a in articles if a.significance_score is not None]
    avg_sig = sum(valid_sig) / len(valid_sig) if valid_sig else 0.5
    category_relevance_score = avg_sig * 100.0
    
    # Weighted Sum
    weighted_score = (
        WEIGHTS["recency"] * recency_score +
        WEIGHTS["market_impact"] * market_impact_score +
        WEIGHTS["source_reliability"] * source_reliability_score +
        WEIGHTS["cross_source"] * cross_source_score +
        WEIGHTS["company_importance"] * company_score +
        WEIGHTS["novelty"] * novelty_score +
        WEIGHTS["category_relevance"] * category_relevance_score
    )
    
    # 8. Primary Source Boost (official regulator boosts by 5 points)
    if is_official_source:
        weighted_score += 5.0

    # 9. Breaking News Velocity Boost (+15 pts for scoops < 90 mins old to avoid single-source penalty)
    if hours_diff <= 1.5:
        weighted_score += 15.0

    # 10. Deterministic Fast-Track Floor (Zero False Negatives on Critical Financial Events)
    combined_text = f"{event.title or ''} " + " ".join([f"{a.title or ''} {a.description or ''}" for a in articles])
    combined_lower = combined_text.lower()

    floor_score = 0.0
    if is_official_source:
        floor_score = max(floor_score, 88.0)

    # A. Central Bank, Monetary Policy, Interest Rates -> Floor 95 (CRITICAL)
    if re.search(r'\b(?:repo\s+rate|rate\s+(?:hike|cut|decision)|fomc|rbi\s+mpc|mpc\s+meeting|cash\s+reserve\s+ratio|crr|reverse\s+repo)\b', combined_lower):
        floor_score = max(floor_score, 95.0)

    # B. Regulatory Enforcement, Raids, Legal Halts -> Floor 92 (CRITICAL)
    if re.search(r'\b(?:sebi\s+(?:ban|order|penalty|probe|bars)|ed\s+(?:raid|probe|attaches)|cbi\s+probe|insider\s+trading|nclt|ibc\s+insolvency|defaulted\s+on|forensic\s+audit)\b', combined_lower):
        floor_score = max(floor_score, 92.0)

    # C. Mega Deals, Sovereign Treaties, Significant Debt Issuances -> Floor 90 (CRITICAL)
    if re.search(r'\b(?:tax\s+treaty|dtaa\s+amendment|cbdt\s+notification|customs\s+tariff|mega\s+ipo|tier-2\s+bonds?|ncd\s+issuance)\b', combined_lower):
        floor_score = max(floor_score, 90.0)
    if re.search(r'(?:(?:₹|rs\.?|inr)\s*(?:[1-9]\d{3,}|[1-9]\d*,\d{3,})\s*(?:crore|cr)|\$\s*(?:[1-9]\d*|0\.[5-9]\d*)\s*(?:billion|bn))', combined_lower):
        floor_score = max(floor_score, 90.0)

    final_score = max(weighted_score, floor_score)
    return min(100.0, final_score)

from sqlalchemy.orm import joinedload

def recalculate_event_rankings(db: Session):
    """
    Recalculates scores and update metrics for all active events in the database efficiently.
    """
    active_events = (
        db.query(Event)
        .options(
            joinedload(Event.company),
            joinedload(Event.articles).joinedload(Article.source)
        )
        .filter_by(status="active")
        .all()
    )
    print(f"Recalculating rankings for {len(active_events)} active events...")
    
    for event in active_events:
        articles = event.articles
        if not articles:
            event.importance_score = 0.0
            continue
            
        latest_art_time = max((a.published_at for a in articles if a.published_at), default=datetime.utcnow())
        unique_sources = {a.source_id for a in articles if a.source_id}
        
        # Check if primary source is available
        is_primary_avail = any(
            (a.source.source_type == "official" or a.source.connector_type in ("sec_edgar", "rbi_official", "sebi_official"))
            for a in articles if a.source is not None
        )
        
        # Calculate score
        score = calculate_event_score(db, event, articles)
        
        # Save metrics
        event.latest_update_at = latest_art_time
        event.source_count = len(articles)
        event.unique_source_count = len(unique_sources)
        event.primary_source_available = is_primary_avail
        event.importance_score = score
        
    db.commit()
    print("Rankings recalculation completed.")
