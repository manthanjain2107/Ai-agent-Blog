import tempfile
from datetime import datetime
from unittest import mock
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.config import settings

# Override settings for tests
settings.QDRANT_PATH = tempfile.mkdtemp()
settings.QDRANT_COLLECTION = "test_blog_collection"
settings.GEMINI_EMBEDDING_DIMENSION = 4
settings.SEMANTIC_DUPLICATE_THRESHOLD = 0.90
settings.EVENT_SIMILARITY_THRESHOLD = 0.70

from backend.app.db.session import Base, get_db
from backend.app.db.models import Source, Article, Company, Event, Category, PublishedArticle, ArticleVersion
from backend.app.services.blog_generator import generate_event_blog, BlogState, quality_gate, revise_draft
from backend.app.main import app

# Configure in-memory SQLite with StaticPool for thread-safe test execution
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
    
    # Seed category
    db.add(Category(id=1, name="Economy", slug="economy"))
    
    # Seed source
    db.add(Source(id=1, name="RBI Press", base_url="http://rbi.org.in", feed_url="http://rbi.org.in/rss", source_type="official", connector_type="rbi_official", trust_score=1.0))
    
    # Seed company
    db.add(Company(id=1, name="US Tech Corp", ticker="USTC", exchange="NASDAQ", tier="large_cap", country="US", sec_cik="0001234567"))
    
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

def test_quality_gate_compliance_check():
    """
    Verifies that the Quality Gate correctly flags forbidden risk phrases.
    """
    # 1. Test draft with compliant language
    state_pass = BlogState(
        event_id=1,
        db_session=None,
        research_packet=None,
        evidence_pack=None,
        analysis=None,
        outline=None,
        draft="Recent metrics point to stable earnings growth next year.",
        claims=[],
        fact_checklist=[],
        revision_count=0,
        quality_status=None,
        warnings=[],
        error=None,
        published_article_id=None
    )
    result_pass = quality_gate(state_pass)
    assert result_pass["quality_status"] == "passed"
    assert len(result_pass["warnings"]) == 0
    
    # 2. Test draft containing a forbidden phrase
    state_fail = BlogState(
        event_id=1,
        db_session=None,
        research_packet=None,
        evidence_pack=None,
        analysis=None,
        outline=None,
        draft="Investing in this stock yields guaranteed return with no losses.",
        claims=[],
        fact_checklist=[],
        revision_count=0,
        quality_status=None,
        warnings=[],
        error=None,
        published_article_id=None
    )
    result_fail = quality_gate(state_fail)
    assert result_fail["quality_status"] == "failed"
    assert any("guaranteed return" in w for w in result_fail["warnings"])

def test_max_revision_termination(db_session):
    """
    Verifies that the LangGraph workflow revision loop terminates at MAX_REVISIONS = 2
    and saves the article under_review rather than entering an infinite loop.
    """
    db = db_session
    
    # Setup test event and article
    ev = Event(
        id=1,
        event_type="Economy",
        title="RBI Decision",
        company_id=None,
        event_date=datetime.utcnow().date(),
        region="IN",
        status="active",
        latest_update_at=datetime.utcnow()
    )
    db.add(ev)
    db.commit()
    
    art = Article(
        id=1,
        source_id=1,
        event_id=1,
        title="RBI keeps rate at 6.5%",
        url="http://example.com/1",
        content_hash="hash1",
        published_at=datetime.utcnow(),
        market_impact_score=0.7,
        status="processed"
    )
    cat = db.query(Category).filter_by(slug="economy").first()
    art.categories.append(cat)
    db.add(art)
    db.commit()
    
    # We mock Gemini to return a draft containing "guaranteed return" every time.
    # The graph quality gate should fail it, route to revision, retry, fail again,
    # and exit via conditional routing after 2 revisions.
    def mock_generate_content(model, contents, config=None):
        mock_res = mock.Mock()
        if config and config.response_mime_type == "application/json":
            schema_name = config.response_schema.__name__ if hasattr(config.response_schema, "__name__") else str(config.response_schema)
            if "AnalysisOutput" in schema_name:
                mock_res.text = '{"findings": ["High inflation"], "risks": ["Interest rate hikes"], "historical_comparisons": ["Similar to 2018"]}'
            elif "OutlineOutput" in schema_name:
                mock_res.text = '{"title": "RBI Decision Analysis", "sections": [{"heading": "Introduction", "purpose": "Overview", "fact_ids": ["fact_001"]}]}'
            elif "ClaimsOutput" in schema_name:
                mock_res.text = '{"claims": [{"claim_text": "Provides guaranteed return to savers", "fact_ids": ["fact_001"]}]}'
            else:
                mock_res.text = '{}'
        else:
            mock_res.text = "This RBI decision provides guaranteed return to savers."
        return mock_res

    with mock.patch("backend.app.services.research.historical_events.get_comparable_events", return_value=[]), \
         mock.patch("backend.app.services.research.market_researcher.YFinanceProvider.get_stock_history", return_value=None), \
         mock.patch("backend.app.services.blog_generator.client") as mock_genai_client:
        
        mock_genai_client.models.generate_content.side_effect = mock_generate_content
        
        # Execute generator
        res = generate_event_blog(db, 1)
        
        # Revisions should be capped at 2
        assert res["revision_count"] == 2
        assert res["quality_status"] == "failed"
        
        # Verifies the draft was saved under_review status in DB due to failing the gate
        pub_art = db.query(PublishedArticle).filter_by(id=res["published_article_id"]).first()
        assert pub_art is not None
        assert pub_art.status == "under_review"
        
        # Verifies version snapshot matches content
        ver = db.query(ArticleVersion).filter_by(published_article_id=pub_art.id).first()
        assert ver is not None
        assert ver.version == 1

