from datetime import datetime
from sqlalchemy.orm import Session
from backend.app.db.models import Source, Article, Company, SourceFetchLog
from backend.app.sources.registry import get_connector
from backend.app.services.embedding import get_embedding, generate_embedding_text
from backend.app.services.vector_db import upsert_article_vector
from backend.app.services.deduplicator import check_semantic_duplicate
from backend.app.services.classifier import run_article_classification
from backend.app.services.event_clusterer import cluster_article_event
from backend.app.services.ranker import recalculate_event_rankings

pipeline_tracker = {
    "is_running": False,
    "stage": "idle",
    "stage_message": "Pipeline idle",
    "articles_found": 0,
    "articles_processed": 0,
    "started_at": None,
    "completed_at": None,
    "error": None
}

def get_pipeline_status() -> dict:
    """Returns the current execution state of the ingestion pipeline."""
    return dict(pipeline_tracker)

def run_collector_pipeline(db: Session) -> dict:
    """
    Executes the ingestion pipeline for all active sources, stores 
    new unique articles in the database, and processes them semantically.
    """
    # 1. Fetch all active sources
    active_sources = db.query(Source).filter_by(is_active=True).all()
    
    pipeline_tracker["is_running"] = True
    pipeline_tracker["stage"] = "fetching_sources"
    pipeline_tracker["stage_message"] = f"Fetching live feeds from {len(active_sources)} sources..."
    pipeline_tracker["articles_found"] = 0
    pipeline_tracker["articles_processed"] = 0
    pipeline_tracker["started_at"] = datetime.utcnow().isoformat()
    pipeline_tracker["completed_at"] = None
    pipeline_tracker["error"] = None

    # 2. Fetch all companies to pass to SEC connector
    companies = db.query(Company).all()
    target_companies = [
        {
            "ticker": c.ticker,
            "name": c.name,
            "sec_cik": c.sec_cik
        }
        for c in companies if c.sec_cik
    ]
    
    pipeline_results = {}
    newly_added_articles = []
    print(f"Starting collection pipeline for {len(active_sources)} sources...")
    
    for source in active_sources:
        started_at = datetime.utcnow()
        articles_added = 0
        error_message = None
        status = "success"
        
        print(f"Running collector for source: {source.name}...")
        
        try:
            connector = get_connector(
                source_id=source.id,
                name=source.name,
                url=source.base_url,
                feed_url=source.feed_url,
                connector_type=source.connector_type,
                source_type=source.source_type,
                country=source.country,
                region=source.region,
                language=source.language,
                target_companies=target_companies
            )
            
            standardized_articles = connector.fetch()
            
            for std_art in standardized_articles:
                # Stage 1: Exact Hash Deduplication
                existing = db.query(Article).filter_by(content_hash=std_art.content_hash).first()
                if existing:
                    continue
                
                db_article = Article(
                    source_id=std_art.source_id,
                    title=std_art.title,
                    description=std_art.description,
                    content=std_art.content,
                    url=str(std_art.url),
                    content_hash=std_art.content_hash,
                    published_at=std_art.published_at,
                    country=std_art.country,
                    region=std_art.region,
                    language=std_art.language,
                    external_id=std_art.external_id,
                    company_name=std_art.company_name,
                    ticker=std_art.ticker,
                    document_type=std_art.document_type,
                    article_type=std_art.article_type,
                    attachment_url=str(std_art.attachment_url) if std_art.attachment_url else None,
                    status="collected"
                )
                db.add(db_article)
                db.flush()  # Flushes to DB to generate the ID
                
                newly_added_articles.append(db_article)
                articles_added += 1
            
            source.last_success_at = datetime.utcnow()
            source.last_error = None
            db.commit()
            pipeline_tracker["articles_found"] += articles_added
            print(f"Processed {source.name}. Added {articles_added} new articles.")
            
        except Exception as e:
            db.rollback()
            status = "failed"
            error_message = str(e)
            print(f"Error executing collector for {source.name}: {e}")
            source.last_failure_at = datetime.utcnow()
            source.last_error = error_message
            db.commit()
            
        # Log health
        completed_at = datetime.utcnow()
        source.last_checked_at = completed_at
        
        # Only write to fetch audit logs if an error occurred or new articles were found
        if status == "failed" or articles_added > 0:
            log_entry = SourceFetchLog(
                source_id=source.id,
                started_at=started_at,
                completed_at=completed_at,
                status=status,
                articles_found=articles_added,
                error_message=error_message
            )
            db.add(log_entry)
            
        db.commit()
        
        pipeline_results[source.name] = {
            "status": status,
            "added": articles_added,
            "error": error_message
        }
        
    # Stage 2: Classification and Semantic Processing
    pending_articles = db.query(Article).filter(Article.status.in_(["collected", "ai_processing_pending", "pending_semantic"])).all()
    pipeline_tracker["stage"] = "classification_and_embeddings"
    pipeline_tracker["stage_message"] = f"Classifying and embedding {len(pending_articles)} articles with Gemini..."
    print(f"\nRunning classification and semantic processing for {len(pending_articles)} articles...")
    consecutive_ai_failures = 0
    for article in pending_articles:
        try:
            # 1. AI Classification (skip if already pending_semantic)
            if article.status in ("collected", "ai_processing_pending"):
                is_classified = run_article_classification(db, article)
                if not is_classified:
                    consecutive_ai_failures += 1
                    print(f"Warning: Classification failed for article {article.id}. Set status to 'ai_processing_pending'.")
                    if consecutive_ai_failures >= 3:
                        print("\n[Circuit Breaker] Multiple AI classification calls failed (quota exhausted or rate limited).")
                        print("Pausing AI processing. Remaining articles remain safely in 'ai_processing_pending' status until quota resets or paid key is activated.\n")
                        break
                    continue
                else:
                    consecutive_ai_failures = 0
                
            # 2. Embedding Generation
            text_to_embed = generate_embedding_text(
                title=article.title,
                description=article.description,
                source_name=article.source.name if article.source else "Unknown"
            )
            embedding = get_embedding(text_to_embed)
            
            if embedding is None:
                # Fail gracefully: Mark as pending_semantic
                article.status = "pending_semantic"
                db.commit()
                print(f"Warning: Embedding failed for article {article.id}. Set status to 'pending_semantic'.")
                continue
                
            # 3. Semantic Duplicate Check
            is_dup, original = check_semantic_duplicate(db, article, embedding)
            if is_dup:
                continue
                
            # 4. Event Clustering (using validated AI tags)
            event_id = cluster_article_event(db, article, embedding)
            
            # 5. Index in Qdrant
            payload = {
                "article_id": article.id,
                "event_id": event_id,
                "source_id": article.source_id,
                "region": article.region,
                "published_at": article.published_at.isoformat(),
                "status": "processed"
            }
            upsert_article_vector(article.id, embedding, payload)
            
            # Update article status to processed
            article.status = "processed"
            db.commit()
            pipeline_tracker["articles_processed"] += 1
            
        except Exception as se:
            db.rollback()
            print(f"Error semantically processing article {article.id}: {se}")
            article.status = "pending_semantic"
            db.commit()
            
    # 6. Event Re-Ranking
    pipeline_tracker["stage"] = "clustering_and_ranking"
    pipeline_tracker["stage_message"] = "Clustering events and recalculating importance rankings..."
    try:
        recalculate_event_rankings(db)
    except Exception as re:
        print(f"Error recalculating rankings: {re}")
            
    pipeline_tracker["is_running"] = False
    pipeline_tracker["stage"] = "completed"
    pipeline_tracker["stage_message"] = f"News ingestion sync complete. Processed {pipeline_tracker['articles_processed']} articles."
    pipeline_tracker["completed_at"] = datetime.utcnow().isoformat()
    return pipeline_results
