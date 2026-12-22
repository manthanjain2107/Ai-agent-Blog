import tempfile
from datetime import datetime, timedelta
from unittest import mock
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient

from backend.app.config import settings

# Override settings for tests
settings.QDRANT_PATH = tempfile.mkdtemp()
settings.QDRANT_COLLECTION = "test_ranking_collection"
settings.GEMINI_EMBEDDING_DIMENSION = 4
settings.SEMANTIC_DUPLICATE_THRESHOLD = 0.90
settings.EVENT_SIMILARITY_THRESHOLD = 0.70

from backend.app.db.session import Base, get_db
from backend.app.db.models import Source, Article, Company, Event, ArticleEntity, Category
from backend.app.services.llm_service import ArticleAnalysis
from backend.app.services.classifier import run_article_classification
from backend.app.services.ranker import recalculate_event_rankings
from backend.app.main import app

from sqlalchemy.pool import StaticPool

# Configure in-memory SQLite
SQLALCHEMY_DATABASE_URL = "sqlite:///:memory:"
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

@pytest.fixture(scope="function")
def db_session():
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    
    # Seed categories
    db.add(Category(id=1, name="IPO News", slug="ipo-news"))
    db.add(Category(id=2, name="Banking", slug="banking"))
    
    # Seed sources
    db.add(Source(id=1, name="RBI Press", base_url="http://rbi.org.in", feed_url="http://rbi.org.in/rss", source_type="official", connector_type="rbi_official", trust_score=1.0))
    db.add(Source(id=2, name="Standard RSS", base_url="http://bs.com", feed_url="http://bs.com/rss", source_type="rss", connector_type="rss", trust_score=0.8))
    
    # Seed companies with tiers
    db.add(Company(id=1, name="Apple Inc.", ticker="AAPL", exchange="NASDAQ", tier="large_cap", country="US"))
    db.add(Company(id=2, name="Small Tech Ltd", ticker="STL", exchange="NSE", tier="small_cap", country="IN"))
    
    db.commit()
    yield db
    db.close()
    Base.metadata.drop_all(bind=engine)

@pytest.fixture(scope="function")
def client(db_session):
    def override_get_db():
        try:
            yield db_session
        finally:
            pass
    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)
    app.dependency_overrides.clear()

def test_article_classification_and_matching(db_session):
    db = db_session
    
    # Insert raw article
    art = Article(
        id=1,
        source_id=2,
        title="Apple Inc. announced major updates to AAPL shares",
        description="Filing detail details",
        url="http://bs.com/1",
        content_hash="hash1",
        published_at=datetime.utcnow(),
        status="collected"
    )
    db.add(art)
    db.commit()
    
    # Mock Gemini return schema
    mock_analysis = ArticleAnalysis(
        primary_category="ipo-news",
        secondary_categories=["banking"],
        companies=["Apple"],
        tickers=["AAPL"],
        event_type="ipo_subscription",
        market_impact_score=0.8,
        novelty_score=0.7,
        significance_score=0.9,
        classification_confidence=0.95
    )
    
    with mock.patch("backend.app.services.classifier.classify_article", return_value=mock_analysis):
        success = run_article_classification(db, art)
        
    assert success is True
    assert art.status == "classified"
    assert art.market_impact_score == 0.8
    assert art.significance_score == 0.9
    
    # Verify category relations were mapped
    categories_linked = [c.slug for c in art.categories]
    assert "ipo-news" in categories_linked
    assert "banking" in categories_linked
    
    # Verify Company Apple Inc. (id=1) was linked as entity
    entity = db.query(ArticleEntity).filter_by(article_id=art.id).first()
    assert entity is not None
    assert entity.company_id == 1
    assert entity.entity_type == "primary_subject"

def test_explainable_event_ranker(db_session):
    db = db_session
    
    # Setup test event
    ev = Event(
        id=5,
        event_type="General",
        title="RBI Repo Decision",
        company_id=None, # Macro event
        event_date=datetime.utcnow().date(),
        region="IN",
        status="active",
        latest_update_at=datetime.utcnow()
    )
    db.add(ev)
    db.commit()
    
    # Setup article 1: Official Source (RBI, source_id=1, trust=1.0)
    art1 = Article(
        id=10,
        source_id=1,
        event_id=5,
        title="RBI cuts repo rate by 25bps",
        url="http://rbi.org.in/10",
        content_hash="hash10",
        published_at=datetime.utcnow(),
        market_impact_score=0.8,
        novelty_score=0.6,
        significance_score=0.7,
        status="processed"
    )
    db.add(art1)
    
    # Setup article 2: Secondary Source (Standard RSS, source_id=2, trust=0.8)
    art2 = Article(
        id=11,
        source_id=2,
        event_id=5,
        title="RBI benchmark rate cut announced",
        url="http://bs.com/11",
        content_hash="hash11",
        published_at=datetime.utcnow() - timedelta(hours=1),
        market_impact_score=0.8,
        novelty_score=0.6,
        significance_score=0.7,
        status="processed"
    )
    db.add(art2)
    db.commit()
    
    # Recalculate rankings
    recalculate_event_rankings(db)
    
    # Load updated Event metrics
    updated_ev = db.query(Event).filter_by(id=5).first()
    
    assert updated_ev.source_count == 2
    assert updated_ev.unique_source_count == 2
    assert updated_ev.primary_source_available is True
    assert updated_ev.importance_score > 0.0
    # Boost from official source should be applied
    assert updated_ev.importance_score >= 70.0 # High priority event

def test_fastapi_news_top_endpoint(client, db_session):
    db = db_session
    
    # Seed classified event and article
    ev = Event(
        id=1,
        event_type="IPO",
        title="Apple Huge IPO",
        company_id=1, # Apple (large_cap)
        event_date=datetime.utcnow().date(),
        region="US",
        status="active",
        latest_update_at=datetime.utcnow(),
        importance_score=94.5,
        source_count=1,
        unique_source_count=1,
        primary_source_available=True
    )
    db.add(ev)
    db.commit()
    
    art = Article(
        id=1,
        source_id=1,
        event_id=1,
        title="Apple IPO launches today",
        description="Major public offering announcement.",
        url="http://rbi.org.in/1",
        content_hash="hash1",
        published_at=datetime.utcnow(),
        market_impact_score=0.9,
        status="processed"
    )
    # Link IPO category
    cat = db.query(Category).filter_by(slug="ipo-news").first()
    art.categories.append(cat)
    db.add(art)
    db.commit()
    
    # Query FastAPI TestClient
    response = client.get("/api/news/top?category=ipo-news&region=US&period=today")
    
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    
    event_data = data[0]
    assert event_data["title"] == "Apple Huge IPO"
    assert event_data["importance_score"] == 94.5
    assert event_data["unique_source_count"] == 1
    assert event_data["primary_source_available"] is True
    assert event_data["company"]["ticker"] == "AAPL"
    assert event_data["company"]["tier"] == "large_cap"
    assert event_data["primary_article"]["title"] == "Apple IPO launches today"
