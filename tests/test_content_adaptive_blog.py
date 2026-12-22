import pytest
from backend.app.services.blog_generator import determine_editorial_specs, quality_gate, BlogState

def test_paragraphic_dispatch_for_sparse_or_routine_news():
    """
    Test that routine announcements or breaking stories with sparse facts
    are routed to PARAGRAPHIC_DISPATCH with zero tables, zero flowcharts, and zero bull/bear splits.
    """
    packet = {
        "event": {
            "title": "Tata Power appoints Dr. Rajesh Verma as executive director to head clean energy",
            "description": "The board has approved the appointment effective October 1.",
            "event_type": "Corporate Governance",
            "company": {
                "name": "Tata Power",
                "ticker": "TATAPOWER",
                "exchange": "NSE"
            }
        }
    }
    evidence = {
        "facts": {
            "fact_001": {"metric": "Tenure", "value": "5 years", "source": "BSE"},
            "fact_002": {"metric": "Effective Date", "value": "October 1", "source": "BSE"}
        }
    }
    
    specs = determine_editorial_specs(packet, evidence)
    
    assert specs["form_factor"] == "PARAGRAPHIC_DISPATCH"
    assert specs["include_table"] is False
    assert specs["include_flowchart"] is False
    assert specs["include_bull_bear"] is False
    assert specs["include_faqs"] is False
    assert specs["include_stock_chart"] is True  # Tata Power is an active listed stock
    assert specs["chart_ticker"] == "NSE:TATAPOWER"

def test_unlisted_ipo_event_has_no_stock_chart_and_gated_flowchart():
    """
    Test that pre-listing IPOs:
    1. Route to TRANSACTION_DOSSIER.
    2. Never inject a stock chart (company is not yet publicly traded).
    3. Never inject a flowchart if it is an asset-light exchange or tech company.
    """
    packet = {
        "event": {
            "title": "NSE set to launch ₹10,000 Cr IPO purely via Offer for Sale",
            "description": "National Stock Exchange files draft red herring prospectus for secondary share sale.",
            "event_type": "IPO",
            "company": {
                "name": "National Stock Exchange of India",
                "ticker": None,
                "exchange": "NSE"
            }
        }
    }
    evidence = {
        "facts": {
            "fact_001": {"metric": "Issue Size", "value": "₹10,000 Cr", "source": "SEBI"},
            "fact_002": {"metric": "Structure", "value": "100% Offer for Sale", "source": "SEBI"},
            "fact_003": {"metric": "Price Band", "value": "₹1,700 - ₹1,785", "source": "SEBI"},
            "fact_004": {"metric": "Implied Valuation", "value": "₹4.5 Lakh Cr", "source": "SEBI"}
        }
    }
    
    specs = determine_editorial_specs(packet, evidence)
    
    assert specs["form_factor"] == "TRANSACTION_DOSSIER"
    assert specs["event_subgenre"] == "IPO"
    assert specs["include_table"] is True  # 4 verified filing parameters
    assert specs["include_stock_chart"] is False  # Pre-IPO cannot have active stock chart!
    assert specs["chart_ticker"] is None
    # For a financial exchange (asset-light / fintech), flowchart is omitted to prevent manufacturing hallucination
    assert specs["include_flowchart"] is False

