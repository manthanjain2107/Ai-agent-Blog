import pytest
from unittest import mock
from datetime import datetime, timedelta
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
import tempfile
import shutil

from backend.app.config import settings
settings.QDRANT_PATH = tempfile.mkdtemp()
settings.QDRANT_COLLECTION = "test_search_collection"
settings.GEMINI_EMBEDDING_DIMENSION = 4

from backend.app.db.session import Base, get_db
from backend.app.db.models import Source, Article, Event, Category, Company
from backend.app.services.vector_db import init_collection, upsert_article_vector
from backend.app.main import app

# Database Setup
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
    init_collection()
    db = TestingSessionLocal()
    
    # 1. Seed Source
    src = Source(id=1, name="Test Source", base_url="http://x.com", source_type="official")
    db.add(src)
    
    # 2. Seed Category
    cat = Category(id=1, name="IPO", slug="ipo")
    db.add(cat)
    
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
    shutil.rmtree(settings.QDRANT_PATH, ignore_errors=True)

def test_exact_search(client, db_session):
    # Add articles
    art1 = Article(
        id=1,
        source_id=1,
        title="RBI keeps interest rates unchanged",
        description="RBI Governor announced status quo",
        content="Rates are stable",
        url="http://x.com/rbi",
        content_hash="hash1",
        published_at=datetime.utcnow() - timedelta(days=2),
        ticker="RBI",
        company_name="Reserve Bank of India"
    )
    art2 = Article(
        id=2,
        source_id=1,
        title="Ola Electric IPO subscription opens",
        description="Ola IPO bid detail",
        content="Ola Electric IPO opens today",
        url="http://x.com/ola",
        content_hash="hash2",
        published_at=datetime.utcnow() - timedelta(hours=2),
        ticker="OLAELEC",
        company_name="Ola Electric Limited"
    )
    
    db_session.add_all([art1, art2])
    db_session.commit()
    
    # Search by query string
    response = client.get("/api/news/search?q=RBI")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["title"] == "RBI keeps interest rates unchanged"
    
    # Search by ticker
    response = client.get("/api/news/search?company=OLAELEC")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["ticker"] == "OLAELEC"
    
    # Search by date format
    today_str = datetime.utcnow().strftime("%Y-%m-%d")
    response = client.get(f"/api/news/search?date={today_str}")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == 2

def test_semantic_search(client, db_session):
    with mock.patch("backend.app.main.get_embedding") as mock_embed:
        mock_embed.return_value = [0.1, 0.2, 0.3, 0.4]
        
        # Upsert vector in Qdrant
        upsert_article_vector(
            article_id=10,
            vector=[0.1, 0.2, 0.3, 0.4],
            payload={"title": "Nifty reaches all time high", "region": "IN"}
        )
        
        # Add article in PG
        art = Article(
            id=10,
            source_id=1,
            title="Nifty reaches all time high",
            description="Nifty hits high",
            content="Record high",
            url="http://x.com/nifty",
            content_hash="hash3",
            published_at=datetime.utcnow()
        )
        db_session.add(art)
        db_session.commit()
        
        # Test semantic search endpoint
        response = client.get("/api/news/semantic-search?query=Nifty")
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["title"] == "Nifty reaches all time high"
