import pytest
from datetime import datetime
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.config import settings
settings.QDRANT_PATH = "./test_admin_qdrant"
settings.QDRANT_COLLECTION = "test_admin_collection"

from backend.app.db.session import Base, get_db
from backend.app.db.models import AdminUser, PublishedArticle, ArticleVersion, Category
from backend.app.services.security import hash_password, create_access_token
from backend.app.main import app

# Database Setup for tests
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
    
    # Seed Category
    db.add(Category(id=1, name="Economy", slug="economy"))
    
    # Seed Admin User
    hashed = hash_password("test_pass_123")
    db.add(AdminUser(id=1, email="test_admin@fintrade.ai", password_hash=hashed, name="Test Admin", is_active=True))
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

def test_login_flow(client):
    # 1. Invalid login
    res_fail = client.post("/api/auth/login-json", json={"email": "test_admin@fintrade.ai", "password": "wrongpassword"})
    assert res_fail.status_code == 400
    assert "Incorrect email" in res_fail.json()["detail"]
    
    # 2. Valid login
    res_ok = client.post("/api/auth/login-json", json={"email": "test_admin@fintrade.ai", "password": "test_pass_123"})
    assert res_ok.status_code == 200
    data = res_ok.json()
    assert "access_token" in data
    assert data["token_type"] == "bearer"

def test_protected_routes(client, db_session):
    db = db_session
    # Seed an article
    art = PublishedArticle(
        id=1,
        title="Test Article Title",
        slug="test-article-title",
        content="Original content.",
        category_id=1,
        status="draft"
    )
    db.add(art)
    db.commit()
    
    # Seed initial version snapshot
    ver = ArticleVersion(
        published_article_id=1,
        version=1,
        content="Original content.",
        status_snapshot="draft"
    )
    db.add(ver)
    db.commit()
    
    # 1. Request article without authentication
    res_no_auth = client.get("/api/admin/articles/1")
    assert res_no_auth.status_code == 401
    
    # Generate token
    token = create_access_token(data={"sub": "test_admin@fintrade.ai"})
    headers = {"Authorization": f"Bearer {token}"}
    
    # 2. Retrieve article with auth
    res_auth = client.get("/api/admin/articles/1", headers=headers)
    assert res_auth.status_code == 200
    assert res_auth.json()["title"] == "Test Article Title"
    
    # 3. Update article (should create version 2)
    res_put = client.put("/api/admin/articles/1", headers=headers, json={"title": "Updated Title", "content": "Updated content."})
    assert res_put.status_code == 200
    assert res_put.json()["status"] == "updated"
    assert res_put.json()["version"] == 2
    
    # Verify DB update
    db.close()
    db = TestingSessionLocal()
    updated_art = db.query(PublishedArticle).filter_by(id=1).first()
    assert updated_art.content == "Updated content."
    assert updated_art.title == "Updated Title"
    
    # Check versions list
    res_vers = client.get("/api/admin/articles/1/versions", headers=headers)
    assert res_vers.status_code == 200
    versions = res_vers.json()
    assert len(versions) == 2
    assert versions[0]["version"] == 2  # Ordered desc
    
    # 4. Restore version 1
    v1_id = versions[1]["id"]
    res_restore = client.post(f"/api/admin/articles/1/versions/{v1_id}/restore", headers=headers)
    assert res_restore.status_code == 200
    assert res_restore.json()["status"] == "restored"
    
    # Verify content was restored
    db.close()
    db = TestingSessionLocal()
    restored_art = db.query(PublishedArticle).filter_by(id=1).first()
    assert restored_art.content == "Original content."

def test_article_lifecycle_workflow(client, db_session):
    db = db_session
    art = PublishedArticle(id=2, title="Story Title", slug="story-title", content="Story content.", category_id=1, status="draft")
    db.add(art)
    db.commit()
    
    token = create_access_token(data={"sub": "test_admin@fintrade.ai"})
    headers = {"Authorization": f"Bearer {token}"}
    
    # 1. Approve
    res_app = client.post("/api/admin/articles/2/approve", headers=headers)
    assert res_app.status_code == 200
    
    db.close()
    db = TestingSessionLocal()
    assert db.query(PublishedArticle).filter_by(id=2).first().status == "approved"
    
    # 2. Publish
    res_pub = client.post("/api/admin/articles/2/publish", headers=headers)
    assert res_pub.status_code == 200
    assert "url" in res_pub.json()
    
    db.close()
    db = TestingSessionLocal()
    published_art = db.query(PublishedArticle).filter_by(id=2).first()
    assert published_art.status == "published"
    assert published_art.published_url is not None
    
    # 3. Reject
    res_rej = client.post("/api/admin/articles/2/reject", headers=headers)
    assert res_rej.status_code == 200
    
    db.close()
    db = TestingSessionLocal()
    assert db.query(PublishedArticle).filter_by(id=2).first().status == "rejected"