def test_fastapi_blog_post_endpoint(client, db_session):
    """
    Tests requesting the blog route creates a draft and initial version successfully.
    """
    db = db_session
    
    # Setup test event and article
    ev = Event(
        id=2,
        event_type="Earnings",
        title="USTC Q4 Release",
        company_id=1,
        event_date=datetime.utcnow().date(),
        region="US",
        status="active",
        latest_update_at=datetime.utcnow()
    )
    db.add(ev)
    db.commit()
    
    art = Article(
        id=2,
        source_id=1,
        event_id=2,
        title="USTC Q4 record earnings",
        url="http://example.com/2",
        content_hash="hash2",
        published_at=datetime.utcnow(),
        market_impact_score=0.8,
        status="processed"
    )
    cat = db.query(Category).filter_by(slug="economy").first()
    art.categories.append(cat)
    db.add(art)
    db.commit()
    
    def mock_generate_content(model, contents, config=None):
        mock_res = mock.Mock()
        if config and config.response_mime_type == "application/json":
            schema_name = config.response_schema.__name__ if hasattr(config.response_schema, "__name__") else str(config.response_schema)
            if "AnalysisOutput" in schema_name:
                mock_res.text = '{"findings": ["Good growth"], "risks": ["Volatile prices"], "historical_comparisons": ["Normal"]}'
            elif "OutlineOutput" in schema_name:
                mock_res.text = '{"title": "USTC Q4 Release Analysis", "sections": [{"heading": "Introduction", "purpose": "Overview", "fact_ids": ["fact_001"]}]}'
            elif "ClaimsOutput" in schema_name:
                mock_res.text = '{"claims": [{"claim_text": "USTC Q4 record earnings with market impact 0.8", "fact_ids": ["fact_001"]}]}'
            else:
                mock_res.text = '{}'
        else:
            mock_res.text = "USTC Q4 record earnings with market impact 0.8 [fact_001]."
        return mock_res

    with mock.patch("backend.app.services.research.historical_events.get_comparable_events", return_value=[]), \
         mock.patch("backend.app.services.research.market_researcher.YFinanceProvider.get_stock_history", return_value=None), \
         mock.patch("backend.app.services.blog_generator.client") as mock_genai_client:
        
        mock_genai_client.models.generate_content.side_effect = mock_generate_content
        
        response = client.post("/api/news/events/2/blog")
        if response.status_code != 200:
            print("STATUS CODE:", response.status_code)
            print("RESPONSE TEXT:", response.text)
        assert response.status_code == 200
        data = response.json()
        
        assert data["published_article_id"] is not None
        assert data["quality_status"] == "passed"
        assert len(data["fact_checklist"]) > 0
        
        # Verify DB records
        pub_art = db.query(PublishedArticle).filter_by(id=data["published_article_id"]).first()
        assert pub_art.status == "draft"
        
        # Verify ArticleVersion is created
        version = db.query(ArticleVersion).filter_by(published_article_id=pub_art.id).first()
        assert version is not None
        assert version.version == 1
