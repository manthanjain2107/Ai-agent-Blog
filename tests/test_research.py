import tempfile
from datetime import datetime, timedelta
from unittest import mock
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from backend.app.config import settings

# Override settings for tests
settings.QDRANT_PATH = tempfile.mkdtemp()
settings.QDRANT_COLLECTION = "test_research_collection"
settings.GEMINI_EMBEDDING_DIMENSION = 4
settings.SEMANTIC_DUPLICATE_THRESHOLD = 0.90
settings.EVENT_SIMILARITY_THRESHOLD = 0.70

from backend.app.db.session import Base, get_db
from backend.app.db.models import Source, Article, Company, Event, ArticleEntity, Category, PublishedArticle, MacroIndicator, MarketPrice
from backend.app.services.research.market_data import YFinanceProvider
from backend.app.services.research.sec_data import fetch_sec_xbrl_facts
from backend.app.services.research.researcher import build_research_packet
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

def test_yfinance_provider_failure_and_gaps():
    """
    Verifies that when yfinance is queried for an invalid ticker or fails,
    it returns None rather than mock data, registering a gap.
    """
    provider = YFinanceProvider()
    
    # Mock empty history return
    with mock.patch("yfinance.Ticker") as mock_ticker:
        mock_instance = mock_ticker.return_value
        mock_instance.history.return_value.empty = True
        
        result = provider.get_stock_history("INVALID")
        assert result is None

def test_sec_xbrl_parser():
    """
    Verifies that mock SEC EDGAR JSON facts are correctly parsed into structured Fact objects.
    """
    mock_sec_json = {
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {"val": 1000000, "fy": 2024, "form": "10-K", "end": "2024-12-31"},
                            {"val": 900000, "fy": 2023, "form": "10-K", "end": "2023-12-31"}
                        ]
                    }
                }
            }
        }
    }
    
    # Mock requests.get inside fetch_sec_xbrl_facts
    with mock.patch("httpx.get") as mock_get:
        mock_response = mock.Mock()
        mock_response.status_code = 200
        mock_response.json.return_value = mock_sec_json
        mock_get.return_value = mock_response
        
        facts = fetch_sec_xbrl_facts("0001234567", "US Tech Corp")
        
        assert len(facts) == 2
        assert facts[0].metric == "revenue"
        assert facts[0].value == 1000000
        assert facts[0].period == "FY2024"
        assert facts[0].source == "SEC 10-K"

def test_build_research_packet_structure(db_session):
    """
    Tests compiling the complete research packet from database, Qdrant and macro sources.
    """
    db = db_session
    
    # Create test event
    ev = Event(
        id=1,
        event_type="Earnings",
        title="USTC Q4 Earnings Release",
        company_id=1, # US Tech Corp
        event_date=datetime.utcnow().date(),
        region="US",
        status="active",
        latest_update_at=datetime.utcnow()
    )
    db.add(ev)
    db.commit()
    
    # Create article representing this event
    art = Article(
        id=1,
        source_id=1,
        event_id=1,
        title="US Tech Corp announces record revenue in Q4",
        description="Filing details.",
        url="http://example.com/1",
        content_hash="hash1",
        published_at=datetime.utcnow(),
        market_impact_score=0.9,
        novelty_score=0.8,
        significance_score=0.95,
        status="processed"
    )
    cat = db.query(Category).filter_by(slug="economy").first()
    art.categories.append(cat)
    db.add(art)
    
    # Seed previous published article (publication memory)
    prev_pub = PublishedArticle(
        id=10,
        title="USTC Q3 Revenue Analysis",
        slug="ustc-q3-revenue-analysis",
        content="Published content...",
        category_id=1,
        company_id=1,
        status="published"
    )
    db.add(prev_pub)
    db.commit()
    
    # Mock Qdrant retrieve for comparable events to prevent vector exceptions
    with mock.patch("backend.app.services.research.historical_events.get_comparable_events", return_value=[]), \
         mock.patch("backend.app.services.research.market_researcher.YFinanceProvider.get_stock_history", return_value={"ticker": "USTC", "prices": []}):
        
        packet = build_research_packet(db, 1)
        
        assert packet.event["id"] == 1
        assert len(packet.current_facts) >= 1
        assert any(f.metric in ("Headline Event", "Reported Summary") for f in packet.current_facts)
        assert len(packet.previous_publications) == 1
        assert packet.previous_publications[0]["title"] == "USTC Q3 Revenue Analysis"
        assert packet.market_context["ticker"] == "USTC"
        assert "Macroeconomic indicators unavailable for category" not in packet.data_gaps

