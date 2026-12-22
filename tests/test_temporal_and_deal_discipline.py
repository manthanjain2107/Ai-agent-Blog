import pytest
from datetime import datetime
from backend.app.services.blog_generator import (
    _apply_claim_discipline_and_softening,
    generate_outline
)
from backend.app.services.research.research_graph import _extract_real_article_facts

def test_aggregator_names_purged_from_prose():
    """Verify that Marketaux, Finnhub, and msn.com are cleanly purged from body prose."""
    prose = """
    According to Marketaux financial data, the company's operating margin widened.
    Finnhub reports indicated that institutional inflows accelerated across Asian markets.
    Earlier coverage on msn.com noted that credit spreads narrowed.
    """
    cleaned = _apply_claim_discipline_and_softening(prose)
    assert "Marketaux" not in cleaned
    assert "Finnhub" not in cleaned
    assert "msn.com" not in cleaned
    assert "domestic financial press dispatches" in cleaned.lower() or "institutional press reports" in cleaned.lower()

def test_premature_deal_completion_softened():
    """Verify that ongoing/active bond or debt syndications are not claimed as already absorbed."""
    prose = """
    The successful pricing and absorption of the ₹10,000 crore bond issuance marks a turning point.
    Investors fully absorbed the commercial paper issue ahead of the weekend.
    """
    cleaned = _apply_claim_discipline_and_softening(prose)
    assert "The successful pricing and absorption" not in cleaned
    assert "investors fully absorbed" not in cleaned
    assert "planned debt issuance and prospective subscription" in cleaned or "institutional demand converged on" in cleaned

def test_robotic_jargon_de_roboting():
    """Verify that AI filler like 'macroeconomic crosscurrents' and 'corporate debt calibration strategies' are rephrased."""
    prose = """
    Companies are navigating macroeconomic crosscurrents through corporate debt calibration strategies.
    Management adopted a strategic liquidity recalibration across credit facilities.
    """
    cleaned = _apply_claim_discipline_and_softening(prose)
    assert "macroeconomic crosscurrents" not in cleaned
    assert "corporate debt calibration strategies" not in cleaned
    assert "strategic liquidity recalibration" not in cleaned
    assert "shifting interest rate and credit market conditions" in cleaned
    assert "structured balance-sheet financing and debt syndication" in cleaned

def test_deep_deal_parameter_extraction():
    """Verify that debt/bond syndication metrics are extracted by _extract_real_article_facts."""
    text = """
    State Bank of India is planning to issue 10-year Tier-2 bonds at an indicative coupon of 7.47% per annum.
    The offering comprises a base issue size of Rs 10,000 crore with a green shoe option of Rs 2,500 crore.
    The issue is arranged by Axis Bank, ICICI Bank, HDFC Bank, and Yes Bank.
    Bidding will close on September 24, 2026.
    """
    facts = _extract_real_article_facts(text, "debt_deal_test")
    
    metrics = {f.metric: f.value for f in facts}
    
    assert "Indicative Coupon / Pricing Yield" in metrics
    assert "7.47%" in metrics["Indicative Coupon / Pricing Yield"]
    
    assert "Base Issue Size" in metrics
    assert "10000" in metrics["Base Issue Size"] or "10,000" in metrics["Base Issue Size"]
    
    assert "Greenshoe / Oversubscription Option" in metrics
    assert "2500" in metrics["Greenshoe / Oversubscription Option"] or "2,500" in metrics["Greenshoe / Oversubscription Option"]
    
    assert "Syndicate Arranger Banks" in metrics
    assert "Axis Bank" in metrics["Syndicate Arranger Banks"]
    assert "HDFC Bank" in metrics["Syndicate Arranger Banks"]

    assert "Scheduled Bidding Closure Date" in metrics
    assert "September 24, 2026" in metrics["Scheduled Bidding Closure Date"]
