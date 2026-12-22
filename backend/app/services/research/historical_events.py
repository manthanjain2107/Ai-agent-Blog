from typing import Optional, List, Dict, Any
from sqlalchemy.orm import Session
from backend.app.db.models import Event, Article, PublishedArticle, Company, ArticleEntity, Category
from backend.app.services.vector_db import client as qdrant_client, search_similar_articles
from backend.app.config import settings

def get_event_primary_article(db: Session, event_id: int) -> Optional[Article]:
    """
    Determines the primary article representing the event (highest market impact).
    """
    articles = db.query(Article).filter_by(event_id=event_id).all()
    non_dups = [a for a in articles if a.status != "duplicate"]
    if non_dups:
        return max(non_dups, key=lambda a: a.market_impact_score or 0.0)
    elif articles:
        return articles[0]
    return None

def get_comparable_events(db: Session, event: Event, primary_article: Article) -> List[Dict[str, Any]]:
    """
    Queries Qdrant to find semantically similar articles and maps them back
    to their parent Events in Postgres.
    """
    collection_name = settings.QDRANT_COLLECTION
    try:
        if not qdrant_client:
            return []
        # Retrieve primary article's vector from Qdrant
        points = qdrant_client.retrieve(
            collection_name=collection_name,
            ids=[primary_article.id],
            with_vectors=True
        )
        if not points or not points[0].vector:
            return []
            
        vector = points[0].vector
        matches = search_similar_articles(
            vector=vector,
            limit=5,
            score_threshold=settings.EVENT_SIMILARITY_THRESHOLD,
            region=event.region
        )
        
        comparable = []
        seen_event_ids = {event.id}
        for point in matches:
            cand_art = db.query(Article).filter_by(id=point.id).first()
            if cand_art and cand_art.event_id and cand_art.event_id not in seen_event_ids:
                cand_event = cand_art.event
                if cand_event:
                    comparable.append({
                        "event_id": cand_event.id,
                        "title": cand_event.title,
                        "similarity_score": round(point.score, 3),
                        "event_date": cand_event.event_date.isoformat()
                    })
                    seen_event_ids.add(cand_event.id)
        return comparable
    except Exception as e:
        print(f"Error querying comparable events in research: {e}")
        return []

def get_previous_publications(db: Session, event: Event) -> List[Dict[str, Any]]:
    """
    Queries the published_articles memory table to see what our system has
    previously written about this company or category.
    """
    query = db.query(PublishedArticle)
    
    if event.company_id:
        query = query.filter(PublishedArticle.company_id == event.company_id)
    else:
        primary_art = get_event_primary_article(db, event.id)
        if primary_art and primary_art.categories:
            cat_ids = [c.id for c in primary_art.categories]
            query = query.filter(PublishedArticle.category_id.in_(cat_ids))
            
    pubs = query.order_by(PublishedArticle.created_at.desc()).limit(5).all()
    
    return [
        {
            "id": p.id,
            "title": p.title,
            "summary": p.summary,
            "status": p.status,
            "created_at": p.created_at.isoformat()
        }
        for p in pubs
    ]

def get_historical_articles(db: Session, event: Event) -> List[Dict[str, Any]]:
    """
    Queries Postgres for past articles linked to the same company or category.
    """
    query = db.query(Article).filter(Article.event_id != event.id, Article.status == "processed")
    if event.company_id:
        query = query.join(ArticleEntity).filter(ArticleEntity.company_id == event.company_id)
    else:
        # Match categories
        primary_art = get_event_primary_article(db, event.id)
        if primary_art and primary_art.categories:
            cat_ids = [c.id for c in primary_art.categories]
            query = query.join(Article.categories).filter(Category.id.in_(cat_ids))
            
    articles = query.order_by(Article.published_at.desc()).limit(5).all()
    return [
        {
            "id": a.id,
            "title": a.title,
            "url": a.url,
            "source_name": a.source.name if a.source else "Unknown",
            "published_at": a.published_at.isoformat()
        }
        for a in articles
    ]