def test_fastapi_research_endpoint(client, db_session):
    db = db_session
    
    # Seed event
    ev = Event(
        id=2,
        event_type="monetary_policy",
        title="RBI cuts rate by 25bps",
        company_id=None,
        event_date=datetime.utcnow().date(),
        region="IN",
        status="active",
        latest_update_at=datetime.utcnow()
    )
    db.add(ev)
    db.commit()
    
    # Mock Qdrant retrieve and YFinance history
    with mock.patch("backend.app.services.research.historical_events.get_comparable_events", return_value=[]), \
         mock.patch("backend.app.services.research.market_researcher.YFinanceProvider.get_stock_history", return_value=None):
        
        response = client.get("/api/news/events/2/research")
        assert response.status_code == 200
        data = response.json()
        
        assert data["event"]["id"] == 2
        assert data["event"]["event_type"] == "monetary_policy"
        assert len(data["data_gaps"]) > 0  # Missing stock history for index
        # Verify macro_context pre-seeded repo_rate is returned
        assert data["macro_context"] is not None
        assert data["macro_context"]["facts"][0]["metric"] == "repo_rate"

def test_industry_ripple_effects(db_session):
    from backend.app.services.research.industry_ripple_researcher import get_industry_ripple_effects

    # 1. Event with relevant automotive EV context
    ev1 = Event(
        id=10,
        title="Tata Motors launches new commercial electric vehicle lineup with advanced battery tech",
        event_type="corporate",
        event_date=datetime.utcnow().date(),
        region="IN",
        status="active",
        latest_update_at=datetime.utcnow()
    )
    art1 = Article(
        id=101,
        source_id=1,
        event_id=10,
        title="Tata Motors launches commercial electric vehicle fleet",
        description="Automaker unveils commercial EV fleet aimed at urban logistics with localized battery packs.",
        url="http://example.com/ev1",
        content_hash="hash_ev1",
        published_at=datetime.utcnow(),
        status="processed"
    )
    db_session.add(ev1)
    db_session.add(art1)
    db_session.commit()

    res1 = get_industry_ripple_effects(db_session, 10)
    assert res1["status"] == "success"
    assert len(res1["data"]["beneficiaries"]) > 0
    assert len(res1["data"]["under_pressure"]) > 0
    assert res1["data"]["sector_realignment"] is not None

    # 2. Strict Anti-Hallucination: Event with zero competitor / isolated context
    ev2 = Event(
        id=11,
        title="Company schedules annual routine administrative audit meeting for next month",
        event_type="administrative",
        event_date=datetime.utcnow().date(),
        region="IN",
        status="active",
        latest_update_at=datetime.utcnow()
    )
    art2 = Article(
        id=102,
        source_id=1,
        event_id=11,
        title="Administrative internal audit schedule notice",
        description="Internal standard governance compliance check will take place.",
        url="http://example.com/admin2",
        content_hash="hash_admin2",
        published_at=datetime.utcnow(),
        status="processed"
    )
    db_session.add(ev2)
    db_session.add(art2)
    db_session.commit()

    res2 = get_industry_ripple_effects(db_session, 11)
    assert res2["status"] == "unavailable"
    assert len(res2["data"]["beneficiaries"]) == 0
    assert len(res2["data"]["under_pressure"]) == 0
    assert res2["data"]["sector_realignment"] is None

def test_strict_macro_on_demand_gate(db_session):
    """
    Verifies that the macro gatekeeper enforces strict on-demand category filtering:
    1. Corporate/Banking product news (e.g. HDFC credit card launch) returns status='unavailable'
       and empty indicators list (zero macro data sent).
    2. Genuine monetary policy news returns status='success' and strictly monetary metrics (repo_rate),
       without leaking unrelated GDP or CPI inflation numbers.
    """
    from backend.app.services.research.macro_researcher import get_macro_data

    # 1. Corporate Event (Corporate banking product launch)
    ev_corp = Event(
        id=20,
        title="HDFC Bank launches new digital commercial credit card and rewards app",
        event_type="corporate",
        event_date=datetime.utcnow().date(),
        region="IN",
        status="active",
        latest_update_at=datetime.utcnow()
    )
    db_session.add(ev_corp)
    db_session.commit()

    res_corp = get_macro_data(db_session, 20)
    assert res_corp["status"] == "unavailable"
    assert len(res_corp["data"]["indicators"]) == 0
    assert "corporate or sector-specific" in res_corp["reason"]

    # 2. Monetary Policy Event
    ev_macro = Event(
        id=21,
        title="RBI leaves repo rate unchanged at 5.25% in bi-monthly MPC meeting",
        event_type="monetary_policy",
        event_date=datetime.utcnow().date(),
        region="IN",
        status="active",
        latest_update_at=datetime.utcnow()
    )
    db_session.add(ev_macro)
    db_session.commit()

    res_macro = get_macro_data(db_session, 21)
    assert res_macro["status"] == "success"
    assert len(res_macro["data"]["indicators"]) > 0
    indicator_names = [ind["indicator"] for ind in res_macro["data"]["indicators"]]
    assert "repo_rate" in indicator_names
    # Verify zero leakage of unrelated GDP metrics into monetary policy story
    assert "gdp_growth" not in indicator_names
    assert "cpi_inflation" not in indicator_names

