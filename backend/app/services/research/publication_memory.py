from typing import Dict, Any, List
from datetime import datetime
from sqlalchemy.orm import Session
import sqlalchemy as sa

from backend.app.db.models import Event, PublishedArticle

def search_previous_publications(db: Session, event_id: int) -> Dict[str, Any]:
    """
    Previous Publication Researcher Node:
    Looks up previously published articles/blogs linked to the event, company, or category.
    This provides editorial memory to avoid repeating background facts.
    Does not use an LLM (deterministic).
    """
    try:
        event = db.query(Event).filter_by(id=event_id).first()
        if not event:
            return {
                "status": "unavailable",
                "source": "PostgreSQL/PublishedArticles",
                "reason": f"Event {event_id} not found",
                "data_freshness": "stale",
                "data": []
            }

        articles = []
        if event.company_id:
            articles = db.query(PublishedArticle).filter(
                PublishedArticle.company_id == event.company_id
            ).order_by(PublishedArticle.created_at.desc()).limit(5).all()

        if not articles and event.title:
            # Extract key topic words (length > 3, excluding common stop words)
            stop_words = {"what", "when", "where", "about", "with", "from", "after", "into", "their", "under", "over", "this", "that", "these", "those", "have", "been", "will", "amid", "says", "more"}
            words = [w.strip(":,.'\"-?()[]{}").lower() for w in event.title.split() if len(w.strip(":,.'\"-?()[]{}")) > 3]
            keywords = [w for w in words if w not in stop_words][:4]

            if keywords:
                conditions = [PublishedArticle.title.ilike(f"%{kw}%") for kw in keywords]
                articles = db.query(PublishedArticle).filter(
                    sa.or_(*conditions)
                ).order_by(PublishedArticle.created_at.desc()).limit(5).all()

        formatted_articles = []
        for art in articles:
            formatted_articles.append({
                "id": art.id,
                "title": art.title,
                "slug": art.slug,
                "summary": art.summary,
                "status": art.status,
                "published_at": art.published_at.isoformat() if art.published_at else None
            })

        return {
            "status": "success",
            "source": "PostgreSQL/PublishedArticles",
            "reason": None if formatted_articles else "No previous coverage found for this specific topic",
            "data_freshness": "fresh",
            "data": formatted_articles
        }

    except Exception as e:
        return {
            "status": "unavailable",
            "source": "PostgreSQL/PublishedArticles",
            "reason": str(e),
            "data_freshness": "stale",
            "data": []
        }
