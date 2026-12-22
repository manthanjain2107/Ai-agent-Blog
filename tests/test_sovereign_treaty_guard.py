import pytest
from backend.app.services.blog_generator import (
    _is_policy_treaty_event,
    _is_corporate_event,
    determine_editorial_specs,
    _filter_relevant_facts,
    _apply_claim_discipline_and_softening
)

def test_sovereign_policy_treaty_detection():
    """Verify that sovereign tax treaty events are detected and NEVER misclassified as corporate events."""
    treaty_packet = {
        "event": {
            "id": 999,
            "title": "India Rewrites Tax Treaties With Mauritius, Singapore And Cyprus To Reclaim Power",
            "event_type": "Regulatory",
            "company_id": 42, # Even if an entity was auto-seeded
            "company": {"name": "Singapore Telecommunications Ltd", "ticker": "Z74"}
        }
    }
    
    assert _is_policy_treaty_event(treaty_packet) is True
    assert _is_corporate_event(treaty_packet) is False

def test_sovereign_editorial_specs_routing():
    """Verify that policy/treaty events receive POLICY_TREATY specs with zero stock chart or retail FAQs."""
    treaty_packet = {
        "event": {
            "title": "India Moves to Amend Bilateral Tax Treaties With Mauritius, Singapore and Cyprus",
            "event_type": "Tax & Regulatory",
            "company": {"name": "Singapore Telecommunications Ltd", "ticker": "Z74", "exchange": "SES"}
        }
    }
    evidence = {
        "facts": {
            "f1": {"metric": "FPI Equity Inflow", "value": "$4.2 billion"},
            "f2": {"metric": "DTAA Capital Gains Rate", "value": "15%"},
            "f3": {"metric": "Principal Purpose Test Clause", "value": "Article 13 Amendment"}
        }
    }
    
    specs = determine_editorial_specs(treaty_packet, evidence)
    assert specs["event_subgenre"] == "POLICY_TREATY"
    assert specs["form_factor"] == "ANALYTICAL_FEATURE"
    assert specs["include_stock_chart"] is False
    assert specs["chart_ticker"] is None
    assert specs["include_faqs"] is False
    assert specs["include_bull_bear"] is False
    assert specs["include_scenarios_risks"] is True

def test_relevant_facts_filter_strips_singtel_and_stock_metrics():
    """Verify that single-stock metrics and Singtel are purged from treaty evidence packs."""
    raw_evidence = {
        "facts": {
            "f1": {"metric": "FPI Flow Mauritius", "value": "$3.1 billion", "source": "SEBI"},
            "f2": {"metric": "Singtel Share Price", "value": "Stock traded at 4.51, 11.08% above 52-week low", "source": "YahooFinance"},
            "f3": {"metric": "Singtel Q3 Net Profit", "value": "9.5% rise in Q3 underlying profit", "source": "Reuters"},
            "f4": {"metric": "DTAA Capital Gains Rate", "value": "15%", "source": "CBDT Notification"}
        }
    }
    title = "India Rewrites Tax Treaties With Mauritius, Singapore And Cyprus"
    
    filtered = _filter_relevant_facts(raw_evidence, title)
    facts = filtered["facts"]
    
    # Singtel and stock metrics must be completely eliminated
    assert "f1" in facts
    assert "f4" in facts
    assert "f2" not in facts
    assert "f3" not in facts
    assert not any("singtel" in str(f.get("value", "")).lower() for f in facts.values())
    assert not any("share price" in str(f.get("metric", "")).lower() for f in facts.values())

def test_claim_softening_neutralizes_treaty_assumptions_without_hardcoding():
    """Verify that treaty claims are disciplined without injecting hardcoded IPO or automotive phrases."""
    draft = """
    ### Executive Briefing
    The policy shift plugs historical tax leakages and gives Indian tax authorities unilateral power.
    Furthermore, expanding capacity will directly compress competitors' market share.
    
    | Jurisdiction | Rate | Source |
    | :--- | :--- | :--- |
    | Mauritius | 15% | Livemint |
    | Singapore | 15% | msn.com |
    """
    
    refined = _apply_claim_discipline_and_softening(draft)
    
    # 1. Treaty overreach neutralized
    assert "plugs historical tax leakages" not in refined
    assert "expected to address historical tax leakage concerns" in refined
    assert "gives Indian tax authorities unilateral power" not in refined
    assert "expands regulatory oversight for Indian tax authorities" in refined
    
    # 2. No hardcoded IPO values injected
    assert "₹19" not in refined
    assert "₹84" not in refined
    assert "23%" not in refined
    
    # 3. No automotive jargon injected
    assert "automotive OEM adoption cycles" not in refined
    assert "specialized manufacturing" not in refined
    
    # 4. Table source cleaned
    assert "msn.com" not in refined
    assert "Exchange Disclosures & Regulatory Notifications" in refined