def test_listed_earnings_event_has_evidence_gated_table_and_no_flowchart():
    """
    Test that listed earnings events:
    1. Route to QUANTITATIVE_DOSSIER.
    2. Include tables for multi-period metrics.
    3. Do NOT include flowcharts (earnings need numbers, not process diagrams).
    4. Enable verified stock chart for listed company.
    """
    packet = {
        "event": {
            "title": "Infosys Q1 Net Profit Rises 7.1% to ₹6,368 Cr, Guidance Raised",
            "description": "Strong cloud demand drives revenue growth.",
            "event_type": "Corporate Earnings",
            "company": {
                "name": "Infosys Ltd",
                "ticker": "INFY",
                "exchange": "NSE"
            }
        }
    }
    evidence = {
        "facts": {
            "fact_001": {"metric": "Revenue", "value": "₹39,315 Cr", "source": "NSE"},
            "fact_002": {"metric": "Net Profit", "value": "₹6,368 Cr", "source": "NSE"},
            "fact_003": {"metric": "Operating Margin", "value": "21.1%", "source": "NSE"}
        }
    }
    
    specs = determine_editorial_specs(packet, evidence)
    
    assert specs["form_factor"] == "QUANTITATIVE_DOSSIER"
    assert specs["event_subgenre"] == "EARNINGS"
    assert specs["include_table"] is True
    assert specs["include_flowchart"] is False
    assert specs["include_bull_bear"] is True
    assert specs["include_stock_chart"] is True
    assert specs["chart_ticker"] == "NSE:INFY"

def test_quality_gate_catches_valuation_error_on_ofs():
    """
    Test that quality gate flags 'post-money valuation' when the event is an Offer for Sale.
    """
    state: BlogState = {
        "event_id": 101,
        "db_session": None,
        "research_packet": {
            "event": {
                "title": "NSE IPO 100% Offer for Sale",
                "description": "Secondary divestment by existing institutional shareholders.",
                "company": {"name": "NSE"}
            }
        },
        "evidence_pack": {"facts": {}},
        "analysis": None,
        "outline": {"title": "NSE IPO Analysis"},
        "draft": "The issue will peg the company at a post-money valuation of ₹4.5 lakh crore.",
        "claims": [],
        "fact_checklist": [],
        "revision_count": 0,
        "quality_status": None,
        "warnings": [],
        "error": None,
        "published_article_id": None,
        "editorial_specs": None
    }
    
    res = quality_gate(state)
    assert res["quality_status"] == "needs_review"
    assert any("post-money valuation" in w for w in res["warnings"])

def test_quality_gate_catches_flowchart_contradiction_for_financial_firm():
    """
    Test that quality gate flags a manufacturing flowchart applied to a financial/exchange firm.
    """
    state: BlogState = {
        "event_id": 102,
        "db_session": None,
        "research_packet": {
            "event": {
                "title": "BSE Trading Volume Expansion",
                "company": {"name": "BSE Securities Exchange"}
            }
        },
        "evidence_pack": {"facts": {}},
        "analysis": None,
        "outline": {"title": "BSE Report"},
        "draft": """
        ```mermaid
        graph TD
            A[Capital] --> B[Enhanced Manufacturing Efficiency]
        ```
        """,
        "claims": [],
        "fact_checklist": [],
        "revision_count": 0,
        "quality_status": None,
        "warnings": [],
        "error": None,
        "published_article_id": None,
        "editorial_specs": None
    }
    
    res = quality_gate(state)
    assert res["quality_status"] == "needs_review"
    assert any("manufacturing flowchart" in w for w in res["warnings"])

def test_quality_gate_catches_unattributed_consensus():
    """
    Test that quality gate flags 'brokerages remain highly bullish' when no named institution is in evidence.
    """
    state: BlogState = {
        "event_id": 103,
        "db_session": None,
        "research_packet": {"event": {"title": "Stock Rally"}},
        "evidence_pack": {"facts": {"f1": {"metric": "Price", "value": "100"}}},
        "analysis": None,
        "outline": {"title": "Stock Rally"},
        "draft": "Shares surged as brokerages remain highly bullish on future earnings prospects.",
        "claims": [],
        "fact_checklist": [],
        "revision_count": 0,
        "quality_status": None,
        "warnings": [],
        "error": None,
        "published_article_id": None,
        "editorial_specs": None
    }
    
    res = quality_gate(state)
    assert res["quality_status"] == "needs_review"
    assert any("Attribution Error" in w for w in res["warnings"])

