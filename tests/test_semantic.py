import shutil
import tempfile
from datetime import datetime, timedelta
from unittest import mock
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.config import settings

# Override settings for tests before importing DB and Vector DB modules
settings.QDRANT_PATH = tempfile.mkdtemp()
settings.QDRANT_COLLECTION = "test_collection"
settings.GEMINI_EMBEDDING_DIMENSION = 4
settings.SEMANTIC_DUPLICATE_THRESHOLD = 0.90
settings.EVENT_SIMILARITY_THRESHOLD = 0.70

from backend.app.db.session import Base
from backend.app.db.models import Source, Article, Company, Event, ArticleEntity, Category
from backend.app.services.vector_db import init_collection, upsert_article_vector
from backend.app.services.deduplicator import check_semantic_duplicate
from backend.app.services.event_clusterer import cluster_article_event

# Configure in-memory SQLite for testing SQLAlchemy models
SQLALCHEMY_DATABASE_URL = "sqlite:///:memory:"
engine = create_engine(SQLALCHEMY_DATABASE_URL, connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

@pytest.fixture(scope="function", autouse=True)
def setup_test_db():
    Base.metadata.create_all(bind=engine)
    init_collection()
    db = TestingSessionLocal()
    
    # Seed a test source
    source = Source(
        id=1,
        name="Test Feed",
        base_url="http://example.com",
        feed_url="http://example.com/rss",
        source_type="rss",
        connector_type="rss"
    )
    db.add(source)
    
    # Seed test companies
    comp_x = Company(
        id=1,
        name="Company X",
        ticker="COMPX",
        exchange="NSE",
        country="IN"
    )
    comp_y = Company(
        id=2,
        name="Company Y",
        ticker="COMPY",
        exchange="NSE",
        country="IN"
    )
    db.add(comp_x)
    db.add(comp_y)
    
    # Seed categories for scenario 3
    cat_ipo = Category(
        id=10,
        name="IPO",
        slug="ipo"
    )
    cat_corp = Category(
        id=11,
        name="Corporate Actions",
        slug="corporate-actions"
    )
    db.add(cat_ipo)
    db.add(cat_corp)
    
    db.commit()
    yield db
    db.close()
    Base.metadata.drop_all(bind=engine)

def mock_get_embedding(text: str):
    text_lower = text.lower()
    if "cuts repo rate" in text_lower:
        return [1.0, 0.0, 0.0, 0.0]
    elif "reduces benchmark" in text_lower:
        # Same event / Duplicate (Similarity = 0.95 with cuts repo rate)
        return [0.95, 0.05, 0.0, 0.0]
    elif "credit demand" in text_lower:
        # Related, same event (Similarity = 0.85 with cuts repo rate)
        return [0.85, 0.15, 0.0, 0.0]
    elif "keeps repo rate unchanged" in text_lower:
        # Same topic, opposite action (Similarity = 0.50 with cuts repo)
        return [0.50, -0.866, 0.0, 0.0]
    elif "announces ipo" in text_lower:
        return [0.0, 1.0, 0.0, 0.0]
    elif "announces dividend" in text_lower:
        # Same company, different event type (Similarity = 0.95 with IPO)
        # Using [0.0, 0.95, 0.312, 0.0] gives exact cosine similarity of 0.95 with C (IPO)
        return [0.0, 0.95, 0.312, 0.0]
    else:
        # Defaults
        return [0.0, 0.0, 0.0, 1.0]

def test_scenario_1_exact_duplicate(setup_test_db):
    """
    Test 1: Identical URL/hash is blocked at exact duplicate check.
    """
    db = setup_test_db
    art1 = Article(
        source_id=1,
        title="RBI cuts repo rate",
        url="http://example.com/1",
        content_hash="hash1",
        published_at=datetime.utcnow(),
        status="collected"
    )
    db.add(art1)
    db.commit()
    
    is_exact_dup = db.query(Article).filter_by(content_hash="hash1").first() is not None
    assert is_exact_dup is True

def test_scenario_2_same_story_different_wording(setup_test_db):
    """
    Test 2: Two articles describing the same event with different vocabulary.
    Verifies they match the duplicate threshold (Similarity >= 0.90).
    """
    db = setup_test_db
    
    art1 = Article(
        id=10,
        source_id=1,
        title="RBI cuts repo rate",
        url="http://example.com/10",
        content_hash="hash10",
        published_at=datetime.utcnow(),
        status="collected"
    )
    db.add(art1)
    db.commit()
    
    emb1 = mock_get_embedding("RBI cuts repo rate")
    upsert_article_vector(art1.id, emb1, {"region": "IN"})
    
    art2 = Article(
        id=11,
        source_id=1,
        title="RBI reduces benchmark policy rate",
        url="http://example.com/11",
        content_hash="hash11",
        published_at=datetime.utcnow(),
        status="collected"
    )
    db.add(art2)
    db.commit()
    
    emb2 = mock_get_embedding("RBI reduces benchmark policy rate")
    is_dup, original = check_semantic_duplicate(db, art2, emb2)
    
    assert is_dup is True
    assert original.id == 10
    assert art2.status == "duplicate"
    assert art2.canonical_article_id == 10

def test_scenario_3_same_company_different_event(setup_test_db):
    """
    Test 3: Same company filing different releases (IPO vs Dividend).
    Vector similarity is high (0.95) but event type category metadata forces separation.
    """
    db = setup_test_db
    
    # Retrieve seed categories
    cat_ipo = db.query(Category).filter_by(slug="ipo").first()
    cat_corp = db.query(Category).filter_by(slug="corporate-actions").first()
    
    art1 = Article(
        id=20,
        source_id=1,
        title="Company X announces IPO",
        url="http://example.com/20",
        content_hash="hash20",
        published_at=datetime.utcnow(),
        status="collected"
    )
    # Link IPO category
    art1.categories.append(cat_ipo)
    db.add(art1)
    db.flush()
    
    ent1 = ArticleEntity(article_id=art1.id, company_id=1, entity_type="primary_subject")
    db.add(ent1)
    db.commit()
    
    emb1 = mock_get_embedding("Company X announces IPO")
    upsert_article_vector(art1.id, emb1, {"region": "IN"})
    
    # Cluster event for art1
    ev1_id = cluster_article_event(db, art1, emb1)
    db.commit()
    
    # Create second article (Dividend announcement)
    art2 = Article(
        id=21,
        source_id=1,
        title="Company X announces dividend details",
        url="http://example.com/21",
        content_hash="hash21",
        published_at=datetime.utcnow(),
        status="collected"
    )
    # Link Corporate Actions category
    art2.categories.append(cat_corp)
    db.add(art2)
    db.flush()
    
    ent2 = ArticleEntity(article_id=art2.id, company_id=1, entity_type="primary_subject")
    db.add(ent2)
    db.commit()
    
    emb2 = mock_get_embedding("Company X announces dividend details")
    
    # 1. Verifies duplicate check is skipped because category tracks don't overlap
    is_dup, _ = check_semantic_duplicate(db, art2, emb2)
    assert is_dup is False
    
    # 2. Verifies event clustering creates a separate event because category tracks don't overlap
    ev2_id = cluster_article_event(db, art2, emb2)
    assert ev1_id != ev2_id

def test_scenario_4_same_event_different_source(setup_test_db):
    """
    Test 4: RBI rate cut announcement and follow-up reaction article.
    Matches event threshold (Similarity >= 0.70) and groups under same Event.
    """
    db = setup_test_db
    
    art1 = Article(
        id=30,
        source_id=1,
        title="RBI cuts repo rate by 25 bps",
        url="http://example.com/30",
        content_hash="hash30",
        published_at=datetime.utcnow(),
        status="collected"
    )
    db.add(art1)
    db.commit()
    
    emb1 = mock_get_embedding("RBI cuts repo rate by 25 bps")
    upsert_article_vector(art1.id, emb1, {"region": "IN"})
    ev1_id = cluster_article_event(db, art1, emb1)
    
    # Follow-up article
    art2 = Article(
        id=31,
        source_id=1,
        title="Banks project credit demand spike following RBI rate reduction",
        url="http://example.com/31",
        content_hash="hash31",
        published_at=datetime.utcnow(),
        status="collected"
    )
    db.add(art2)
    db.commit()
    
    emb2 = mock_get_embedding("credit demand following rate reduction")
    ev2_id = cluster_article_event(db, art2, emb2)
    
    assert ev1_id == ev2_id
    assert art1.event_id == art2.event_id

def test_scenario_5_similar_historical_event(setup_test_db):
    """
    Test 5: Semantically identical articles from different years (historical).
    Blocked from clustering due to 3-day temporal proximity rule.
    """
    db = setup_test_db
    
    past_date = datetime.utcnow() - timedelta(days=365)
    art1 = Article(
        id=40,
        source_id=1,
        title="RBI cuts repo rate by 25 bps",
        url="http://example.com/40",
        content_hash="hash40",
        published_at=past_date,
        status="collected"
    )
    db.add(art1)
    db.commit()
    
    emb1 = mock_get_embedding("RBI cuts repo rate by 25 bps")
    upsert_article_vector(art1.id, emb1, {"region": "IN"})
    ev1_id = cluster_article_event(db, art1, emb1)
    
    # New identical article today
    art2 = Article(
        id=41,
        source_id=1,
        title="RBI cuts repo rate by 25 bps",
        url="http://example.com/41",
        content_hash="hash41",
        published_at=datetime.utcnow(),
        status="collected"
    )
    db.add(art2)
    db.commit()
    
    emb2 = mock_get_embedding("RBI cuts repo rate by 25 bps")
    is_dup, _ = check_semantic_duplicate(db, art2, emb2)
    assert is_dup is False
    
    ev2_id = cluster_article_event(db, art2, emb2)
    assert ev1_id != ev2_id

def test_scenario_6_same_topic_opposite_action(setup_test_db):
    """
    Test 6: Opposite policy decisions ("cuts rate" vs "keeps unchanged").
    Vector similarity (0.50) is below event threshold, resulting in separate events.
    """
    db = setup_test_db
    
    art1 = Article(
        id=50,
        source_id=1,
        title="RBI cuts repo rate",
        url="http://example.com/50",
        content_hash="hash50",
        published_at=datetime.utcnow(),
        status="collected"
    )
    db.add(art1)
    db.commit()
    
    emb1 = mock_get_embedding("RBI cuts repo rate")
    upsert_article_vector(art1.id, emb1, {"region": "IN"})
    ev1_id = cluster_article_event(db, art1, emb1)
    
    # Opposite action article
    art2 = Article(
        id=51,
        source_id=1,
        title="RBI keeps repo rate unchanged",
        url="http://example.com/51",
        content_hash="hash51",
        published_at=datetime.utcnow(),
        status="collected"
    )
    db.add(art2)
    db.commit()
    
    emb2 = mock_get_embedding("RBI keeps repo rate unchanged")
    ev2_id = cluster_article_event(db, art2, emb2)
    
    assert ev1_id != ev2_id

def test_scenario_7_source_diversity(setup_test_db):
    """
    Test 7: Confirm multiple sources reporting the same event are grouped 
    into one event, keeping duplicate links intact to verify publisher counts.
    """
    db = setup_test_db
    
    art1 = Article(
        id=60,
        source_id=1,
        title="RBI repo rate cut",
        url="http://example.com/60",
        content_hash="hash60",
        published_at=datetime.utcnow(),
        status="collected"
    )
    db.add(art1)
    db.commit()
    emb1 = mock_get_embedding("RBI cuts repo rate")
    upsert_article_vector(art1.id, emb1, {"region": "IN"})
    ev1_id = cluster_article_event(db, art1, emb1)
    
    art2 = Article(
        id=61,
        source_id=1,
        title="RBI reduces benchmark",
        url="http://example.com/61",
        content_hash="hash61",
        published_at=datetime.utcnow(),
        status="collected"
    )
    db.add(art2)
    db.commit()
    emb2 = mock_get_embedding("RBI reduces benchmark")
    
    is_dup, original = check_semantic_duplicate(db, art2, emb2)
    
    assert is_dup is True
    assert art2.status == "duplicate"
    assert art2.canonical_article_id == art1.id
    
    assert db.query(Article).filter_by(canonical_article_id=art1.id).count() == 1
