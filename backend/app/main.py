import os
import re
# FinTrade AI Main Application
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from fastapi import FastAPI, Depends, Query, HTTPException, BackgroundTasks, File, UploadFile
from fastapi.responses import FileResponse
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
import sqlalchemy as sa
from sqlalchemy.orm import Session
from apscheduler.schedulers.background import BackgroundScheduler

from backend.app.config import settings
from backend.app.db.session import get_db, SessionLocal
from backend.app.db.models import Source, Event, Article, Category, Company, AdminUser, PublishedArticle, ArticleVersion, PublicationSource
from backend.app.services.embedding import get_embedding
from backend.app.services.vector_db import search_similar_articles
from backend.app.services.blog_generator import _strip_raw_json_blocks, regenerate_event_blog

class AdminFeedbackPayload(BaseModel):
    admin_feedback: Optional[str] = None

class RegenImagePayload(BaseModel):
    custom_subject: Optional[str] = None
    custom_image_url: Optional[str] = None

class BlogUpdatePayload(BaseModel):
    title: Optional[str] = None
    summary: Optional[str] = None
    content: Optional[str] = None

app = FastAPI(title="FinTrade AI News API", version="0.1")

@app.get("/api/news/sources")
def get_sources(db: Session = Depends(get_db)):
    sources = db.query(Source).filter_by(is_active=True).all()
    return [{"id": s.id, "name": s.name, "source_type": s.source_type} for s in sources]

@app.get("/api/news/search")
def search_news(
    q: str = Query(None),
    date: str = Query(None),
    from_date: str = Query(None),
    to_date: str = Query(None),
    category: str = Query(None),
    region: str = Query(None),
    company: str = Query(None),
    event_type: str = Query(None),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db)
):
    query = db.query(Article)
    
    if q:
        query = query.filter(
            sa.or_(
                Article.title.ilike(f"%{q}%"),
                Article.description.ilike(f"%{q}%"),
                Article.content.ilike(f"%{q}%")
            )
        )
        
    if date:
        try:
            target_date = datetime.strptime(date, "%Y-%m-%d").date()
            query = query.filter(sa.func.date(Article.published_at) == target_date)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")
            
    if from_date:
        try:
            start_dt = datetime.strptime(from_date, "%Y-%m-%d")
            query = query.filter(Article.published_at >= start_dt)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid from_date format. Use YYYY-MM-DD.")
            
    if to_date:
        try:
            end_dt = datetime.strptime(to_date, "%Y-%m-%d") + timedelta(days=1)
            query = query.filter(Article.published_at < end_dt)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid to_date format. Use YYYY-MM-DD.")
            
    if category:
        query = query.join(Article.categories).filter(Category.slug == category)
        
    if region:
        query = query.filter(Article.region.ilike(region))
        
    if company:
        query = query.filter(
            sa.or_(
                Article.ticker.ilike(company),
                Article.company_name.ilike(f"%{company}%")
            )
        )
        
    if event_type:
        query = query.join(Event, Article.event_id == Event.id).filter(Event.event_type.ilike(event_type))
        
    articles = query.order_by(Article.published_at.desc()).limit(limit).all()
    
    return [
        {
            "id": art.id,
            "title": art.title,
            "description": art.description,
            "published_at": art.published_at.isoformat() if art.published_at else None,
            "url": art.url,
            "source_name": art.source.name if art.source else "Unknown",
            "ticker": art.ticker,
            "company_name": art.company_name,
            "document_type": art.document_type,
            "article_type": art.article_type,
            "region": art.region,
            "attachment_url": art.attachment_url
        } for art in articles
    ]

@app.get("/api/news/semantic-search")
def semantic_search_news(
    query: str = Query(..., description="Semantic query text"),
    limit: int = Query(10, ge=1, le=50),
    db: Session = Depends(get_db)
):
    emb = get_embedding(query)
    if not emb:
        raise HTTPException(status_code=500, detail="Failed to generate query embedding.")
        
    results = search_similar_articles(emb, limit=limit)
    
    response_list = []
    for r in results:
        art = db.query(Article).filter_by(id=r.id).first()
        if art:
            response_list.append({
                "id": art.id,
                "title": art.title,
                "description": art.description,
                "published_at": art.published_at.isoformat() if art.published_at else None,
                "url": art.url,
                "source_name": art.source.name if art.source else "Unknown",
                "similarity_score": r.score,
                "ticker": art.ticker,
                "company_name": art.company_name,
                "document_type": art.document_type,
                "article_type": art.article_type
            })
    return response_list

