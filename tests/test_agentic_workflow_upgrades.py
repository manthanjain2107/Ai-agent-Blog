import pytest
from backend.app.services.research.text_sanitizer import sanitize_feed_text
from backend.app.services.visual_agent import (
    extract_visual_concepts, 
    generate_blog_banner, 
    SUBGENRE_VISUAL_PROFILES, 
    CURATED_FALLBACK_IMAGES
)
from backend.app.services.blog_generator import (
    validate_evidence, 
    _get_dynamic_compliance_disclaimer,
    BlogState
)

# --- 1. OCR & Ingestion Sanitization Tests ---

def test_sanitize_feed_text_html_and_alt_attributes():
    raw_html = '<p>Strong quarterly results reported. <img src="chart.jpg" alt="LED TONER T chart showing revenue" /> Net profit grew 23%.</p>'
    cleaned = sanitize_feed_text(raw_html)
    assert "<p>" not in cleaned
    assert "</img>" not in cleaned
    assert "alt=" not in cleaned
    assert "LED TONER" not in cleaned
    assert "Net profit grew 23%" in cleaned

def test_sanitize_feed_text_photo_captions_and_byline():
    raw_snippet = "(Reuters) - Indian equities surged on Tuesday. [Photo: REUTERS/Danish Siddiqui] Trading volume doubled."
    cleaned = sanitize_feed_text(raw_snippet)
    assert "(Reuters) -" not in cleaned
    assert "[Photo:" not in cleaned
    assert "Indian equities surged on Tuesday." in cleaned
    assert "Trading volume doubled." in cleaned

def test_sanitize_feed_text_ocr_noise_tokens():
    raw_ocr = "Company announced a Soft Raise of ₹500 crore amid PRN NEWSWIRE 123 market chatter."
    cleaned = sanitize_feed_text(raw_ocr)
    assert "Soft Raise" not in cleaned
    assert "PRN NEWSWIRE" not in cleaned
    assert "Company announced a of ₹500 crore amid market chatter." in cleaned or "₹500 crore" in cleaned

def test_validate_evidence_scrubs_fact_values_and_metrics():
    mock_packet = {
        "current_facts": [
            {
                "metric": "Gross Revenue <img alt='graph'/>",
                "value": "₹1,200 crore (Reuters) - [Photo: Mint] LED TONER T",
                "period": "Q1",
                "source": "Exchange Filing"
            }
        ],
        "official_disclosures": [],
        "macro_context": None,
        "data_gaps": []
    }
    state = {
        "event_id": 1,
        "db_session": None,
        "research_packet": mock_packet,
        "evidence_pack": None,
        "analysis": None,
        "outline": None,
        "draft": None,
        "fact_checklist": None,
        "revision_count": 0,
        "quality_status": None,
        "warnings": None,
        "error": None,
        "published_article_id": None,
        "editorial_specs": None
    }
    out_state = validate_evidence(state)
    facts = out_state["evidence_pack"]["facts"]
    assert len(facts) >= 1
    f1 = facts["fact_001"]
    assert "<img" not in f1["metric"]
    assert "Reuters" not in f1["value"]
    assert "LED TONER" not in f1["value"]
    assert "₹1,200 crore" in f1["value"]


# --- 2. Visual Agent Context Alignment Tests ---

def test_extract_visual_concepts_ipo_subgenre():
    concepts = extract_visual_concepts(
        event_title="Annu Projects Files DRHP for ₹450 Crore IPO",
        company_name="Annu Projects",
        category_name="IPO",
        event_subgenre="IPO"
    )
    assert "oil" not in concepts.lower()
    assert any(k in concepts.lower() for k in ["stock exchange", "bell", "prospectus", "trading floor", "annu projects", "financial", "boardroom"])

def test_extract_visual_concepts_deterministic_subgenre_profile(monkeypatch):
    from backend.app.config import settings
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "mock_key")
    concepts = extract_visual_concepts(
        event_title="Generic Capital Offering Event",
        event_subgenre="IPO"
    )
    assert concepts == SUBGENRE_VISUAL_PROFILES["IPO"]
    assert "oil" not in concepts.lower()

def test_extract_visual_concepts_monetary_policy_subgenre(monkeypatch):
    from backend.app.config import settings
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "mock_key")
    concepts = extract_visual_concepts(
        event_title="RBI Conducts 7-Day VRRR Auction for ₹50,000 Crore",
        category_name="Monetary Policy",
        event_subgenre="MONEY_MARKET"
    )
    assert "oil" not in concepts.lower()
    assert any(k in concepts.lower() for k in ["central bank", "vault", "treasury", "securities", "monitors"])

def test_extract_visual_concepts_no_oil_fallback():
    # A generic corporate title that doesn't trigger any sector rule
    concepts = extract_visual_concepts(
        event_title="Consulting Firm Appoints New Managing Director",
        event_subgenre="APPOINTMENT"
    )
    assert "oil" not in concepts.lower()
    assert any(k in concepts.lower() for k in ["executive", "headquarters", "boardroom", "office"])

def test_generate_blog_banner_curated_fallback():
    # Even if pollinations fails or is bypassed, fallback must not be broken source.unsplash.com or oil
    ipo_banner = generate_blog_banner(
        event_title="Test IPO Event",
        event_subgenre="IPO"
    )
    assert "source.unsplash.com" not in ipo_banner


# --- 3. Dynamic Legal Disclaimer Tests ---

def test_dynamic_disclaimers_are_subgenre_specific():
    ipo_disc = _get_dynamic_compliance_disclaimer("IPO")
    ma_disc = _get_dynamic_compliance_disclaimer("MA")
    policy_disc = _get_dynamic_compliance_disclaimer("POLICY_TREATY")
    earnings_disc = _get_dynamic_compliance_disclaimer("EARNINGS")
    app_disc = _get_dynamic_compliance_disclaimer("APPOINTMENT")
    default_disc = _get_dynamic_compliance_disclaimer("GENERAL_FINANCE")

    # IPO mentions DRHP/RHP and GMP
    assert "DRHP/RHP" in ipo_disc
    assert "grey market" in ipo_disc.lower() or "gmp" in ipo_disc.lower()

    # M&A mentions merger/closing/antitrust
    assert "merger" in ma_disc.lower() or "transaction" in ma_disc.lower()

    # Policy mentions central banks or statistical bulletins
    assert "statistical bulletins" in policy_disc.lower() or "central banks" in policy_disc.lower()

    # Earnings mentions quarterly statements
    assert "quarterly statements" in earnings_disc.lower()

    # Appointment mentions corporate governance or board
    assert "corporate governance" in app_disc.lower() or "board" in app_disc.lower()

    # All disclaimers are distinct from each other
    disclaimers = [ipo_disc, ma_disc, policy_disc, earnings_disc, app_disc, default_disc]
    assert len(set(disclaimers)) == len(disclaimers)