def test_coforge_leadership_is_pure_dispatch_without_faqs_or_tables():
    """
    Test that Event 4190 (Coforge hiring Egon Zehnder to appoint independent director / chair)
    is strictly routed to PARAGRAPHIC_DISPATCH with 0 tables, 0 flowcharts, 0 bull/bear, and 0 FAQs.
    """
    packet = {
        "event": {
            "title": "Coforge Hires Egon Zehnder to Appoint Independent Director and New Board Chair",
            "description": "The IT solutions provider has mandated executive search firm Egon Zehnder to identify board leadership.",
            "event_type": "Corporate Governance",
            "company": {
                "name": "Coforge",
                "ticker": "COFORGE",
                "exchange": "NSE"
            }
        }
    }
    evidence = {
        "facts": {
            "fact_001": {"metric": "Mandate", "value": "Board Chair and Independent Director search", "source": "NSE Filing"},
            "fact_002": {"metric": "Partner Firm", "value": "Egon Zehnder", "source": "Press Release"}
        }
    }
    
    specs = determine_editorial_specs(packet, evidence)
    
    assert specs["form_factor"] == "PARAGRAPHIC_DISPATCH"
    assert specs["event_subgenre"] == "APPOINTMENT"
    assert specs["include_table"] is False
    assert specs["include_flowchart"] is False
    assert specs["include_bull_bear"] is False
    assert specs["include_faqs"] is False
    assert specs["include_stock_chart"] is True  # Coforge is an active listed NSE stock
    assert specs["chart_ticker"] == "NSE:COFORGE"


def test_gmp_financial_math_calculation():
    """
    Test that _calculate_gmp_financial_math computes absolute rupee premium
    and injects it into the evidence pack.
    """
    from backend.app.services.blog_generator import _calculate_gmp_financial_math
    
    evidence = {
        "facts": {
            "fact_001": {"metric": "Price Band", "value": "₹80 to ₹84 per share", "source": "RHP Filing"},
            "fact_002": {"metric": "Grey Market Premium", "value": "23%", "source": "Unofficial Market"}
        }
    }
    
    res_evidence = _calculate_gmp_financial_math(evidence)
    facts = res_evidence["facts"]
    
    calc_fact = next((f for f in facts.values() if "Grey Market Premium" in f.get("metric", "") and "₹19" in f.get("value", "")), None)
    assert calc_fact is not None
    assert "₹19" in calc_fact["value"]
    assert "₹84" in calc_fact["value"]
    assert "23" in calc_fact["value"]


def test_source_hierarchy_cleans_aggregators_and_unofficial_sources():
    """
    Test that _clean_publisher_name normalizes aggregators and unofficial sentiment sources.
    """
    from backend.app.services.blog_generator import _clean_publisher_name
    
    # 1. Low-tier aggregators must never appear
    assert _clean_publisher_name("msn.com") == "Exchange Disclosures & Regulatory Notifications"
    assert _clean_publisher_name("Marketaux Aggregator") == "Exchange Disclosures & Regulatory Notifications"
    assert _clean_publisher_name("finnhub") == "Exchange Disclosures & Regulatory Notifications"
    
    # 2. GMP / unofficial market
    assert _clean_publisher_name("IPOWatch / Unofficial Market", metric="Grey Market Premium") == "Informal Street Sentiment / Brokerage Unofficial Desk (Non-SEBI Regulated)"
    
    # 3. Primary filing
    assert _clean_publisher_name("Red Herring Prospectus") == "RHP / Statutory Regulatory Filing (Primary Disclosure)"


