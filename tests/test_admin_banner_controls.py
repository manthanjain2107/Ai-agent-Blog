import io
import pytest
from datetime import datetime
from fastapi.testclient import TestClient

from backend.app.main import app
from backend.app.db.session import get_db, SessionLocal
from backend.app.db.models import PublishedArticle, Category, Company
from backend.app.services.visual_agent import resolve_smart_fallback, CURATED_FALLBACK_IMAGES

@pytest.fixture
def client():
    return TestClient(app)

@pytest.fixture
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def test_resolve_smart_fallback_sectors():
    """Verify that financial sectors resolve to contextual images, not random candlestick charts."""
    # 1. IPO
    ipo_img = resolve_smart_fallback("Varmora Granito IPO opens today: Check GMP and subscription details")
    assert ipo_img == CURATED_FALLBACK_IMAGES["IPO"]
    assert "photo-1611974789855" not in ipo_img  # NOT the candlestick chart

    # 2. Ceramic / Tiles
    tile_img = resolve_smart_fallback("Varmora Granito Launches Ceramic Tile Product Expansion")
    assert tile_img == CURATED_FALLBACK_IMAGES["CERAMIC_TILES"]

    # 3. Steel / Metallurgy Manufacturing
    mfg_img = resolve_smart_fallback("Welspun Corp Secures Rs 1,300 Cr Order for Steel Tubular Line Pipes")
    assert mfg_img == CURATED_FALLBACK_IMAGES["MANUFACTURING"]

    # 4. Banking / Strike / Monetary policy
    bank_img = resolve_smart_fallback("Bank strike from Sept 28: Finance ministry meets PSB and RRB chiefs")
    assert bank_img == CURATED_FALLBACK_IMAGES["BANKING"]

    # 5. Tech / Semiconductor
    tech_img = resolve_smart_fallback("India Semiconductor Mission: New Silicon Fabrication Plant Approved")
    assert tech_img == CURATED_FALLBACK_IMAGES["TECH"]

    # 6. Corporate / Legal advisor
    corp_img = resolve_smart_fallback("Who is Harish Salve? N Chandrasekaran's legal adviser amid Tata Trusts row")
    assert corp_img == CURATED_FALLBACK_IMAGES["BOARDROOM"]

    # 7. Unmatched default
    default_img = resolve_smart_fallback("General Business Announcements for Monday")
    assert default_img == CURATED_FALLBACK_IMAGES["CORPORATE"]
    assert "photo-1611974789855" not in default_img

def test_admin_set_direct_image_url(client, db_session):
    """Test Approach 4: Setting a direct custom image URL on a blog draft."""
    cat = db_session.query(Category).first()
    if not cat:
        cat = Category(name="Test Markets", slug="test-markets")
        db_session.add(cat)
        db_session.commit()

    blog = PublishedArticle(
        title="Test Blog for Direct Image URL",
        slug="test-blog-direct-image-url",
        summary="Testing custom image URL override",
        content="![Old Image](https://images.unsplash.com/photo-old?w=1200)\n\n## Content paragraph",
        status="pending_review",
        category_id=cat.id,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow()
    )
    db_session.add(blog)
    db_session.commit()
    db_session.refresh(blog)

    custom_url = "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?w=1200"
    response = client.post(
        f"/api/admin/blogs/{blog.id}/regenerate-image",
        json={"custom_image_url": custom_url}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert data["image_url"] == custom_url

    # Verify database was updated
    db_session.refresh(blog)
    assert custom_url in blog.content
    assert "photo-old" not in blog.content

    # Cleanup
    db_session.delete(blog)
    db_session.commit()

def test_admin_upload_banner_file(client, db_session):
    """Test Approach 4: Direct file upload for blog hero banner."""
    cat = db_session.query(Category).first()
    if not cat:
        cat = Category(name="Test Markets", slug="test-markets")
        db_session.add(cat)
        db_session.commit()

    blog = PublishedArticle(
        title="Test Blog for Upload Banner",
        slug="test-blog-upload-banner",
        summary="Testing multipart banner upload",
        content="![Old Banner](https://images.unsplash.com/old)\n\nSome body text here.",
        status="pending_review",
        category_id=cat.id,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow()
    )
    db_session.add(blog)
    db_session.commit()
    db_session.refresh(blog)

    fake_image_bytes = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\xff\xff\xff\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;" * 10
    files = {"file": ("test_banner.png", io.BytesIO(fake_image_bytes), "image/png")}

    response = client.post(f"/api/admin/blogs/{blog.id}/upload-banner", files=files)
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "success"
    assert "/static/images/banner_upload_" in data["image_url"]

    # Verify database was updated
    db_session.refresh(blog)
    assert data["image_url"] in blog.content

    # Cleanup
    db_session.delete(blog)
    db_session.commit()
