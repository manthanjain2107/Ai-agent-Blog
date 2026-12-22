import pytest
from datetime import datetime
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
settings.QDRANT_PATH = "./test_admin_phase1_qdrant"
settings.QDRANT_COLLECTION = "test_admin_phase1_collection"

from backend.app.db.session import Base, get_db
from backend.app.db.models import (
    AdminUser, PublishedArticle, ArticleVersion, PublicationSource,
    Category, Company, Event, Article, Source
)
from backend.app.main import app, run_top20_autogen_task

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

    # Seed core metadata
    cat = Category(id=1, name="Economy", slug="economy")
    comp = Company(id=1, name="Tata Steel", ticker="TATASTEEL", exchange="NSE", sector="Metals")
    src = Source(id=1, name="Reuters", source_type="rss", base_url="https://reuters.com", is_active=True)
    db.add_all([cat, comp, src])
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


# --- 1. Anti-Repetition & Queue Exclusion Tests ---

def test_anti_repetition_excludes_written_event_from_top_and_raw_feeds(client, db_session):
    db = db_session

    today = datetime.utcnow().date()
    # Event 1: Has been generated/written into PublishedArticle
    ev1 = Event(
        id=101,
        title="RBI Monetary Policy Rate Announcement",
        event_type="POLICY_TREATY",
        event_date=today,
        importance_score=95.0,
        status="active",
        created_at=datetime.utcnow()
    )
    # Event 2: Fresh, unwritten event
    ev2 = Event(
        id=102,
        title="Infosys Signs Major Cloud Pact",
        event_type="MA",
        event_date=today,
        importance_score=85.0,
        status="active",
        created_at=datetime.utcnow()
    )
    db.add_all([ev1, ev2])
    db.flush()

    art1 = Article(
        id=201,
        source_id=1,
        event_id=101,
        title="RBI leaves repo rate unchanged at 6.5%",
        url="https://reuters.com/rbi-rate",
        content_hash="hash_rbi_201",
        published_at=datetime.utcnow(),
        created_at=datetime.utcnow(),
        status="clustered"
    )
    art2 = Article(
        id=202,
        source_id=1,
        event_id=102,
        title="Infosys announces strategic alliance",
        url="https://reuters.com/infosys-pact",
        content_hash="hash_infy_202",
        published_at=datetime.utcnow(),
        created_at=datetime.utcnow(),
        status="clustered"
    )
    db.add_all([art1, art2])
    db.flush()

    # Link Event 1 to a PublishedArticle
    pub1 = PublishedArticle(
        id=501,
        title="Deep Analysis: RBI Repo Rate Stance",
        slug="rbi-repo-rate-stance",
        summary="RBI maintains status quo.",
        content="![Hero](/static/images/banner1.jpg)\n\nDetailed monetary report.",
        category_id=1,
        status="pending_review"
    )
    db.add(pub1)
    db.flush()

    pub_src = PublicationSource(
        publication_id=pub1.id,
        source_article_id=art1.id,
        source_url=art1.url,
        source_name="Reuters",
        source_type="news"
    )
    db.add(pub_src)
    db.commit()

    # 1. Check /api/news/top -> ev1 must be excluded, ev2 must be present
    res_top = client.get("/api/news/top")
    assert res_top.status_code == 200
    top_events = res_top.json()
    top_event_ids = [e["event_id"] for e in top_events]
    assert 101 not in top_event_ids, "Written Event 101 must be excluded from top news queue"
    assert 102 in top_event_ids, "Unwritten Event 102 must appear in top news queue"

    # 2. Check /api/news/raw-today -> art1 must be excluded, art2 must be present
    res_raw = client.get("/api/news/raw-today")
    assert res_raw.status_code == 200
    raw_articles = res_raw.json()
    raw_article_ids = [a["id"] for a in raw_articles]
    assert 201 not in raw_article_ids, "Written Article 201 must be excluded from raw news feed"
    assert 202 in raw_article_ids, "Unwritten Article 202 must appear in raw news feed"


def test_post_event_blog_duplicate_guard(client, db_session):
    db = db_session
    today = datetime.utcnow().date()
    ev = Event(id=103, title="Larsen & Toubro Wins Infrastructure Order", event_type="ORDER_WIN", event_date=today, importance_score=80.0)
    db.add(ev)
    db.flush()

    art = Article(
        id=203, 
        source_id=1, 
        event_id=103, 
        title="L&T Order Win", 
        url="https://reuters.com/lt",
        content_hash="hash_lt_203",
        published_at=datetime.utcnow()
    )
    db.add(art)
    db.flush()

    pub = PublishedArticle(
        id=502,
        title="L&T Order Analysis",
        slug="analysis-103-lt",
        summary="L&T infra deal.",
        content="Draft content",
        category_id=1,
        status="pending_review"
    )
    db.add(pub)
    db.flush()

    db.add(PublicationSource(
        publication_id=pub.id,
        source_article_id=art.id,
        source_url=art.url,
        source_name="Reuters",
        source_type="news"
    ))
    db.commit()

    # Post event blog on already generated event should return status 'already_exists'
    res = client.post(f"/api/news/events/{ev.id}/blog")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "already_exists"
    assert data["slug"] == "analysis-103-lt"
    assert "already been generated" in data["message"]


# --- 2. Admin Pending Blogs, Approval & Rejection Tests ---