@app.get("/api/news/top")
def get_top_news(
    category: str = None,
    region: str = None,
    source_id: int = None,
    limit: int = 20,
    period: str = "today",
    db: Session = Depends(get_db)
):
    query = db.query(Event).filter(Event.status == "active")
    
    # Track joins to prevent duplicate table mappings in SQLAlchemy
    joined_article = False
    
    # Filter by category slug
    if category:
        query = query.join(Article).join(Article.categories).filter(Category.slug == category)
        joined_article = True
        
    # Filter by source_id
    if source_id:
        if not joined_article:
            query = query.join(Article)
        query = query.filter(Article.source_id == source_id)
        
    # Filter by region
    if region:
        query = query.filter(Event.region.ilike(region))
        
    # Apply temporal period filter
    now = datetime.utcnow()
    today_date = now.date()
    if period == "today":
        cutoff = now - timedelta(days=1)
        query = query.filter((Event.latest_update_at >= cutoff) | (Event.event_date >= today_date))
    elif period == "week":
        cutoff = now - timedelta(days=7)
        query = query.filter(Event.latest_update_at >= cutoff)
    elif period == "month":
        cutoff = now - timedelta(days=30)
        query = query.filter(Event.latest_update_at >= cutoff)
        
    # Anti-repetition filter: Exclude events that already have an active/drafted/published blog
    covered_event_ids_subquery = (
        db.query(Article.event_id)
        .join(PublicationSource, PublicationSource.source_article_id == Article.id)
        .join(PublishedArticle, PublishedArticle.id == PublicationSource.publication_id)
        .filter(Article.event_id.isnot(None))
        .filter(PublishedArticle.status.in_(["draft", "pending_review", "under_review", "approved", "published"]))
    )
    query = query.filter(~Event.id.in_(covered_event_ids_subquery))

    # Order by importance score
    events = query.order_by(Event.importance_score.desc().nullslast()).limit(limit).all()

    # Graceful fallback: If fewer than 5 events returned for 'today' (e.g. after restarting project after a few days offline),
    # widen query to include most recent unwritten high-impact events so the admin dashboard is immediately populated
    if len(events) < 5 and period == "today" and not category and not region and not source_id:
        fallback_query = db.query(Event).filter(Event.status == "active")
        fallback_query = fallback_query.filter(~Event.id.in_(covered_event_ids_subquery))
        events = fallback_query.order_by(Event.importance_score.desc().nullslast(), Event.created_at.desc()).limit(limit).all()
    
    results = []
    for ev in events:
        # Load articles for that event
        ev_articles = db.query(Article).filter_by(event_id=ev.id).all()
        non_duplicates = [a for a in ev_articles if a.status != "duplicate"]
        
        # Primary article selection: pick highest market impact or significance
        primary_art = None
        if non_duplicates:
            primary_art = max(non_duplicates, key=lambda a: a.market_impact_score or 0.0)
        elif ev_articles:
            primary_art = ev_articles[0]
            
        # Build sources list
        sources_list = []
        for art in ev_articles:
            if art.source:
                sources_list.append({
                    "name": art.source.name,
                    "url": art.url,
                    "type": art.source.source_type,
                    "is_duplicate": art.status == "duplicate"
                })
                
        # Load company details if linked
        linked_company = None
        if ev.company_id:
            company = db.query(Company).filter_by(id=ev.company_id).first()
            if company:
                linked_company = {
                    "name": company.name,
                    "ticker": company.ticker,
                    "exchange": company.exchange,
                    "tier": company.tier
                }
                
        results.append({
            "event_id": ev.id,
            "title": ev.title,
            "event_type": ev.event_type,
            "region": ev.region or "IN",
            "event_date": ev.event_date.isoformat() if ev.event_date else None,
            "event_time": ev.event_time.isoformat() if ev.event_time else (ev.latest_update_at.isoformat() if ev.latest_update_at else None),
            "published_at": primary_art.published_at.isoformat() if (primary_art and primary_art.published_at) else None,
            "collected_at": primary_art.collected_at.isoformat() if (primary_art and primary_art.collected_at) else (ev.latest_update_at.isoformat() if ev.latest_update_at else None),
            "importance_score": round(ev.importance_score or 0.0, 1),
            "latest_update": ev.latest_update_at.isoformat() if ev.latest_update_at else None,
            "source_count": ev.source_count,
            "unique_source_count": ev.unique_source_count,
            "primary_source_available": ev.primary_source_available,
            "company": linked_company,
            "primary_article": {
                "title": primary_art.title,
                "description": primary_art.description,
                "url": primary_art.url,
                "published_at": primary_art.published_at.isoformat() if primary_art.published_at else None,
                "collected_at": primary_art.collected_at.isoformat() if primary_art.collected_at else None
            } if primary_art else None,
            "sources": sources_list
        })
        
    return results

def _execute_pipeline_task():
    db = SessionLocal()
    try:
        from backend.app.sources.orchestrator import run_collector_pipeline
        from backend.app.services.ranker import recalculate_event_rankings
        run_collector_pipeline(db)
        recalculate_event_rankings(db)
    except Exception as e:
        print(f"Background pipeline execution error: {e}")
    finally:
        db.close()

