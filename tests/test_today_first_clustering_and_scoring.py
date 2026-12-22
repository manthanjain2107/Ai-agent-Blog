import pytest
from datetime import datetime, timedelta
from unittest.mock import MagicMock
from backend.app.services.ranker import calculate_event_score
from backend.app.services.event_clusterer import cluster_article_event
from backend.app.sources.orchestrator import get_pipeline_status, pipeline_tracker
from backend.app.db.models import Event, Article, Source, Company

def test_pipeline_status_reporting():
    """Verify get_pipeline_status returns accurate dictionary schema."""
    status = get_pipeline_status()
    assert isinstance(status, dict)
    assert "is_running" in status
    assert "stage" in status
    assert "stage_message" in status
    assert "articles_found" in status
    assert "articles_processed" in status

def test_rate_decision_deterministic_floor():
    """Central bank rate decisions (FOMC / RBI MPC / Repo rate) must never drop below 95.0."""
    db = MagicMock()
    ev = Event(id=1, title="RBI Monetary Policy Committee Update")
    art = Article(
        id=101,
        title="RBI leaves repo rate unchanged at 6.5%, maintains stance on inflation",
        description="The Monetary policy committee decided to keep policy rates unchanged.",
        market_impact_score=0.4, # artificially low to test override
        novelty_score=0.3,
        significance_score=0.3,
        published_at=datetime.utcnow() - timedelta(hours=10),
        source_id=1,
        source=Source(id=1, trust_score=0.8, source_type="news", connector_type="marketaux")
    )
    score = calculate_event_score(db, ev, [art])
    assert score >= 95.0, f"Expected critical floor >= 95.0, got {score}"

def test_regulatory_enforcement_deterministic_floor():
    """SEBI orders, ED raids, NCLT insolvency must floor at >= 92.0."""
    db = MagicMock()
    ev = Event(id=2, title="Enforcement Action")
    art = Article(
        id=102,
        title="SEBI issues ban on company promoters over insider trading probe",
        description="Market regulator bars entities for 2 years and slaps penalty.",
        market_impact_score=0.4,
        novelty_score=0.4,
        significance_score=0.4,
        published_at=datetime.utcnow() - timedelta(hours=8),
        source_id=1,
        source=Source(id=1, trust_score=0.8, source_type="news", connector_type="marketaux")
    )
    score = calculate_event_score(db, ev, [art])
    assert score >= 92.0, f"Expected critical floor >= 92.0, got {score}"

def test_mega_deal_and_sovereign_treaty_deterministic_floor():
    """₹1,000+ Crore bond issuances or tax treaties must floor at >= 90.0."""
    db = MagicMock()
    ev = Event(id=3, title="Debt Syndication")
    art = Article(
        id=103,
        title="SBI plans Rs 10,000 crore tier-2 bond issuance at 7.47% coupon",
        description="The state-run lender will raise capital via long-term debt.",
        market_impact_score=0.4,
        novelty_score=0.4,
        significance_score=0.4,
        published_at=datetime.utcnow() - timedelta(hours=12),
        source_id=1,
        source=Source(id=1, trust_score=0.8, source_type="news", connector_type="marketaux")
    )
    score = calculate_event_score(db, ev, [art])
    assert score >= 90.0, f"Expected floor >= 90.0, got {score}"

def test_official_source_trampoline():
    """Official regulator dispatches (RBI/SEBI/SEC) receive 100% trust, 90 cross-source and >= 88.0 floor."""
    db = MagicMock()
    ev = Event(id=4, title="Regulatory Notification")
    art = Article(
        id=104,
        title="Regulatory Prudential Norms Circular for Urban Cooperative Banks",
        description="Guidelines on capital adequacy framework.",
        market_impact_score=0.3,
        novelty_score=0.3,
        significance_score=0.3,
        published_at=datetime.utcnow() - timedelta(hours=5),
        source_id=2,
        source=Source(id=2, trust_score=1.0, source_type="official", connector_type="rbi_official")
    )
    score = calculate_event_score(db, ev, [art])
    assert score >= 88.0, f"Expected official source trampoline floor >= 88.0, got {score}"