def test_admin_pending_blogs_lifecycle(client, db_session):
    db = db_session
    pub = PublishedArticle(
        id=601,
        title="Adani Green Energy Expansion",
        slug="adani-green-expansion",
        summary="Solar capacity increase.",
        content="![Adani Solar](/static/images/solar.jpg)\n\nFull analysis.",
        category_id=1,
        status="pending_review"
    )
    db.add(pub)
    db.commit()

    # 1. Fetch pending blogs
    res_pending = client.get("/api/admin/blogs/pending")
    assert res_pending.status_code == 200
    blogs = res_pending.json()
    assert len(blogs) == 1
    assert blogs[0]["id"] == 601
    assert blogs[0]["hero_image"] == "/static/images/solar.jpg"
    assert blogs[0]["category_name"] == "Economy"
    assert blogs[0]["version"] == 1

    # 2. Reject draft
    res_reject = client.post("/api/admin/blogs/601/reject")
    assert res_reject.status_code == 200
    db.refresh(pub)
    assert pub.status == "rejected"

    # Pending list should now be empty
    assert len(client.get("/api/admin/blogs/pending").json()) == 0

    # Reset to pending_review and test Approve
    pub.status = "pending_review"
    db.commit()

    res_approve = client.post("/api/admin/blogs/601/approve")
    assert res_approve.status_code == 200
    db.refresh(pub)
    assert pub.status == "published"
    assert pub.published_at is not None
    assert pub.approved_at is not None


# --- 3. Hero Image Regeneration API ---

def test_regenerate_hero_image(client, db_session):
    db = db_session
    pub = PublishedArticle(
        id=701,
        title="Tata Motors EV Production Ramp",
        slug="tata-motors-ev",
        summary="EV battery manufacturing expansion.",
        content="![Old Banner](/static/images/old_banner.jpg)\n\nAutomotive report.",
        category_id=1,
        status="pending_review"
    )
    db.add(pub)
    db.commit()

    with patch("backend.app.services.visual_agent.generate_blog_banner") as mock_banner:
        mock_banner.return_value = "/static/images/new_ev_banner.jpg"

        res = client.post(
            "/api/admin/blogs/701/regenerate-image",
            json={"custom_subject": "electric car assembly line in modern high-tech factory"}
        )

        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "success"
        assert data["image_url"] == "/static/images/new_ev_banner.jpg"

        db.refresh(pub)
        assert "/static/images/new_ev_banner.jpg" in pub.content
        assert "/static/images/old_banner.jpg" not in pub.content


# --- 4. Admin Feedback & Blog Regeneration API ---

def test_regenerate_blog_with_feedback(client, db_session):
    db = db_session
    today = datetime.utcnow().date()
    ev = Event(id=801, title="Coal India Production Report", event_type="EARNINGS", event_date=today, importance_score=75.0)
    db.add(ev)
    db.flush()

    art = Article(
        id=802, 
        source_id=1, 
        event_id=801, 
        title="Coal India Dispatches", 
        url="https://reuters.com/coal",
        content_hash="hash_coal_802",
        published_at=datetime.utcnow()
    )
    db.add(art)
    db.flush()

    pub = PublishedArticle(
        id=803,
        title="Coal India Overview",
        slug="coal-india-overview",
        summary="Monthly dispatch numbers.",
        content="v1 initial draft content",
        category_id=1,
        status="pending_review"
    )
    db.add(pub)
    db.flush()

    v1 = ArticleVersion(published_article_id=pub.id, version=1, content="v1 initial draft content", status_snapshot="pending_review")
    pub_src = PublicationSource(publication_id=pub.id, source_article_id=art.id, source_url=art.url, source_name="Reuters", source_type="news")
    db.add_all([v1, pub_src])
    db.commit()

    with patch("backend.app.main.regenerate_event_blog") as mock_regen:
        mock_regen.return_value = {
            "published_article_id": 803,
            "version": 2,
            "title": "Coal India Dispatches: Margin Expansion Deep Dive",
            "slug": "coal-india-overview",
            "content": "![Hero](/static/images/coal.jpg)\n\n## Deep Dive into Dispatch Volume\nRevised with admin directive.",
            "status": "pending_review"
        }

        res = client.post(
            "/api/admin/blogs/803/regenerate",
            json={"admin_feedback": "Focus specifically on domestic vs export realization margins"}
        )

        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "success"
        assert "regenerated with editorial feedback" in data["message"]
        assert data["data"]["version"] == 2


# --- 5. Auto-Generate Top 20 Pipeline Endpoint ---

def test_auto_generate_top20_endpoint(client):
    with patch("backend.app.main.run_top20_autogen_task") as mock_task:
        res = client.post("/api/admin/pipeline/auto-generate-top20")
        assert res.status_code == 200
        data = res.json()
        assert data["status"] == "queued"
        assert "Top 20 unwritten events" in data["message"]


def test_serve_admin_dashboard_route(client):
    res = client.get("/admin")
    assert res.status_code == 200
    assert "html" in res.headers.get("content-type", "")

def test_update_blog_content_inline(client, db_session):
    db = db_session
    pub = PublishedArticle(
        id=901,
        title="Initial Draft Title",
        slug="initial-draft-title",
        summary="Initial summary.",
        content="Initial content line.",
        category_id=1,
        status="pending_review"
    )
    db.add(pub)
    db.commit()

    res = client.put(
        "/api/admin/blogs/901",
        json={
            "title": "Edited Editorial Title",
            "summary": "Edited summary text.",
            "content": "Updated content with corrected financial figures."
        }
    )

    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "success"
    assert data["data"]["title"] == "Edited Editorial Title"
    assert data["data"]["version"] == 2

    db.refresh(pub)
    assert pub.title == "Edited Editorial Title"
    assert pub.content == "Updated content with corrected financial figures."