@app.api_route("/api/admin/pipeline/run", methods=["POST", "GET"])
@app.api_route("/api/admin/harvest", methods=["GET", "POST"])
def harvest_news_sources(background_tasks: BackgroundTasks, db: Session = Depends(get_db)):
    """
    Triggers the multi-source news collector pipeline in the background.
    """
    from backend.app.sources.orchestrator import get_pipeline_status
    current_status = get_pipeline_status()
    if current_status.get("is_running"):
        return {"status": "already_running", "message": "Pipeline is already executing in background."}
    
    background_tasks.add_task(_execute_pipeline_task)
    return {
        "status": "started",
        "message": "News ingestion sync has been triggered in the background."
    }

@app.get("/api/admin/pipeline/status")
def get_admin_pipeline_status():
    """
    Returns the real-time execution state of the news collector pipeline.
    """
    from backend.app.sources.orchestrator import get_pipeline_status
    return get_pipeline_status()

@app.get("/api/news/raw-today")
def get_raw_today_news(limit: int = 50, db: Session = Depends(get_db)):
    """
    Returns raw ingested articles from the last 48 hours for admin inspection,
    ordered by publication timestamp descending.
    """
    now = datetime.utcnow()
    cutoff = now - timedelta(hours=48)
    
    # Anti-repetition filter: Exclude raw articles that already contributed to an active/published blog
    covered_article_ids_subquery = (
        db.query(PublicationSource.source_article_id)
        .join(PublishedArticle, PublishedArticle.id == PublicationSource.publication_id)
        .filter(PublicationSource.source_article_id.isnot(None))
        .filter(PublishedArticle.status.in_(["draft", "pending_review", "under_review", "approved", "published"]))
    )
    
    articles = (
        db.query(Article)
        .filter(Article.published_at >= cutoff)
        .filter(~Article.id.in_(covered_article_ids_subquery))
        .order_by(Article.published_at.desc())
        .limit(limit)
        .all()
    )
    
    # Fallback to most recent articles if local development database has older sample dates
    if len(articles) < 5:
        articles = (
            db.query(Article)
            .filter(~Article.id.in_(covered_article_ids_subquery))
            .order_by(Article.published_at.desc().nullslast())
            .limit(limit)
            .all()
        )

    results = []
    for art in articles:
        score = (art.event.importance_score if (art.event and art.event.importance_score is not None) else 50.0)
        if score >= 85.0:
            tier = "CRITICAL"
        elif score >= 70.0:
            tier = "HIGH"
        elif score >= 50.0:
            tier = "MEDIUM"
        else:
            tier = "LOW"
            
        results.append({
            "id": art.id,
            "title": art.title,
            "description": art.description,
            "url": art.url,
            "published_at": art.published_at.isoformat() if art.published_at else None,
            "collected_at": art.collected_at.isoformat() if art.collected_at else None,
            "source_name": art.source.name if art.source else "Unknown",
            "source_type": art.source.source_type if art.source else "news",
            "importance_score": round(score, 1),
            "criticality_tier": tier,
            "market_impact_score": round((art.market_impact_score or 0.0) * 100, 1),
            "event_id": art.event_id,
            "status": art.status or "processed"
        })
    return results

from backend.app.services.event_clusterer import cluster_article_event
from backend.app.services.classifier import run_article_classification

@app.post("/api/news/articles/{article_id}/ensure-event")
def ensure_article_event(article_id: int, db: Session = Depends(get_db)):
    """
    Ensures that a raw article is linked to an Event. If unclustered, clusters/promotes
    it into an Event on-demand so that full research context and blog generation can run immediately.
    """
    article = db.query(Article).filter_by(id=article_id).first()
    if not article:
        raise HTTPException(status_code=404, detail="Article not found")
        
    if article.event_id:
        return {
            "event_id": article.event_id,
            "article_id": article.id,
            "title": article.title,
            "is_new": False
        }
        
    # Cluster or promote to Event immediately (< 10ms)
    try:
        event_id = cluster_article_event(db, article)
        article.status = "processed"
        db.commit()
        return {
            "event_id": event_id,
            "article_id": article.id,
            "title": article.title,
            "is_new": True
        }
    except Exception as ce:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Failed to cluster article: {str(ce)}")

@app.get("/api/news/top30")
def get_top_30_news(
    category: str = None,
    period: str = "today",
    db: Session = Depends(get_db)
):
    """
    Retrieves the Top 30 ranked events of the day scored by the 7-Factor Materiality Ranking Engine.
    """
    return get_top_news(category=category, limit=30, period=period, db=db)


from backend.app.services.research.researcher import build_research_packet

