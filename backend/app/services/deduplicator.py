from typing import Optional, Tuple, Set
from datetime import datetime, timedelta
from sqlalchemy.orm import Session
from backend.app.config import settings
from backend.app.db.models import Article

def get_article_categories(db: Session, article_id: int) -> Set[int]:
    """
    Helper to retrieve category IDs associated with an article.
    """
    article = db.query(Article).filter_by(id=article_id).first()
    if not article:
        return set()
    return {c.id for c in article.categories}

def check_semantic_duplicate(db: Session, article: Article, embedding: list[float]) -> Tuple[bool, Optional[Article]]:
    """
    Checks Qdrant for semantic duplicates within the configured temporal window.
    If a duplicate is found, updates the article record in DB and returns (True, original_article).
    """
    from backend.app.services.vector_db import search_similar_articles
    
    # Query Qdrant for candidates matching duplicate threshold
    candidates = search_similar_articles(
        vector=embedding,
        limit=5,
        score_threshold=settings.SEMANTIC_DUPLICATE_THRESHOLD,
        region=article.region
    )
    
    if not candidates:
        return False, None
        
    article_categories = get_article_categories(db, article.id)
    
    for candidate_point in candidates:
        candidate_id = candidate_point.id
        
        # Load from Postgres
        original_article = db.query(Article).filter_by(id=candidate_id).first()
        if not original_article:
            continue
            
        # Do not compare the article with itself
        if original_article.id == article.id:
            continue
            
        # Temporal proximity check (must be within the configured window)
        time_diff = abs(original_article.published_at - article.published_at)
        max_diff = timedelta(days=settings.EVENT_TEMPORAL_WINDOW_DAYS)
        if time_diff > max_diff:
            continue
            
        # Category alignment check (if both have categories assigned, they must overlap)
        candidate_categories = get_article_categories(db, original_article.id)
        if article_categories and candidate_categories:
            overlap = article_categories.intersection(candidate_categories)
            if not overlap:
                continue  # Different category tracks, not duplicates
            
        # Match! Mark as duplicate and record canonical reference
        article.status = "duplicate"
        article.canonical_article_id = original_article.id
        db.commit()
        print(f"Article {article.id} ('{article.title}') flagged as semantic duplicate of {original_article.id} (Score: {candidate_point.score:.4f})")
        return True, original_article
            
    return False, None