def test_breaking_news_velocity_boost():
    """Scoops published < 90 minutes ago receive a +15 velocity boost."""
    db = MagicMock()
    ev = Event(id=5, title="Breaking News")
    
    art_fresh = Article(
        id=105,
        title="Mid-cap engineering firm bags ₹800 Cr defense contract",
        description="Exclusive order secured from Ministry of Defence.",
        market_impact_score=0.7,
        novelty_score=0.8,
        significance_score=0.7,
        published_at=datetime.utcnow() - timedelta(minutes=20), # 20 mins ago
        source_id=1,
        source=Source(id=1, trust_score=0.8, source_type="news", connector_type="rss")
    )
    
    art_older = Article(
        id=106,
        title="Mid-cap engineering firm bags ₹800 Cr defense contract",
        description="Exclusive order secured from Ministry of Defence.",
        market_impact_score=0.7,
        novelty_score=0.8,
        significance_score=0.7,
        published_at=datetime.utcnow() - timedelta(hours=5), # 5 hours ago
        source_id=1,
        source=Source(id=1, trust_score=0.8, source_type="news", connector_type="rss")
    )
    
    score_fresh = calculate_event_score(db, ev, [art_fresh])
    score_older = calculate_event_score(db, ev, [art_older])
    
    assert score_fresh > score_older, "Fresh breaking scoop must score higher than 5-hour old article"
    assert (score_fresh - score_older) >= 14.0, "Fresh breaking scoop should receive ~15 point boost"

def test_anchor_promotion_and_today_first_ownership():
    """When a fresh article arrives today matching an older event, promote headline, date, and timestamp."""
    db = MagicMock()
    
    # Mock existing event from 2 days ago
    old_event = Event(
        id=4798,
        title="Past Event Headline from Sept 15",
        event_date=(datetime.utcnow() - timedelta(days=2)).date(),
        event_time=datetime.utcnow() - timedelta(days=2),
        latest_update_at=datetime.utcnow() - timedelta(days=2),
        importance_score=70.0,
        source_count=1
    )
    
    # Candidate article already in db linked to event 4798
    candidate_art = Article(
        id=9000,
        title="Past Event Headline from Sept 15",
        published_at=datetime.utcnow() - timedelta(days=2),
        event_id=4798,
        article_type="general"
    )
    
    # New article arriving today (Sept 18)
    today_time = datetime.utcnow()
    new_art = Article(
        id=9183,
        title="Breaking Today: Major Developments in Corporate Restructuring",
        published_at=today_time,
        article_type="general"
    )
    
    # Mock db queries
    def query_filter_side_effect(*args, **kwargs):
        mock_q = MagicMock()
        mock_q.all.return_value = []
        return mock_q
        
    db.query.return_value.filter.side_effect = query_filter_side_effect
    
    # Filter by candidate id should return candidate_art, and filter by event_id returns old_event
    def filter_by_side_effect(**kwargs):
        mock_q = MagicMock()
        if "id" in kwargs:
            val = kwargs["id"]
            if val == candidate_art.id:
                mock_q.first.return_value = candidate_art
            elif val == old_event.id:
                mock_q.first.return_value = old_event
        return mock_q
        
    db.query.return_value.filter_by.side_effect = filter_by_side_effect
    
    # Mock search_similar_articles returning candidate
    candidate_match = MagicMock()
    candidate_match.id = candidate_art.id
    
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("backend.app.services.event_clusterer.search_similar_articles", lambda **kwargs: [candidate_match])
        mp.setattr("backend.app.services.event_clusterer.get_article_companies", lambda db, aid: set())
        mp.setattr("backend.app.services.event_clusterer.get_article_categories", lambda db, aid: set())
        
        event_id = cluster_article_event(db, new_art, embedding=[0.1]*768)
        
        assert event_id == old_event.id
        assert new_art.event_id == old_event.id
        # Check Anchor Promotion:
        assert old_event.latest_update_at >= today_time
        assert old_event.event_date == today_time.date()
        assert old_event.title == "Breaking Today: Major Developments in Corporate Restructuring"
        assert old_event.source_count == 2
        assert old_event.importance_score == 70.0
