from typing import Set, Optional
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from backend.app.config import settings
from backend.app.db.models import Article, Event, ArticleEntity
from backend.app.services.vector_db import search_similar_articles
from backend.app.services.deduplicator import get_article_categories

def get_article_companies(db: Session, article_id: int) -> Set[int]:
    """
    Helper to retrieve the set of company IDs linked to an article.
    """
    entities = db.query(ArticleEntity).filter_by(article_id=article_id).all()
    return {ent.company_id for ent in entities}

def cluster_article_event(db: Session, article: Article, embedding: Optional[list[float]] = None) -> int:
    """
    Groups the article into an existing Event, or creates a new Event.
    Applies exact title matching and vector similarity combined with temporal, entity, and category constraints.
    """
    # 0. Check for existing active event with exact or normalized title within temporal window
    if article.title:
        norm_title = article.title.strip().lower()
        max_days = timedelta(days=settings.EVENT_TEMPORAL_WINDOW_DAYS)
        art_date = article.published_at.date() if article.published_at else datetime.utcnow().date()
        
        existing_events = db.query(Event).filter(
            Event.status == "active",
            Event.region == article.region
        ).all()
        for ev in existing_events:
            if ev.title and ev.title.strip().lower() == norm_title:
                time_diff = abs(ev.event_date - art_date) if ev.event_date else timedelta(days=0)
                if time_diff <= max_days:
                    article.event_id = ev.id
                    ev.source_count = (ev.source_count or 1) + 1
                    ev.latest_update_at = datetime.utcnow()
                    db.commit()
                    print(f"Article {article.id} matched existing Event {ev.id} by exact title within window")
                    return ev.id

    # 1. Query Qdrant for semantic candidates
    candidates = []
    if embedding:
        candidates = search_similar_articles(
            vector=embedding,
            limit=5,
            score_threshold=settings.EVENT_SIMILARITY_THRESHOLD,
            region=article.region
        )
    
    article_companies = get_article_companies(db, article.id)
    article_categories = get_article_categories(db, article.id)
    matched_event_id = None
    
    for candidate_point in candidates:
        candidate_id = candidate_point.id
        candidate_article = db.query(Article).filter_by(id=candidate_id).first()
        if not candidate_article:
            continue
            
        if candidate_article.id == article.id:
            continue
            
        # Temporal proximity validation (e.g. within 3 days)
        time_diff = abs(candidate_article.published_at - article.published_at)
        max_diff = timedelta(days=settings.EVENT_TEMPORAL_WINDOW_DAYS)
        if time_diff > max_diff:
            continue
            
        # Company/Entity validation
        candidate_companies = get_article_companies(db, candidate_article.id)
        if article_companies or candidate_companies:
            # If corporate entity is involved, we require company overlap
            overlap = article_companies.intersection(candidate_companies)
            if not overlap:
                continue
                
        # Category & Subgenre validation: if both have categories, they must overlap
        candidate_categories = get_article_categories(db, candidate_article.id)
        if article_categories and candidate_categories:
            overlap = article_categories.intersection(candidate_categories)
            if not overlap:
                continue  # Different categories (e.g. IPO vs Dividend details)

        # Sub-topic divergence guard: prevent merging conflicting event types (e.g. Earnings vs Debt vs Enforcement)
        art_type_1 = (article.article_type or "").lower().strip()
        art_type_2 = (candidate_article.article_type or "").lower().strip()
        if art_type_1 and art_type_2 and art_type_1 != "general" and art_type_2 != "general" and art_type_1 != art_type_2:
            continue

        title_1 = (article.title or "").lower()
        title_2 = (candidate_article.title or "").lower()
        is_earnings_1 = any(k in title_1 for k in ["q1", "q2", "q3", "q4", "earnings", "net profit", "quarterly result"])
        is_earnings_2 = any(k in title_2 for k in ["q1", "q2", "q3", "q4", "earnings", "net profit", "quarterly result"])
        is_debt_1 = any(k in title_1 for k in ["bond", "ncd", "commercial paper", "tier-2", "debt issuance"])
        is_debt_2 = any(k in title_2 for k in ["bond", "ncd", "commercial paper", "tier-2", "debt issuance"])
        is_legal_1 = any(k in title_1 for k in ["sebi", "raid", "ed probe", "nclt", "cbi", "fraud", "penalty"])
        is_legal_2 = any(k in title_2 for k in ["sebi", "raid", "ed probe", "nclt", "cbi", "fraud", "penalty"])

        # If one is earnings and the other is debt/legal, reject cluster match
        if (is_earnings_1 != is_earnings_2 and (is_debt_1 or is_debt_2 or is_legal_1 or is_legal_2)):
            continue
        if (is_debt_1 != is_debt_2 and (is_legal_1 or is_legal_2)):
            continue
                
        # Match confirmed! Re-use the existing Event ID or create one if the match is unassigned
        if candidate_article.event_id:
            matched_event_id = candidate_article.event_id
            break
        else:
            # Create a shared event for both candidate and current article (Today-first anchor)
            primary_art = article if (article.published_at and candidate_article.published_at and article.published_at >= candidate_article.published_at) else candidate_article
            ev_time = primary_art.published_at or datetime.utcnow()
            new_event = Event(
                event_type="General",
                title=(primary_art.title or "Untitled Event").strip()[:250],
                event_date=ev_time.date(),
                region=primary_art.region or "IN",
                country=primary_art.country or "IN",
                status="active",
                event_time=ev_time,
                latest_update_at=max(article.published_at or datetime.utcnow(), candidate_article.published_at or datetime.utcnow()),
                importance_score=50.0,
                source_count=2
            )
            db.add(new_event)
            db.commit()
            
            candidate_article.event_id = new_event.id
            matched_event_id = new_event.id
            break

    if matched_event_id:
        article.event_id = matched_event_id
        db.commit()

        # Anchor Promotion & Timestamp Refresh
        ev = db.query(Event).filter_by(id=matched_event_id).first()
        if ev:
            ev.latest_update_at = max(ev.latest_update_at or datetime.min, article.published_at or datetime.utcnow())
            ev.source_count = (ev.source_count or 1) + 1

            # If today's article is fresher, promote its date, time, and headline
            is_newer = (article.published_at and (not ev.event_time or article.published_at >= ev.event_time))
            if is_newer:
                ev.event_date = article.published_at.date()
                ev.event_time = article.published_at
                if article.title:
                    ev.title = article.title

            db.commit()
            print(f"Article {article.id} associated with Event {matched_event_id} (Refreshed headline: '{ev.title[:50]}...', latest_update_at: {ev.latest_update_at})")
        else:
            print(f"Article {article.id} associated with existing Event {matched_event_id}")
    else:
        # Create a new Event
        primary_company_id = list(article_companies)[0] if article_companies else None
        
        event_time = article.published_at or datetime.utcnow()
        event_date = event_time.date()
        event_title = (article.title or "Untitled Event").strip()[:250]

        new_event = Event(
            event_type="General",
            title=event_title,
            company_id=primary_company_id,
            event_date=event_date,
            region=article.region or "IN",
            country=article.country or "IN",
            status="active",
            event_time=event_time,
            latest_update_at=event_time,
            importance_score=50.0,
            source_count=1
        )
        db.add(new_event)
        db.commit()
        
        article.event_id = new_event.id
        db.commit()
        matched_event_id = new_event.id
        print(f"Created new Event {matched_event_id} for Article {article.id}")
        
    return matched_event_id