def test_claim_discipline_softens_overreach_and_retires_bull_bear():
    """
    Test that _apply_claim_discipline_and_softening:
    1. Softens causal overreach on competitors.
    2. Disaggregates Day-1 aggregate subscription claims.
    3. Replaces binary 'The Verdict: Bull Case / Bear Case' with 'Key Scenarios & Risk Assessment'.
    4. Eliminates low-tier aggregator mentions in markdown tables.
    """
    from backend.app.services.blog_generator import _apply_claim_discipline_and_softening
    
    draft = """
### Competitive Landscape
The aggressive pricing will directly compress competitors' market share and eliminate margin advantages.

### Order Book Dynamics
The retail portion was subscribed 20% on Day 1, demonstrating massive investor enthusiasm. Institutional allocators are evaluating entry points.

| Parameter | Value | Source |
| :--- | :--- | :--- |
| Issue Price | ₹84 | msn.com |
| Day 1 GMP | 23% | IPOWatch |

### The Verdict: Bull Case vs Bear Case
#### Bull Case
High domestic demand drives revenue growth.

#### Bear Case
Margin contraction if commodity prices surge.
"""

    evidence = {
        "facts": {
            "f1": {"metric": "Price Band", "value": "₹80 - ₹84"},
            "f2": {"metric": "Calculated Rupee GMP", "value": "₹19.32 per share (~23% over upper band ₹84.00)"}
        }
    }
    packet = {
        "event": {
            "title": "Hero Motors IPO",
            "company": {"name": "Hero Motors"}
        }
    }
    
    refined = _apply_claim_discipline_and_softening(draft, evidence, packet)
    
    # 1. Overreach softening
    assert "compress competitors' market share" not in refined
    assert "potentially increasing competitive pressure in" in refined
    
    # 2. Subscription disaggregation
    assert "retail portion was subscribed 20%" not in refined
    assert "total issue received 20% aggregate subscription on Day 1" in refined
    
    # 3. Phantom collective attribution
    assert "Institutional allocators are evaluating" not in refined
    assert "Market participants are weighing" in refined
    
    # 4. Table source cleaning
    assert "msn.com" not in refined
    assert "Exchange Disclosures & Regulatory Notifications" in refined
    
    # 5. Bull/Bear retirement
    assert "### The Verdict: Bull Case vs Bear Case" not in refined
    assert "### Key Scenarios & Risk Assessment" in refined
    assert "#### Potential Positive Catalysts" in refined
    assert "#### Key Operational & Valuation Risks" in refined
    assert "#### Critical Execution Metrics to Monitor" in refined

def test_adaptive_word_count_and_section_calibration():
    """
    Test that determine_editorial_specs properly sets adaptive word count
    and section ranges according to publication modality.
    """
    # 1. Routine Corporate Dispatch (e.g. Appointment / Ex-Date)
    routine_packet = {
        "event": {
            "title": "Board Appoints New Independent Director",
            "event_type": "Corporate Governance"
        }
    }
    specs_dispatch = determine_editorial_specs(routine_packet, {"facts": {}})
    assert specs_dispatch["target_word_count"]["min"] == 450
    assert specs_dispatch["target_word_count"]["max"] == 600
    assert specs_dispatch["target_sections"] == "3 to 4"

    # 2. In-Depth IPO Dossier
    ipo_packet = {
        "event": {
            "title": "Clean Science Files ₹2,500 Cr Draft Prospectus for Public Listing",
            "event_type": "IPO"
        }
    }
    specs_ipo = determine_editorial_specs(ipo_packet, {"facts": {}})
    assert specs_ipo["target_word_count"]["min"] == 800
    assert specs_ipo["target_word_count"]["max"] == 1200
    assert specs_ipo["target_sections"] == "4 to 6"

    # 3. Macro / Monetary Policy Dossier
    macro_packet = {
        "event": {
            "title": "RBI MPC Holds Repo Rate Steady at 6.50% Amid Inflation Scrutiny",
            "event_type": "Monetary Policy"
        }
    }
    specs_macro = determine_editorial_specs(macro_packet, {"facts": {}})
    assert specs_macro["target_word_count"]["min"] == 800
    assert specs_macro["target_word_count"]["max"] == 1200
    assert specs_macro["target_sections"] == "4 to 6"