@app.get("/api/news/events/{event_id}/research")
def get_event_research(event_id: int, db: Session = Depends(get_db)):
    try:
        packet = build_research_packet(db, event_id)
        data = packet.model_dump()
        
        # Check if an existing published article / draft exists for this event
        existing_art = (
            db.query(PublishedArticle)
            .join(PublicationSource, PublicationSource.publication_id == PublishedArticle.id)
            .join(Article, Article.id == PublicationSource.source_article_id)
            .filter(Article.event_id == event_id)
            .order_by(PublishedArticle.created_at.desc())
            .first()
        )
        if existing_art:
            data["existing_draft"] = {
                "published_article_id": existing_art.id,
                "title": existing_art.title,
                "draft": existing_art.content,
                "quality_status": "passed" if existing_art.status == "draft" else existing_art.status,
                "status": existing_art.status
            }
        else:
            data["existing_draft"] = None
            
        return data
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

from backend.app.services.blog_generator import generate_event_blog

@app.post("/api/news/events/{event_id}/blog")
def post_event_blog(event_id: int, db: Session = Depends(get_db)):
    try:
        # Duplicate Prevention Guard
        existing = (
            db.query(PublishedArticle)
            .join(PublicationSource, PublicationSource.publication_id == PublishedArticle.id)
            .join(Article, Article.id == PublicationSource.source_article_id)
            .filter(Article.event_id == event_id)
            .filter(PublishedArticle.status.in_(["draft", "pending_review", "under_review", "approved", "published"]))
            .first()
        )
        if existing:
            return {
                "status": "already_exists",
                "message": f"A blog post has already been generated for this event (Slug: {existing.slug}).",
                "published_article_id": existing.id,
                "title": existing.title,
                "slug": existing.slug,
                "quality_status": "passed",
                "draft": existing.content
            }

        result = generate_event_blog(db, event_id)
        return result
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

# --- STEP 7 ADMIN EDITORIAL LIFE-CYCLE ENDPOINTS ---

from backend.app.services.security import verify_password, create_access_token, decode_access_token, hash_password
from backend.app.services.publish import WebsitePublisher

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="api/auth/login")

# Seeding default admin user on startup
@app.on_event("startup")
def startup_event():
    db = SessionLocal()
    try:
        admin = db.query(AdminUser).filter_by(email="admin@fintrade.ai").first()
        if not admin:
            hashed = hash_password("admin123")
            db.add(AdminUser(
                email="admin@fintrade.ai",
                password_hash=hashed,
                name="FinTrade Admin",
                is_active=True
            ))
            db.commit()
            print("Seeded default admin user: admin@fintrade.ai / admin123")
    except Exception as e:
        print(f"Error seeding admin user on startup: {e}")
    finally:
        db.close()

def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    payload = decode_access_token(token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired access token")
    email = payload.get("sub")
    if not email:
        raise HTTPException(status_code=401, detail="Invalid token claims")
    user = db.query(AdminUser).filter_by(email=email).first()
    if not user:
        raise HTTPException(status_code=401, detail="Admin user not found")
    return user

class LoginRequest(BaseModel):
    email: str
    password: str

@app.post("/api/auth/login")
def login(form_data: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(AdminUser).filter_by(email=form_data.username).first()
    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    token = create_access_token(data={"sub": user.email})
    return {"access_token": token, "token_type": "bearer"}

@app.post("/api/auth/login-json")
def login_json(req: LoginRequest, db: Session = Depends(get_db)):
    user = db.query(AdminUser).filter_by(email=req.email).first()
    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    token = create_access_token(data={"sub": user.email})
    return {"access_token": token, "token_type": "bearer"}

@app.get("/api/admin/articles/{article_id}")
def get_admin_article(article_id: int, db: Session = Depends(get_db), current_user: AdminUser = Depends(get_current_user)):
    art = db.query(PublishedArticle).filter_by(id=article_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found")
    return {
        "id": art.id,
        "title": art.title,
        "content": art.content,
        "status": art.status,
        "editorial_angle": art.editorial_angle,
        "slug": art.slug
    }

class ArticleUpdate(BaseModel):
    title: str
    content: str

@app.put("/api/admin/articles/{article_id}")
def update_admin_article(article_id: int, req: ArticleUpdate, db: Session = Depends(get_db), current_user: AdminUser = Depends(get_current_user)):
    art = db.query(PublishedArticle).filter_by(id=article_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found")
    
    art.title = req.title
    art.content = req.content
    art.updated_at = datetime.utcnow()
    
    # Calculate next version number
    max_ver = db.query(sa.func.max(ArticleVersion.version)).filter_by(published_article_id=article_id).scalar() or 0
    next_ver = max_ver + 1
    
    new_version = ArticleVersion(
        published_article_id=article_id,
        version=next_ver,
        content=req.content,
        status_snapshot=art.status
    )
    db.add(new_version)
    db.commit()
    return {"status": "updated", "version": next_ver}

@app.get("/api/admin/articles/{article_id}/versions")
def get_article_versions(article_id: int, db: Session = Depends(get_db), current_user: AdminUser = Depends(get_current_user)):
    versions = db.query(ArticleVersion).filter_by(published_article_id=article_id).order_by(ArticleVersion.version.desc()).all()
    return [
        {
            "id": v.id,
            "version": v.version,
            "created_at": v.created_at.isoformat(),
            "status_snapshot": v.status_snapshot
        } for v in versions
    ]

@app.post("/api/admin/articles/{article_id}/versions/{version_id}/restore")
def restore_article_version(article_id: int, version_id: int, db: Session = Depends(get_db), current_user: AdminUser = Depends(get_current_user)):
    art = db.query(PublishedArticle).filter_by(id=article_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found")
    ver = db.query(ArticleVersion).filter_by(published_article_id=article_id, id=version_id).first()
    if not ver:
        raise HTTPException(status_code=404, detail="Version not found")
    
    art.content = ver.content
    art.updated_at = datetime.utcnow()
    db.commit()
    return {"status": "restored", "version": ver.version}

@app.post("/api/admin/articles/{article_id}/approve")
def approve_article(article_id: int, db: Session = Depends(get_db), current_user: AdminUser = Depends(get_current_user)):
    art = db.query(PublishedArticle).filter_by(id=article_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found")
    art.status = "approved"
    art.approved_at = datetime.utcnow()
    db.commit()
    return {"status": "approved"}

@app.post("/api/admin/articles/{article_id}/reject")
def reject_article(article_id: int, db: Session = Depends(get_db), current_user: AdminUser = Depends(get_current_user)):
    art = db.query(PublishedArticle).filter_by(id=article_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found")
    art.status = "rejected"
    db.commit()
    return {"status": "rejected"}

@app.post("/api/admin/articles/{article_id}/publish")
def publish_article(article_id: int, db: Session = Depends(get_db), current_user: AdminUser = Depends(get_current_user)):
    art = db.query(PublishedArticle).filter_by(id=article_id).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found")
    art.status = "published"
    art.published_at = datetime.utcnow()
    
    publisher = WebsitePublisher()
    pub_url = publisher.publish(art)
    art.published_url = pub_url
    
    db.commit()
    return {"status": "published", "url": pub_url}

from fastapi import BackgroundTasks
from backend.app.sources.orchestrator import run_collector_pipeline, get_pipeline_status

def bg_run_pipeline(db_session_factory):
    db = db_session_factory()
    try:
        run_collector_pipeline(db)
    except Exception as e:
        print(f"Background pipeline execution failed: {e}")
    finally:
        db.close()

from backend.app.services.data_retention import run_data_retention_pruning

def bg_run_retention(db_session_factory):
    db = db_session_factory()
    try:
        stats = run_data_retention_pruning(db)
        print(f"[Scheduler] Daily data retention completed: {stats}")
    except Exception as e:
        print(f"[Scheduler] Data retention cleanup failed: {e}")
    finally:
        db.close()

@app.post("/api/admin/retention/run")
def trigger_data_retention(background_tasks: BackgroundTasks):
    background_tasks.add_task(bg_run_retention, SessionLocal)
    return {"status": "started", "message": "Data retention and vector pruning sync started in background."}



def run_top20_autogen_task():
    """Background task to generate drafts for top 20 unwritten events."""
    from backend.app.services.blog_generator import generate_event_blog
    with SessionLocal() as db:
        written_event_ids = (
            db.query(Article.event_id)
            .join(PublicationSource, PublicationSource.source_article_id == Article.id)
            .filter(Article.event_id.isnot(None))
            .distinct()
        )
        unwritten_events = (
            db.query(Event)
            .filter(
                Event.id.notin_(written_event_ids),
                Event.importance_score.isnot(None)
            )
            .order_by(Event.importance_score.desc(), Event.created_at.desc())
            .limit(20)
            .all()
        )

        success_count = 0
        for ev in unwritten_events:
            try:
                res = generate_event_blog(db, ev.id)
                if res.get("published_article_id"):
                    success_count += 1
            except Exception as e:
                print(f"[Auto-Gen Top 20] Error generating blog for event {ev.id}: {e}")

        print(f"[Auto-Gen Top 20] Completed batch run: {success_count}/{len(unwritten_events)} generated.")

_last_auto_sync_time: Optional[datetime] = None
_is_auto_sync_running: bool = False

def full_auto_sync_task():
    """
    Autonomous pipeline execution:
    1. Fetches all latest news from RSS feeds and financial sources.
    2. Clusters and recalculates event materiality rankings.
    3. Automatically generates Top 20 blogs for unwritten high-impact events.
    """
    global _last_auto_sync_time, _is_auto_sync_running
    _is_auto_sync_running = True
    print("[Auto-Sync] Step 1: Starting autonomous news ingestion and clustering...")
    db = SessionLocal()
    try:
        from backend.app.sources.orchestrator import run_collector_pipeline
        from backend.app.services.ranker import recalculate_event_rankings
        run_collector_pipeline(db)
        recalculate_event_rankings(db)
        print("[Auto-Sync] Step 2: News ingestion complete. Now auto-generating Top 20 drafts...")
    except Exception as e:
        print(f"[Auto-Sync] Pipeline ingestion error: {e}")
    finally:
        db.close()

    try:
        run_top20_autogen_task()
    except Exception as e:
        print(f"[Auto-Sync] Top 20 draft generation error: {e}")
    finally:
        _is_auto_sync_running = False
        _last_auto_sync_time = datetime.utcnow()
        print(f"[Auto-Sync] Full autonomous cycle finished at {_last_auto_sync_time.isoformat()}")

@app.api_route("/api/admin/pipeline/auto-sync-check", methods=["GET", "POST"])
def check_or_trigger_auto_sync(
    background_tasks: BackgroundTasks,
    force: bool = False
):
    """
    On-visit and recurring 30-min hook for admin.html:
    Non-blocking in-memory state check. If last sync was > 30 minutes ago, or if force=True,
    triggers autonomous news ingestion followed immediately by Top 20 blog draft generation in background.
    """
    global _last_auto_sync_time, _is_auto_sync_running

    if _is_auto_sync_running:
        return {
            "status": "already_running",
            "triggered": False,
            "message": "Auto-sync pipeline is currently executing in background."
        }

    now = datetime.utcnow()
    COOLDOWN_SECONDS = 1800  # 30 minutes

    elapsed = (now - _last_auto_sync_time).total_seconds() if _last_auto_sync_time else None
    should_trigger = force or (_last_auto_sync_time is None) or (elapsed is not None and elapsed >= COOLDOWN_SECONDS)

    if should_trigger:
        _is_auto_sync_running = True
        import threading
        threading.Thread(target=full_auto_sync_task, daemon=True).start()
        return {
            "status": "triggered",
            "triggered": True,
            "message": "Autonomous ingestion and Top 20 blog generation pipeline dispatched in background.",
            "last_sync": _last_auto_sync_time.isoformat() if _last_auto_sync_time else None,
            "cooldown_seconds": COOLDOWN_SECONDS
        }
    else:
        remaining = int(COOLDOWN_SECONDS - elapsed) if elapsed else COOLDOWN_SECONDS
        return {
            "status": "cooldown",
            "triggered": False,
            "message": f"Pipeline ran recently. Next auto-sync in {remaining} seconds.",
            "elapsed_seconds": int(elapsed) if elapsed else 0,
            "remaining_seconds": max(0, remaining),
            "last_sync": _last_auto_sync_time.isoformat() if _last_auto_sync_time else None
        }

# --- Auto-sync: schedule ingestion every 30 minutes, Top 20 twice daily, and data retention ---
_auto_scheduler = BackgroundScheduler()
_auto_scheduler.add_job(
    func=bg_run_pipeline,
    trigger="interval",
    minutes=30,
    args=[SessionLocal],
    id="auto_ingestion_sync",
    name="Auto News Ingestion Sync (Every 30m)",
    replace_existing=True
)
_auto_scheduler.add_job(
    func=run_top20_autogen_task,
    trigger="cron",
    hour=8,
    minute=30,
    id="auto_top20_pre_market",
    name="Pre-Market Top 20 Auto Blog Generation (08:30 AM)",
    replace_existing=True
)
_auto_scheduler.add_job(
    func=run_top20_autogen_task,
    trigger="cron",
    hour=16,
    minute=0,
    id="auto_top20_post_market",
    name="Post-Market Top 20 Auto Blog Generation (04:00 PM)",
    replace_existing=True
)
_auto_scheduler.add_job(
    func=bg_run_retention,
    trigger="interval",
    hours=24,
    args=[SessionLocal],
    id="auto_retention_pruning",
    name="Daily Data Retention & Vector Pruning (24h)",
    replace_existing=True
)
_auto_scheduler.start()
print("[Scheduler] Active: News Ingestion (30m), Pre-Market Top 20 (08:30 AM), Post-Market Top 20 (04:00 PM), Data Retention (24h).")



# --- PUBLIC BLOG API ENDPOINTS ---

@app.get("/api/public/published-articles")
def get_public_published_articles(db: Session = Depends(get_db)):
    articles = db.query(PublishedArticle).filter(PublishedArticle.status.in_(["approved", "published"])).order_by(PublishedArticle.updated_at.desc()).all()
    
    results = []
    for art in articles:
        category_name = art.category.name if art.category else "Market Analysis"
        results.append({
            "id": art.id,
            "title": art.title,
            "slug": art.slug,
            "summary": art.summary,
            "category_name": category_name,
            "status": art.status,
            "published_at": art.published_at.isoformat() if art.published_at else art.updated_at.isoformat(),
            "content": _strip_raw_json_blocks(art.content or "")
        })
    return results

@app.get("/api/public/articles/{slug}")
def get_public_article_by_slug(slug: str, db: Session = Depends(get_db)):
    art = db.query(PublishedArticle).filter_by(slug=slug).first()
    if not art:
        raise HTTPException(status_code=404, detail="Article not found")
    
    category_name = art.category.name if art.category else "Market Analysis"
    sources_list = []
    for src in art.sources:
        sources_list.append({
            "name": src.source_name,
            "url": src.source_url
        })
        
    return {
        "id": art.id,
        "title": art.title,
        "slug": art.slug,
        "summary": art.summary,
        "content": _strip_raw_json_blocks(art.content or ""),
        "category_name": category_name,
        "status": art.status,
        "published_at": art.published_at.isoformat() if art.published_at else art.updated_at.isoformat(),
        "sources": sources_list
    }

    
class LoginPayload(BaseModel):
    email: Optional[str] = None
    username: Optional[str] = None
    password: str

@app.post("/api/auth/login-json")
def login_json(payload: LoginPayload, db: Session = Depends(get_db)):
    from backend.app.services.security import verify_password, create_access_token

    email = payload.email or payload.username
    if not email:
        raise HTTPException(status_code=400, detail="Email or username is required.")

    admin = db.query(AdminUser).filter_by(email=email).first()
    if not admin or not verify_password(payload.password, admin.password_hash):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    access_token = create_access_token(data={"sub": admin.email})
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "email": admin.email,
        "name": admin.name
    }

@app.post("/api/admin/login")
def admin_login(payload: LoginPayload, db: Session = Depends(get_db)):
    return login_json(payload, db)

@app.get("/api/admin/blogs/pending")
def get_pending_blogs(db: Session = Depends(get_db)):
    blogs = db.query(PublishedArticle).filter(
        PublishedArticle.status.in_(["pending_review", "draft", "under_review"])
    ).order_by(PublishedArticle.updated_at.desc(), PublishedArticle.created_at.desc()).all()
    results = []
    for b in blogs:
        hero_img = None
        img_match = re.search(r'!\[.*?\]\((.*?)\)', b.content or "")
        if img_match:
            hero_img = img_match.group(1)

        category_name = b.category.name if b.category else "Financial Analysis"
        results.append({
            "id": b.id,
            "title": b.title,
            "slug": b.slug,
            "summary": b.summary,
            "content": _strip_raw_json_blocks(b.content or ""),
            "status": b.status,
            "category_name": category_name,
            "hero_image": hero_img,
            "version": len(b.versions) if b.versions else 1,
            "created_at": b.created_at.isoformat(),
            "updated_at": b.updated_at.isoformat() if b.updated_at else b.created_at.isoformat()
        })
    return results

@app.post("/api/admin/blogs/{blog_id}/approve")
def approve_blog(blog_id: int, db: Session = Depends(get_db)):
    blog = db.query(PublishedArticle).filter_by(id=blog_id).first()
    if not blog:
        raise HTTPException(status_code=404, detail="Blog draft not found")
    blog.status = "published"
    blog.published_at = datetime.utcnow()
    blog.approved_at = datetime.utcnow()
    db.commit()
    return {"status": "success", "message": f"Blog #{blog_id} approved & published live!", "slug": blog.slug}

@app.post("/api/admin/blogs/{blog_id}/reject")
def reject_blog(blog_id: int, db: Session = Depends(get_db)):
    blog = db.query(PublishedArticle).filter_by(id=blog_id).first()
    if not blog:
        raise HTTPException(status_code=404, detail="Blog draft not found")
    blog.status = "rejected"
    db.commit()
    return {"status": "success", "message": f"Blog #{blog_id} rejected."}

@app.put("/api/admin/blogs/{blog_id}")
def update_blog_content(
    blog_id: int,
    payload: BlogUpdatePayload,
    db: Session = Depends(get_db)
):
    blog = db.query(PublishedArticle).filter_by(id=blog_id).first()
    if not blog:
        raise HTTPException(status_code=404, detail="Blog draft not found")

    if payload.title is not None:
        blog.title = payload.title.strip()
    if payload.summary is not None:
        blog.summary = payload.summary.strip()
    if payload.content is not None:
        blog.content = payload.content.strip()

    blog.updated_at = datetime.utcnow()
    
    # Record version
    next_ver = len(blog.versions) + 1 if blog.versions else 2
    version_rec = ArticleVersion(
        published_article_id=blog.id,
        version=next_ver,
        content=blog.content,
        status_snapshot=blog.status
    )
    db.add(version_rec)
    db.commit()

    return {
        "status": "success",
        "message": f"Blog #{blog_id} updated successfully.",
        "data": {
            "id": blog.id,
            "title": blog.title,
            "summary": blog.summary,
            "content": blog.content,
            "version": next_ver,
            "updated_at": blog.updated_at.isoformat()
        }
    }

@app.post("/api/admin/blogs/{blog_id}/regenerate")
def regenerate_blog_endpoint(
    blog_id: int,
    payload: Optional[AdminFeedbackPayload] = None,
    db: Session = Depends(get_db)
):
    admin_feedback = payload.admin_feedback if payload else None
    try:
        updated = regenerate_event_blog(db, article_id=blog_id, admin_feedback=admin_feedback)
        return {
            "status": "success",
            "message": f"Blog #{blog_id} successfully regenerated with editorial feedback.",
            "data": updated
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Regeneration failed: {str(e)}")

@app.post("/api/admin/blogs/{blog_id}/regenerate-image")
def regenerate_blog_image_endpoint(
    blog_id: int,
    payload: Optional[RegenImagePayload] = None,
    db: Session = Depends(get_db)
):
    blog = db.query(PublishedArticle).filter_by(id=blog_id).first()
    if not blog:
        raise HTTPException(status_code=404, detail="Blog draft not found")

    if payload and payload.custom_image_url and payload.custom_image_url.strip():
        # Direct editorial URL override
        new_banner_url = payload.custom_image_url.strip()
    else:
        from backend.app.services.visual_agent import generate_blog_banner
        import time
        
        cat_name = blog.category.name if blog.category else None
        custom_subject = payload.custom_subject if payload else None
        new_seed = int(time.time() * 1000) % 10000

        new_banner_url = generate_blog_banner(
            event_title=blog.title,
            company_name=blog.company.name if blog.company else None,
            category_name=cat_name,
            findings_summary=blog.summary,
            event_subgenre=blog.editorial_angle,
            custom_subject=custom_subject,
            seed=new_seed
        )

    # Replace or prepend hero image in blog.content
    content = blog.content or ""
    if re.search(r'!\[.*?\]\(.*?\)', content):
        content = re.sub(r'!\[.*?\]\(.*?\)', f'![{blog.title}]({new_banner_url})', content, count=1)
    else:
        content = f"![{blog.title}]({new_banner_url})\n\n{content}"

    blog.content = content
    blog.updated_at = datetime.utcnow()
    db.commit()

    return {
        "status": "success",
        "image_url": new_banner_url,
        "message": f"Hero banner updated successfully for blog #{blog_id}."
    }

@app.post("/api/admin/blogs/{blog_id}/upload-banner")
async def upload_blog_banner_endpoint(
    blog_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    blog = db.query(PublishedArticle).filter_by(id=blog_id).first()
    if not blog:
        raise HTTPException(status_code=404, detail="Blog draft not found")

    import uuid
    static_images_dir = os.path.join(os.path.dirname(__file__), "static", "images")
    os.makedirs(static_images_dir, exist_ok=True)

    orig_ext = os.path.splitext(file.filename or "")[1].lower()
    if orig_ext not in [".jpg", ".jpeg", ".png", ".webp", ".gif", ".svg"]:
        orig_ext = ".jpg"

    unique_name = f"banner_upload_{blog_id}_{uuid.uuid4().hex[:8]}{orig_ext}"
    dest_path = os.path.join(static_images_dir, unique_name)

    content_bytes = await file.read()
    if len(content_bytes) < 100:
        raise HTTPException(status_code=400, detail="Uploaded file is empty or corrupted.")

    with open(dest_path, "wb") as f:
        f.write(content_bytes)

    new_banner_url = f"/static/images/{unique_name}"

    content = blog.content or ""
    if re.search(r'!\[.*?\]\(.*?\)', content):
        content = re.sub(r'!\[.*?\]\(.*?\)', f'![{blog.title}]({new_banner_url})', content, count=1)
    else:
        content = f"![{blog.title}]({new_banner_url})\n\n{content}"

    blog.content = content
    blog.updated_at = datetime.utcnow()
    db.commit()

    return {
        "status": "success",
        "image_url": new_banner_url,
        "message": f"Banner image uploaded successfully for blog #{blog_id}."
    }


@app.post("/api/admin/pipeline/auto-generate-top20")
def trigger_auto_generate_top20(background_tasks: BackgroundTasks):
    background_tasks.add_task(run_top20_autogen_task)
    return {
        "status": "queued",
        "message": "Top 20 unwritten events batch generation triggered in background."
    }

# --- STATIC CONTENT ROUTING (MOUNTED LAST) ---

static_dir = os.path.join(os.path.dirname(__file__), "static")
if not os.path.exists(static_dir):
    os.makedirs(static_dir)

@app.get("/admin")
def serve_admin():
    admin_path = os.path.join(static_dir, "admin.html")
    if os.path.exists(admin_path):
        return FileResponse(admin_path)
    raise HTTPException(status_code=404, detail="admin.html not found")

app.mount("/static", StaticFiles(directory=static_dir), name="static")
app.mount("/", StaticFiles(directory=static_dir, html=True), name="static_root")




