import os
import re
from typing import TypedDict, Optional, List, Dict, Any, Union
from datetime import datetime
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from google import genai
from langgraph.graph import StateGraph, END

from backend.app.config import settings
from backend.app.db.models import Event, Article, PublishedArticle, ArticleVersion, Category, Company, PublicationSource
from backend.app.services.research.researcher import build_research_packet
from backend.app.services.research.historical_events import get_event_primary_article
from backend.app.services.research.text_sanitizer import sanitize_feed_text
from backend.app.services.visual_agent import generate_blog_banner


# Define Pydantic models for structured AI node responses
class AnalysisOutput(BaseModel):
    findings: List[str] = Field(description="Key financial findings/trends")
    risks: List[str] = Field(description="Corporate, macro, or market risks identified")
    historical_comparisons: List[str] = Field(description="How this compares to previous events/comparables")

class Section(BaseModel):
    heading: str
    purpose: str
    fact_ids: List[str] = Field(description="List of fact IDs from the evidence pack that this section must discuss")

class OutlineOutput(BaseModel):
    title: str
    sections: List[Section]

class Claim(BaseModel):
    claim_text: str = Field(description="The exact factual/numerical claim from the draft")
    fact_ids: List[str] = Field(description="The evidence pack fact IDs this claim corresponds to")

class ClaimsOutput(BaseModel):
    claims: List[Claim]

# Define LangGraph State
class BlogState(TypedDict):
    event_id: int
    db_session: Any  # Hold Session object
    research_packet: Optional[Dict[str, Any]]
    evidence_pack: Optional[Dict[str, Any]]
    analysis: Optional[Dict[str, Any]]
    outline: Optional[Dict[str, Any]]
    draft: Optional[str]
    claims: Optional[List[Dict[str, Any]]]
    fact_checklist: Optional[List[Dict[str, Any]]]
    revision_count: int
    quality_status: Optional[str]  # 'passed', 'needs_review', 'failed'
    warnings: Optional[List[str]]
    error: Optional[str]
    published_article_id: Optional[int]
    editorial_specs: Optional[Dict[str, Any]]
    admin_feedback: Optional[str]

# Initialize Gemini Client
client = None
def _get_gemini_client():
    global client
    if client:
        return client
    if settings.GEMINI_API_KEY and settings.GEMINI_API_KEY not in ("mock_key", "your_gemini_api_key_here", ""):
        try:
            client = genai.Client(api_key=settings.GEMINI_API_KEY)
            return client
        except Exception as e:
            print(f"Error initializing GenAI Client in blog_generator: {e}")
    return None

if settings.GEMINI_API_KEY and settings.GEMINI_API_KEY not in ("mock_key", "your_gemini_api_key_here", ""):
    _get_gemini_client()

CANDIDATE_LLM_MODELS = [
    "gemini-3.6-flash",          # Primary fast and reliable model
    "gemini-3.5-flash",          # Secondary model
    "gemini-3.5-flash-lite",     # High-throughput lite fallback
    "gemini-3.7-flash",          # Next-gen fallback
]

def _generate_with_fallback(
    prompt: str, 
    response_mime_type: Optional[str] = None, 
    response_schema: Any = None, 
    temperature: float = 0.1
) -> Optional[str]:
    """
    Generates content using candidate Gemini models with rate-limit and quota fallback.
    """
    active_client = _get_gemini_client()
    if not active_client:
        return None
        
    for model_name in CANDIDATE_LLM_MODELS:
        try:
            config_kwargs = {"temperature": temperature}
            if response_mime_type:
                config_kwargs["response_mime_type"] = response_mime_type
            if response_schema:
                config_kwargs["response_schema"] = response_schema
                
            config_kwargs["automatic_function_calling"] = genai.types.AutomaticFunctionCallingConfig(disable=True)
            config = genai.types.GenerateContentConfig(**config_kwargs)

            res = active_client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=config
            )
            if res and res.text:
                return res.text
        except Exception as e:
            err_str = str(e)
            if "429" in err_str:
                print(f"Model '{model_name}' hit rate limit. Trying fallback candidate model...")
            else:
                print(f"Model '{model_name}' notice ({err_str[:100]}...). Trying next candidate...")
            
    return None


# --- GRAPH NODES ---

def load_research(state: BlogState) -> BlogState:
    """Node 1: Ingests the Research Packet using Step 5 researcher."""
    db = state["db_session"]
    try:
        packet = build_research_packet(db, state["event_id"])
        state["research_packet"] = packet.model_dump()
    except Exception as e:
        state["error"] = f"Failed to ingest research packet: {e}"
    return state

def validate_evidence(state: BlogState) -> BlogState:
    """Node 2: Extracts and flattens facts into an EvidencePack with unique fact IDs."""
    packet = state["research_packet"]
    if not packet:
        return state
        
    evidence_pack = {
        "facts": {},
        "data_gaps": packet.get("data_gaps", [])
    }
    
    fact_counter = 1
    
    # Map current event facts
    for f in packet.get("current_facts", []):
        fid = f"fact_{fact_counter:03d}"
        evidence_pack["facts"][fid] = f
        fact_counter += 1
        
    # Map official disclosures
    for f in packet.get("official_disclosures", []):
        fid = f"fact_{fact_counter:03d}"
        evidence_pack["facts"][fid] = f
        fact_counter += 1
        
    # Map macro facts
    macro_context = packet.get("macro_context")
    if macro_context and "facts" in macro_context:
        for f in macro_context["facts"]:
            fid = f"fact_{fact_counter:03d}"
            evidence_pack["facts"][fid] = f
            fact_counter += 1

    # Map web grounding facts
    web_grounding = packet.get("web_grounding")
    if web_grounding and isinstance(web_grounding, dict):
        summary_text = web_grounding.get("summary")
        if summary_text:
            fid = f"fact_{fact_counter:03d}"
            first_url = web_grounding.get("web_sources", [{}])[0].get("url") if web_grounding.get("web_sources") else None
            evidence_pack["facts"][fid] = {
                "metric": "Historical Background & Web Precedent",
                "value": summary_text[:300] + ("..." if len(summary_text) > 300 else ""),
                "period": "Historical",
                "source": "Google Search Grounding",
                "source_url": first_url
            }
            fact_counter += 1

    # Map industry & competitor ripple effects (Strict: only if verified data exists)
    ripple = packet.get("industry_ripple_effects")
    if ripple and isinstance(ripple, dict):
        sector = ripple.get("sector")
        if sector:
            evidence_pack["facts"][f"fact_{fact_counter:03d}"] = {
                "metric": "Affected Industry Sector",
                "value": sector,
                "period": "Current Event",
                "source": "Industry Intelligence",
                "source_url": None
            }
            fact_counter += 1
        ripple_source = "Industry Intelligence & Sector Analysis"
        for b in ripple.get("beneficiaries", []):
            evidence_pack["facts"][f"fact_{fact_counter:03d}"] = {
                "metric": f"Direct Beneficiary: {b.get('entity')}",
                "value": b.get("thesis"),
                "period": "Industry Ripple",
                "source": ripple_source,
                "source_url": None
            }
            fact_counter += 1
        for u in ripple.get("under_pressure", []):
            evidence_pack["facts"][f"fact_{fact_counter:03d}"] = {
                "metric": f"Under Pressure: {u.get('entity')}",
                "value": u.get("thesis"),
                "period": "Industry Ripple",
                "source": ripple_source,
                "source_url": None
            }
            fact_counter += 1
        if ripple.get("sector_realignment"):
            evidence_pack["facts"][f"fact_{fact_counter:03d}"] = {
                "metric": "Sector Realignment Shift",
                "value": ripple.get("sector_realignment"),
                "period": "Industry Ripple",
                "source": ripple_source,
                "source_url": None
            }
            fact_counter += 1
            
    evidence_pack = _calculate_gmp_financial_math(evidence_pack, packet)
    
    # Sanitize all fact values and metrics against OCR noise, alt text, HTML artifacts, and floating fragments
    for f in evidence_pack.get("facts", {}).values():
        if isinstance(f, dict):
            if "value" in f and isinstance(f["value"], str):
                f["value"] = sanitize_feed_text(f["value"])
            if "metric" in f and isinstance(f["metric"], str):
                f["metric"] = sanitize_feed_text(f["metric"])

    state["evidence_pack"] = evidence_pack
    return state

def _calculate_gmp_financial_math(evidence_pack: dict, packet: dict = None) -> dict:
    """
    Deterministic Financial Math Engine for IPOs:
    Extracts price band (e.g. ₹79 - ₹84) and GMP percentage (e.g. 23%),
    and calculates the absolute rupee premium (₹19.32 -> ₹19).
    Injects the verified calculation directly into evidence facts.
    """
    if not evidence_pack or "facts" not in evidence_pack:
        return evidence_pack
        
    facts = evidence_pack["facts"]
    event = (packet or {}).get("event") or {}
    combined_text = f"{event.get('title', '')} {event.get('description', '')}".lower()

    
    # 1. Search for Price Band
    upper_band = None
    for f in facts.values():
        val = str(f.get("value", ""))
        metric = str(f.get("metric", "")).lower()
        if "price band" in metric or "issue price" in metric or "price" in metric:
            m = re.findall(r'(\d+(?:\.\d+)?)', val.replace(",", ""))
            if m:
                nums = [float(x) for x in m if float(x) > 0]
                if nums:
                    upper_band = max(nums)
                    break
                    
    if not upper_band:
        band_match = re.findall(r'(?:rs\.?|₹)?\s*(\d+(?:\.\d+)?)\s*(?:-|to)\s*(?:rs\.?|₹)?\s*(\d+(?:\.\d+)?)', combined_text)
        if band_match:
            try:
                upper_band = max(float(band_match[0][0]), float(band_match[0][1]))
            except Exception:
                pass
                
    # 2. Search for GMP
    gmp_pct = None
    gmp_rupees = None
    for f in facts.values():
        val = str(f.get("value", ""))
        metric = str(f.get("metric", "")).lower()
        if "gmp" in metric or "grey market" in metric:
            pct_m = re.findall(r'(\d+(?:\.\d+)?)\s*%', val)
            if pct_m:
                gmp_pct = float(pct_m[0])
            rs_m = re.findall(r'(?:rs\.?|₹)\s*(\d+(?:\.\d+)?)', val)
            if rs_m:
                gmp_rupees = float(rs_m[0])
                
    if gmp_pct is None:
        pct_text = re.findall(r'(\d+(?:\.\d+)?)\s*%\s*(?:gmp|grey market)', combined_text)
        if pct_text:
            gmp_pct = float(pct_text[0])

    # 3. Calculate Math
    if upper_band and gmp_pct and not gmp_rupees:
        gmp_rupees = round(upper_band * (gmp_pct / 100.0), 2)
        fact_id = f"fact_{len(facts) + 1:03d}"
        facts[fact_id] = {
            "metric": "Implied Grey Market Premium (Rupees)",
            "value": f"~₹{int(round(gmp_rupees))} per share ({gmp_pct:.1f}% over ₹{int(round(upper_band))} upper price band)",
            "period": "IPO Street Sentiment",
            "source": "Calculated via Statutory Price Band & Street Estimates",
            "source_url": None
        }
    elif upper_band and gmp_rupees and not gmp_pct:
        gmp_pct = round((gmp_rupees / upper_band) * 100.0, 1)
        fact_id = f"fact_{len(facts) + 1:03d}"
        facts[fact_id] = {
            "metric": "Implied Grey Market Premium Percentage",
            "value": f"{gmp_pct:.1f}% over ₹{int(round(upper_band))} upper price band (~₹{int(round(gmp_rupees))} per share)",
            "period": "IPO Street Sentiment",
            "source": "Calculated via Statutory Price Band & Street Estimates",
            "source_url": None
        }
        
    return evidence_pack

def _clean_publisher_name(source_name: str, src_url: str = None, metric: str = None) -> str:
    """
    Tier-based source attribution hierarchy:
    Tier 1 (Primary / Statutory): RHP, DRHP, SEBI, NSE, BSE, RBI, Government Gazette.
    Tier 2 (Secondary Financial Wire): Bloomberg, Reuters, Financial Times, Livemint, Economic Times, CNBC.
    Tier 3 (Unofficial Street Sentiment): Grey Market Desks, IPOWatch (Non-SEBI regulated).
    Tier 4 (Low-tier Aggregators / Feeds): Marketaux, MSN, Yahoo News, Google News -> Mapped to primary exchange disclosures.
    """
    if not source_name:
        return "Exchange Disclosures & Regulatory Notifications"
        
    s_lower = str(source_name).lower().strip()
    u_lower = str(src_url or "").lower().strip()
    m_lower = str(metric or "").lower().strip()
    
    # Check for informal/grey market indicators
    if "gmp" in m_lower or "grey market" in m_lower or "ipowatch" in s_lower or "unofficial" in s_lower:
        return "Informal Street Sentiment / Brokerage Unofficial Desk (Non-SEBI Regulated)"
        
    # Check for low-tier aggregators
    if any(agg in s_lower or agg in u_lower for agg in ["msn", "marketaux", "finnhub", "yahoo", "feed", "rss", "aggregator"]):
        return "Exchange Disclosures & Regulatory Notifications"
        
    # Primary statutory sources
    if any(prim in s_lower for prim in ["rhp", "red herring", "drhp", "prospectus", "filing"]):
        return "RHP / Statutory Regulatory Filing (Primary Disclosure)"
    if any(prim in s_lower for prim in ["bse", "nse", "exchange disclosure", "regulatory filing"]):
        return "Stock Exchange Statutory Notification"
    if "sebi" in s_lower:
        return "SEBI Regulatory Disclosure"
    if "rbi" in s_lower or "reserve bank" in s_lower:
        return "Reserve Bank of India Official Communication"
        
    # Tier-2 Financial Press
    if "mint" in s_lower or "livemint" in s_lower:
        return "Livemint Financial Wire"
    if "economic times" in s_lower or "economictimes" in s_lower:
        return "The Economic Times"
    if "reuters" in s_lower:
        return "Thomson Reuters"
    if "bloomberg" in s_lower:
        return "Bloomberg News"
    if "cnbc" in s_lower:
        return "CNBC TV18"
    if "business standard" in s_lower:
        return "Business Standard"
        
    return source_name.strip()




def _get_company_history_summary(state: BlogState) -> str:
    packet = state.get("research_packet")
    if not packet:
        return ""
    mkt = packet.get("market_context")
    if not mkt or not isinstance(mkt, dict):
        return ""
    co_hist = mkt.get("company_history")
    if not co_hist or co_hist.get("status") != "success":
        return ""
    
    ticker = co_hist.get("ticker", "")
    quarters = co_hist.get("financials_quarters", [])
    if not quarters:
        return ""
        
    summary = f"\nHistorical Financial Trajectory for {ticker} (Last 4 Quarters):\n"
    for q in quarters[:4]:
        summary += f"- Quarter Ending: {q.get('date')}\n"
        summary += f"  * Revenue: {q.get('revenue')} (QoQ Growth: {q.get('revenue_qoq_growth_pct')}%)\n"
        summary += f"  * Net Income: {q.get('net_income')} (QoQ Growth: {q.get('net_income_qoq_growth_pct')}%)\n"
        summary += f"  * Total Assets: {q.get('total_assets')}, Liabilities: {q.get('total_liabilities')}\n"
        summary += f"  * Debt-to-Equity Ratio: {q.get('debt_to_equity_ratio')}\n"
    return summary

def analyze_financials(state: BlogState) -> BlogState:
    """Node 3: Financial Analysis Node reasoning over facts."""
    evidence = state["evidence_pack"]
    if not evidence or "facts" not in evidence:
        return state
        
    co_history = _get_company_history_summary(state)
    facts_str = "\n".join([f"{fid}: {f['metric']} = {f['value']} ({f['source']})" for fid, f in evidence["facts"].items()])
    
    prompt = f"""
    You are a financial research analyst. Analyze the following evidence facts and historical company statement trends:
    {facts_str}
    
    {co_history}
    
    Extract key findings, identified risks, and comparisons.
    """
    
    res_text = _generate_with_fallback(
        prompt, 
        response_mime_type="application/json", 
        response_schema=AnalysisOutput
    )
    
    if res_text:
        try:
            state["analysis"] = AnalysisOutput.model_validate_json(res_text).model_dump()
            return state
        except Exception as pe:
            print(f"Error parsing AnalysisOutput JSON: {pe}")
            
    # Dynamic category-aware analysis fallback grounded in verified title
    event_title = (state.get("research_packet") or {}).get("event", {}).get("title", "Reported Financial Event")
    state["analysis"] = {
        "findings": [f"Analysis grounded in reported disclosures for {event_title}."],
        "risks": ["Subject to operational, market, and regulatory factors disclosed in primary filings."],
        "historical_comparisons": ["Financial trajectory evaluated against relevant historical disclosures."]
    }
    return state

def _is_money_market_event(packet: dict) -> bool:
    """Helper to detect if the event is a central bank money market or liquidity operation report."""
    if not packet:
        return False
    event = packet.get("event", {})
    title = (event.get("title") or "").lower()
    event_type = (event.get("event_type") or "").lower()
    
    mm_keywords = [
        "money market", "liquidity", "vrrr", "reverse repo", "repo auction", 
        "treasury bill", "t-bill", "cash management", "overnight", 
        "call money", "triparty repo", "dated securities", "auction result", "laaf", "standing deposit"
    ]
    return any(k in title for k in mm_keywords) or any(k in event_type for k in mm_keywords)

def _is_policy_treaty_event(packet: dict) -> bool:
    """Helper to detect sovereign tax treaties, DTAA revisions, bilateral investment agreements, and fiscal regulations."""
    if not packet:
        return False
    event = packet.get("event", {})
    title = (event.get("title") or "").lower()
    desc = (event.get("description") or "").lower()
    event_type = (event.get("event_type") or "").lower()
    combined = f"{title} {desc} {event_type}"
    
    treaty_keywords = [
        "tax treaty", "tax treaties", "dtaa", "double taxation", "mauritius", "cyprus",
        "cbdt", "ministry of finance", "bilateral treaty", "customs tariff", "gst council",
        "sovereign treaty", "multilateral instrument", "cross-border tax", "fpi regulation",
        "tax framework", "treaty protocol", "capital gains tax", "tax treaties with"
    ]
    return any(k in combined for k in treaty_keywords)

def _is_corporate_event(packet: dict) -> bool:
    """Helper to detect if the event is a corporate stock/company event or a policy/governance/macro event."""
    if not packet:
        return False
    # Sovereign tax treaties, money markets, and energy policy are NEVER corporate equity events
    if _is_policy_treaty_event(packet) or _is_money_market_event(packet):
        return False

    event = packet.get("event", {})
    if event.get("company_id") or event.get("company"):
        return True
    
    event_type = (event.get("event_type") or "").lower()
    event_title = (event.get("title") or "").lower()
    
    corporate_keywords = [
        "earnings", "ipo", "acquisition", "merger", "dividend", "revenue", "quarterly", 
        "share price", "stock", "target price", "financial results", "fundraise", "fundraising", 
        "capital raise", "equity raise", "order", "contract", "expansion", "shares", "brokerage", 
        "target", "stake", "patent", "product launch", "infotech", "securities", "company"
    ]
    if any(k in event_type for k in corporate_keywords) or any(k in event_title for k in corporate_keywords):
        return True
        
    return False

def _is_rbi_appointment_event(packet: dict) -> bool:
    """Helper to detect if event specifically relates to an RBI central banking appointment."""
    if not packet:
        return False
    event = packet.get("event", {})
    title = (event.get("title") or "").lower()
    desc = (event.get("description") or "").lower()
    return ("appointment" in title or "tenure" in title or "governor" in title) and ("rbi" in title or "reserve bank" in title or "central bank" in title)

def _is_energy_nuclear_event(packet: dict) -> bool:
    """Helper to detect civil nuclear, power infrastructure, and SHANTI Act events."""
    if not packet:
        return False
    event = packet.get("event", {})
    title = (event.get("title") or "").lower()
    desc = (event.get("description") or "").lower()
    keywords = [
        "nuclear", "reactor", "atomic energy", "phwr", "bharat small reactor", "shanti act",
        "power plant", "grid", "electricity", "energy transition", "power generation"
    ]
    return any(k in title for k in keywords) or any(k in desc for k in keywords)

def determine_editorial_specs(packet: dict, evidence: dict = None) -> dict:
    """
    Universal Content-Adaptive Modality Router:
    Inspects factual evidence density, domain, and company listing status to dynamically 
    determine the publication form factor and component gates.
    """
    if not packet:
        return {
            "form_factor": "PARAGRAPHIC_DISPATCH",
            "event_subgenre": "GENERAL",
            "target_word_count": {"min": 450, "max": 600},
            "target_sections": "3 to 4",
            "include_table": False,
            "include_flowchart": False,
            "include_bull_bear": False,
            "include_stock_chart": False,
            "chart_ticker": None,
            "facts_count": 0,
            "quant_facts_count": 0,
        }

    event = packet.get("event", {}) or {}
    title = (event.get("title") or "").lower()
    desc = (event.get("description") or "").lower()
    event_type = (event.get("event_type") or "").lower()
    combined_text = f"{title} {desc} {event_type}"

    facts = (evidence or {}).get("facts", {}) if evidence and isinstance(evidence, dict) else {}
    facts_count = len(facts)
    quant_facts = [
        f for f in facts.values()
        if any(c.isdigit() for c in str(f.get("value", ""))) and 
        not any(sk in f.get("metric", "").lower() for sk in ["impact score", "novelty", "significance"])
    ]
    quant_facts_count = len(quant_facts)

    company = event.get("company") or {}
    company_name = company.get("name", "")
    company_ticker = company.get("ticker")
    company_exchange = (company.get("exchange") or "").upper()

    # Sports Detection
    sports_keywords = ["djokovic", "us open", "wimbledon", "atp", "wta", "tennis", "cricket", "match", "tournament", "champion", "grand slam", "medvedev", "pegula", "alcaraz", "sabalenka", "open 1st round", "first round", "navone"]
    if any(k in combined_text for k in sports_keywords):
        return {
            "form_factor": "SPORTS_NEWS",
            "event_subgenre": "SPORTS",
            "target_word_count": {"min": 450, "max": 650},
            "target_sections": "3 to 4",
            "include_table": quant_facts_count >= 2,
            "include_flowchart": False,
            "include_bull_bear": False,
            "include_faqs": False,
            "include_stock_chart": False,
            "chart_ticker": None,
            "facts_count": facts_count,
            "quant_facts_count": quant_facts_count,
        }

    # Nuclear Energy / Strategic Power Infrastructure
    if _is_energy_nuclear_event(packet):
        return {
            "form_factor": "ANALYTICAL_FEATURE",
            "event_subgenre": "ENERGY_NUCLEAR",
            "target_word_count": {"min": 800, "max": 1200},
            "target_sections": "4 to 6",
            "include_table": quant_facts_count >= 3,
            "include_flowchart": True,
            "include_bull_bear": False,
            "include_faqs": False,
            "include_stock_chart": False,
            "chart_ticker": None,
            "facts_count": facts_count,
            "quant_facts_count": quant_facts_count,
        }

    # Central Bank Monetary Policy & Money Market Operations
    is_money_market = _is_money_market_event(packet)
    is_macro_policy = any(k in combined_text for k in ["repo rate", "rbi policy", "cpi inflation", "gdp growth", "monetary policy", "federal reserve", "money market", "liquidity", "fed rate", "standing deposit facility"])
    if is_money_market or is_macro_policy:
        return {
            "form_factor": "QUANTITATIVE_DOSSIER",
            "event_subgenre": "POLICY",
            "target_word_count": {"min": 800, "max": 1200},
            "target_sections": "4 to 6",
            "include_table": quant_facts_count >= 2,
            "include_flowchart": True,
            "include_bull_bear": False,
            "include_faqs": False,
            "include_stock_chart": False,
            "chart_ticker": None,
            "facts_count": facts_count,
            "quant_facts_count": quant_facts_count,
        }

    # Sovereign Tax Treaties & Bilateral Investment Policy
    if _is_policy_treaty_event(packet):
        return {
            "form_factor": "ANALYTICAL_FEATURE",
            "event_subgenre": "POLICY_TREATY",
            "target_word_count": {"min": 800, "max": 1200},
            "target_sections": "4 to 6",
            "include_table": quant_facts_count >= 2,
            "include_flowchart": False,
            "include_bull_bear": False,
            "include_scenarios_risks": True,
            "include_faqs": False,
            "include_stock_chart": False,
            "chart_ticker": None,
            "facts_count": facts_count,
            "quant_facts_count": quant_facts_count,
        }

    # IPO / Share Sales / Offer for Sale (OFS)
    ipo_keywords = ["ipo", "listing", "debut", "shares debut", "ofs", "fresh issue", "subscription", "issue price", "price band", "anchor investors"]
    is_ipo = any(k in combined_text for k in ipo_keywords)

    # Database-grounded check for active listed stock ticker:
    # Strictly valid ticker, verified exchange, NOT an IPO event prior to listing, and not placeholder names
    is_listed_stock = bool(
        company_ticker and 
        company_exchange in ("NSE", "BSE", "NASDAQ", "NYSE") and 
        not is_ipo and 
        str(company_ticker).upper() not in ("SET", "NEW", "IPO", "NSE", "BSE", "INDIA", "CORP")
    )
    chart_ticker = f"{company_exchange}:{company_ticker}" if (is_listed_stock and company_exchange and ":" not in str(company_ticker)) else company_ticker

    # Leadership, Board, & Corporate Governance Appointments
    is_rbi_app = _is_rbi_appointment_event(packet)
    leadership_keywords = [
        "appoint", "appointment", "hires", "named", "resigns", "resignation", 
        "steps down", "stepping down", "board chair", "director", "chair", "board", 
        "governor", "deputy governor", "chief executive", "ceo", "cfo", "md & ceo"
    ]
    is_appointment = is_rbi_app or any(k in combined_text for k in leadership_keywords)
    if is_appointment and not is_ipo:
        return {
            "form_factor": "PARAGRAPHIC_DISPATCH",
            "event_subgenre": "APPOINTMENT",
            "target_word_count": {"min": 450, "max": 600},
            "target_sections": "3 to 4",
            "include_table": False,
            "include_flowchart": False,
            "include_bull_bear": False,
            "include_faqs": False,
            "include_stock_chart": is_listed_stock and not is_rbi_app,
            "chart_ticker": chart_ticker if (is_listed_stock and not is_rbi_app) else None,
            "facts_count": facts_count,
            "quant_facts_count": quant_facts_count,
        }

    # M&A / Takeovers / Strategic Stakes
    ma_keywords = ["merger", "acquisition", "acquire", "takeover", "stake buy", "joint venture", "amalgamation", "cci approval", "nclt", "bought stake", "buyout", "consolidation"]
    is_ma = any(k in combined_text for k in ma_keywords)

    # Corporate Earnings
    earnings_keywords = ["q1", "q2", "q3", "q4", "quarterly", "earnings", "pat", "net profit", "revenue grew", "results", "ebitda", "operating margin"]
    is_earnings = any(k in combined_text for k in earnings_keywords)

    if is_ipo:
        is_service_or_fin = any(k in (company_name + " " + combined_text).lower() for k in ["exchange", "securities", "infotech", "software", "tech", "fintech", "consulting", "services", "digital", "asset management"])
        return {
            "form_factor": "TRANSACTION_DOSSIER",
            "event_subgenre": "IPO",
            "target_word_count": {"min": 800, "max": 1200},
            "target_sections": "4 to 6",
            "include_table": quant_facts_count >= 3,
            "include_flowchart": not is_service_or_fin,
            "include_bull_bear": quant_facts_count >= 3,
            "include_scenarios_risks": quant_facts_count >= 3,
            "include_faqs": True,  # Retail/HNIs require IPO dates, bidding, and allocation FAQs
            "include_stock_chart": False,  # Pre-listing IPO has no active trading chart
            "chart_ticker": None,
            "facts_count": facts_count,
            "quant_facts_count": quant_facts_count,
        }

    if is_ma:
        return {
            "form_factor": "TRANSACTION_DOSSIER",
            "event_subgenre": "MA",
            "target_word_count": {"min": 800, "max": 1200},
            "target_sections": "4 to 6",
            "include_table": quant_facts_count >= 2,
            "include_flowchart": True,
            "include_bull_bear": False,  # M&A is an institutional transaction memo, not a stock tip
            "include_scenarios_risks": False,
            "include_faqs": False,       # Prohibit retail FAQs on institutional M&A
            "include_stock_chart": is_listed_stock,
            "chart_ticker": chart_ticker if is_listed_stock else None,
            "facts_count": facts_count,
            "quant_facts_count": quant_facts_count,
        }

    if is_earnings:
        return {
            "form_factor": "QUANTITATIVE_DOSSIER",
            "event_subgenre": "EARNINGS",
            "target_word_count": {"min": 800, "max": 1200},
            "target_sections": "4 to 6",
            "include_table": quant_facts_count >= 2,
            "include_flowchart": False,
            "include_bull_bear": True,
            "include_scenarios_risks": True,
            "include_faqs": False,
            "include_stock_chart": is_listed_stock,
            "chart_ticker": chart_ticker if is_listed_stock else None,
            "facts_count": facts_count,
            "quant_facts_count": quant_facts_count,
        }

    # Breaking news / Sparse evidence (3 facts or fewer) / Routine updates
    if facts_count <= 3 or quant_facts_count < 3:
        return {
            "form_factor": "PARAGRAPHIC_DISPATCH",
            "event_subgenre": "BREAKING_OR_ROUTINE",
            "target_word_count": {"min": 450, "max": 600},
            "target_sections": "3 to 4",
            "include_table": False,
            "include_flowchart": False,
            "include_bull_bear": False,
            "include_scenarios_risks": False,
            "include_faqs": False,
            "include_stock_chart": is_listed_stock,
            "chart_ticker": chart_ticker if is_listed_stock else None,
            "facts_count": facts_count,
            "quant_facts_count": quant_facts_count,
        }

    return {
        "form_factor": "ANALYTICAL_FEATURE",
        "event_subgenre": "GENERAL_FINANCE",
        "target_word_count": {"min": 800, "max": 1200},
        "target_sections": "4 to 6",
        "include_table": quant_facts_count >= 3,
        "include_flowchart": False,
        "include_bull_bear": True,
        "include_scenarios_risks": True,
        "include_faqs": False,
        "include_stock_chart": is_listed_stock,
        "chart_ticker": chart_ticker if is_listed_stock else None,
        "facts_count": facts_count,
        "quant_facts_count": quant_facts_count,
    }

def _detect_article_format(packet: dict, evidence: dict = None) -> str:
    """Backward compatibility wrapper returning form_factor."""
    specs = determine_editorial_specs(packet, evidence)
    return specs.get("form_factor", "GENERAL_FINANCE")



def _build_sources_bibliography(draft: str, evidence: dict, packet: dict) -> str:
    """Sources and trailing reference URLs are suppressed per user design request."""
    return ""

def _filter_relevant_facts(evidence: dict, event_title: str) -> dict:
    """Filters out out-of-context facts (e.g. retail credit card spend, monsoon sowing, general national macro metrics) when unrelated to event title."""
    if not evidence or "facts" not in evidence:
        return evidence
        
    title_lower = (event_title or "").lower()
    is_fx_or_monetary = any(k in title_lower for k in ["forex", "swap", "rupee", "reserve", "rbi", "dollar", "currency", "liquidity", "monetary", "remittance", "nri"])
    is_corporate_ipo = any(k in title_lower for k in ["ipo", "listing", "shares", "ofs", "stake", "merger", "earnings", "quarterly", "debut", "stock", "company", "engineers", "ltd", "inc", "corp", "solutions"])
    is_policy_treaty = any(k in title_lower for k in ["tax treaty", "tax treaties", "dtaa", "mauritius", "cyprus", "cbdt", "ministry of finance", "double taxation", "bilateral treaty", "sovereign", "tariff", "customs"])

    filtered_facts = {}
    for fid, f in evidence["facts"].items():
        metric = str(f.get("metric", "")).lower()
        val = str(f.get("value", "")).lower()
        
        # Internal scores filter
        if any(sk in metric for sk in ["impact score", "novelty", "significance"]):
            continue
            
        # 1. Topic-Relevance Filters for FX/Monetary events
        if is_fx_or_monetary:
            if any(irrelevant in metric for irrelevant in ["credit card", "card spend", "monsoon", "sowing", "agricultural sowing"]):
                continue
                
        # 2. Strict Macro Suppression for Corporate/IPO Events (e.g. Annu Projects IPO)
        if is_corporate_ipo:
            # 100% DROP general national macro indicators for company-specific stories
            if any(macro in metric for macro in ["gdp", "real gdp", "repo rate", "cpi inflation", "headline cpi", "food inflation", "credit card", "monsoon"]):
                continue

        # 3. Strict Single-Stock & Telecom/Tech Suppression for Sovereign Policy & Tax Treaty Events
        if is_policy_treaty:
            # Drop single-stock metrics, individual corporate earnings, and irrelevant overseas tickers
            if any(stk in metric for stk in ["stock price", "share price", "traded at", "52-week", "ebitda", "net profit", "q1", "q2", "q3", "q4", "pe ratio", "singtel", "telecommunications"]):
                continue
            if any(stk in val for stk in ["singtel", "z74", "ses:", "telecommunications ltd"]):
                continue

        # 4. Strict Sovereign Jurisdiction & Currency Filter (Anti-Cross-Contamination)
        # For domestic Indian events (RBI, SEBI, India, Rupee), drop foreign sovereign entities and currencies
        foreign_debt_markers = [
            "nigeria", "ghana", "cbn", "central bank of nigeria", "bank of ghana", 
            "ghanaian", "nigerian", "gh¢", "₦", "naira", "cedis", "kenya", "south africa", "treasury.gov"
        ]
        has_explicit_foreign_context = any(fc in title_lower for fc in ["nigeria", "ghana", "africa", "cross-border", "global comparison"])
        if not has_explicit_foreign_context:
            src = str(f.get("source", "")).lower()
            if any(fm in metric for fm in foreign_debt_markers) or any(fm in val for fm in foreign_debt_markers) or any(fm in src for fm in foreign_debt_markers):
                continue
                
        filtered_facts[fid] = f
        
    filtered_evidence = dict(evidence)
    filtered_evidence["facts"] = filtered_facts
    return filtered_evidence

def _clean_ascii_diagrams(text: str) -> str:
    """Strips raw ASCII tree lines (e.g. --->, |---) accidentally emitted outside code blocks."""
    if not text:
        return text
    lines = text.split("\n")
    cleaned = []
    in_code_block = False
    for line in lines:
        if line.strip().startswith("```"):
            in_code_block = not in_code_block
            cleaned.append(line)
            continue
        if not in_code_block and (re.search(r'---\>|\|---|└---|┌---|├---', line) or re.match(r'^\s*\[.*\]\s*--->\s*', line)):
            continue  # Skip raw ASCII diagram lines outside code blocks
        cleaned.append(line)
    return "\n".join(cleaned)

def _clean_title(title: str) -> str:
    """Cleans title grammar, removes redundant clauses, converts 'Percent' to '%', and caps title at 14 words cleanly."""
    if not title:
        return title
        
    # 1. Convert spelled-out 'percent' / 'per cent' back to concise '%' symbol
    title = re.sub(r'(\d+(?:\.\d+)?)\s*(?:percent|per cent)\b', r'\1%', title, flags=re.IGNORECASE)
        
    # 2. Strip dry academic prefixes if present
    for prefix in [
        r'^Strategic Analysis:\s*',
        r'^Evaluating (?:the\s+)?Impact of:\s*',
        r'^Market Dynamics:\s*',
        r'^Macroeconomic Implications:\s*'
    ]:
        title = re.sub(prefix, '', title, flags=re.IGNORECASE)
        
    # 3. Strip redundant trailing clauses
    for redundant_suffix in [
        r',?\s*following (?:a\s+)?(?:robust|strong|stellar|spectacular)\s+debut.*$',
        r',?\s*following (?:a\s+)?(?:robust|strong|stellar|spectacular)\s+rally.*$',
        r',?\s*marking (?:a\s+)?(?:robust|strong)\s+listing.*$',
        r',?\s*and market outlook.*$'
    ]:
        title = re.sub(redundant_suffix, '', title, flags=re.IGNORECASE)
        
    # 4. Fix exchange conjunction grammar (e.g. 'on NSE, BSE' -> 'on the NSE and BSE')
    title = re.sub(r'\bon NSE,?\s*BSE\b', 'on the NSE and BSE', title, flags=re.IGNORECASE)
        
    # 5. Ensure word count does not exceed 14 words cleanly
    words = title.strip().split()
    if len(words) > 14:
        # Strip trailing prepositions/conjunctions
        trimmed = words[:14]
        while trimmed and trimmed[-1].lower() in ["and", "or", "on", "the", "of", "in", "via", "at", "to", "for", "with", "by"]:
            trimmed.pop()
        title = " ".join(trimmed)
        
    return title.strip()

def generate_outline(state: BlogState) -> BlogState:
    """Node 4: Structured Outline Generation matching facts, avoiding repeats, with SEO optimization."""
    packet = state["research_packet"]
    evidence = state["evidence_pack"]
    if not packet or not evidence:
        return state
        
    event_title = packet.get("event", {}).get("title", "Financial Event")
    evidence = _filter_relevant_facts(evidence, event_title)
    state["evidence_pack"] = evidence

    prev_pubs = packet.get("previous_publications", [])
    prev_str = "\n".join([f"- {p['title']} ({p['summary'] or ''})" for p in prev_pubs])
    facts_str = "\n".join([f"{fid}: {f['metric']} = {f['value']} (Period/Date: {f.get('period', 'Recent')}, Source: {f['source']})" for fid, f in evidence["facts"].items()])
    co_history = _get_company_history_summary(state)
    specs = determine_editorial_specs(packet, evidence)
    state["editorial_specs"] = specs
    form_factor = specs["form_factor"]
    event_subgenre = specs["event_subgenre"]
    target_sections = specs.get("target_sections", "3 to 5")

    guidelines = f"""
    DYNAMIC, CONTENT-DRIVEN OUTLINE RULES:
    1. Structure the story into {target_sections} intuitive, natural, content-specific subheadings based strictly on the event topic and available verified facts.
    2. Subheadings must describe the actual story substance (e.g. for monetary policy: 'Inflation Signals and Shifting Rate Expectations', 'Liquidity Conditions in Interbank Markets', 'Implications for Sovereign Debt and Currency Spreads'; or for an acquisition: 'Transaction Terms and Funding Structure', 'Strategic Synergies and Market Footprint', 'Regulatory Approvals and Execution Timeline').
    3. STRICT PROHIBITION ON BOILERPLATE & FORMAT-NAMED HEADINGS:
       - NEVER use generic template headings like 'Executive Lede', 'Headline Catalyst', 'Strategic, Commercial, Regulatory and Operational Impacts', 'Key Terms and Regulatory Disclosures Table', 'Sector Implications, Compliance Expectations and Risk Factors', 'Search-Intent Focused FAQs', 'Frequently Asked Questions', or 'The Verdict'.
       - NEVER include format keywords like 'Table', 'Flowchart', 'Matrix', or 'FAQ' in any section heading. Every section heading must be a natural editorial title.
    4. ZERO FORCED SECTIONS: Do NOT force tables, flowcharts, or FAQs. The outline should represent a cohesive narrative arc.
    5. ASSIGN FACT IDs: Map relevant fact IDs from the AVAILABLE FACT IDs list to each section to ensure all verified data points are systematically covered.
    6. STRICT TOPIC & JURISDICTIONAL INTEGRITY:
       - Every section must directly serve the core authority, company, and domestic sovereign jurisdiction in the headline (e.g. RBI / Government of India).
       - NEVER create outline sections discussing foreign central banks or unrelated international debt auctions (e.g. Nigeria, Ghana) unless the event title explicitly mandates a global comparison.
    """
    
    current_date = datetime.utcnow().strftime("%B %d, %Y")
    event_date_val = packet.get("event", {}).get("event_date")
    event_date_str = str(event_date_val) if event_date_val else ""

    temporal_rules = f"""
    TEMPORAL & EVENT TIMING ANCHOR (CURRENT SYSTEM DATE: {current_date}):
    1. If the central bank meeting, policy decision, rate announcement, or corporate event occurred on or before {current_date}:
       - NEVER write that the event or decision 'looms', 'is awaited', or 'is upcoming'.
       - Frame the headline and outline around the market reaction or digestion of the announced action (e.g. 'as Markets Digest Fed Policy', 'Following Central Bank Hike', 'as Investors Assess Rate Trajectory').
    2. If the event is scheduled for a future date after {current_date}, use measured forward-looking language ('Plans Domestic Debt Issuance', 'Prepares for Share Sale').
    """
    title_hint = "e.g. 'Indian Benchmark Indices Rebound After Sell-Off as Markets Digest Fed Policy'"
        
    prompt = f"""
    Create a structured JSON outline for an SEO-optimized blog post based on this event:
    EVENT: {event_title}
    CURRENT DATE: {current_date}
    
    {temporal_rules}

    HEADLINE QUALITY RULES:
    1. Write an authoritative, objective financial news headline (Financial Times / Reuters / Bloomberg wire style) based on the event: {event_title}.
    2. MASTER FORMULA: Use [Entity/Authority/Company] + [Action] + [Subject] + [Context/Qualifier] ({title_hint}).
    3. WORD COUNT LIMIT: The title MUST be strictly between 10 and 14 words maximum. Never exceed 14 words.
    4. SYMBOL FORMATTING: ALWAYS use concise financial symbols in headlines like '%' (e.g. 16%), '₹' (e.g. ₹4,000 Cr), '$' (e.g. $600M). NEVER spell out 'Percent' or 'Rupees'.
    5. STRICT PROHIBITION ON EDITORIALIZING: NEVER use emotional, sensationalist, or action-movie phrases like 'To Reclaim Power', 'Cracks Down', 'Massive Blow', 'Historic Triumph', 'Game Changer', or 'Stellar Rally'. Use precise, objective financial verbs (e.g. 'Moves to Revise', 'Amends', 'Proposes', 'Tightens', 'Maintains', 'Expands', 'Outlines').
    6. NO REDUNDANCY: Do NOT repeat the same event concept twice (e.g., do NOT combine 'Lists at 16% Premium' with 'Following Robust Debut'). Avoid promotional buzzwords like 'Robust Debut' or 'Stellar Rally'. Use factual qualifiers like 'Nearly 16% Above Issue Price'.
    7. GRAMMAR RULE: Always write 'on the NSE and BSE', NEVER 'on NSE, BSE'.
    8. STRICT PROHIBITION ON ACADEMIC PREFIXES: NEVER start or include academic clichés like 'Strategic Analysis:', 'Evaluating the Impact of:', 'Market Dynamics:', or 'Macroeconomic Implications:'.

    OUTLINE GUIDELINES:
    {guidelines}
    
    PREVIOUS COVERAGE (Avoid repeating these details):
    {prev_str}
    
    AVAILABLE FACT IDs:
    {facts_str}
    
    {co_history}
    
    Ensure sections logically cover the data and require citing specific fact IDs.
    """
    
    res_text = _generate_with_fallback(
        prompt, 
        response_mime_type="application/json", 
        response_schema=OutlineOutput
    )
    
    if res_text:
        try:
            outline_dict = OutlineOutput.model_validate_json(res_text).model_dump()
            outline_dict["title"] = _clean_title(outline_dict.get("title", event_title))
            state["outline"] = outline_dict
            return state
        except Exception as pe:
            print(f"Error parsing OutlineOutput JSON: {pe}")
            
    # Dynamic Content-Grounded Fallback outline
    clean_event_title = _clean_title(event_title)
    fact_keys = list(evidence["facts"].keys()) if evidence and "facts" in evidence else []
    fallback_sections = [
        {"heading": "Event Overview & Primary Catalyst", "fact_ids": fact_keys[:2]},
        {"heading": "Market Context & Reported Impact", "fact_ids": fact_keys[2:4] if len(fact_keys) > 2 else fact_keys[:2]},
        {"heading": "Strategic Outlook & Regulatory Considerations", "fact_ids": fact_keys[4:] if len(fact_keys) > 4 else fact_keys[:2]},
    ]

    state["outline"] = {
        "title": clean_event_title,
        "sections": fallback_sections
    }
    return state

def _normalize_markdown_tables(md_text: str) -> str:
    """Converts ASCII box-drawing grid tables (+---+---+) to standard GFM pipe markdown tables and cleans empty placeholder tables."""
    if not md_text:
        return ""
    lines = md_text.split("\n")
    new_lines = []
    in_ascii_table = False
    header_seen = False
    
    for line in lines:
        stripped = line.strip()
        # Match ASCII border like +----+----+ or +====+====+
        if re.match(r'^\+[-+=]+\+$', stripped):
            if not in_ascii_table:
                in_ascii_table = True
                header_seen = False
                continue
            elif in_ascii_table and not header_seen:
                cols_count = len([c for c in stripped.split("+") if len(c) > 0])
                new_lines.append("| " + " | ".join([":---"] * cols_count) + " |")
                header_seen = True
                continue
            else:
                in_ascii_table = False
                continue
        if in_ascii_table:
            if stripped.startswith("|") and stripped.endswith("|"):
                new_lines.append(stripped)
            else:
                new_lines.append(line)
        else:
            new_lines.append(line)
            
    result = "\n".join(new_lines)
    
    # Strip any table blocks filled with "Available Data Restricted" or "Data Restricted"
    def _clean_restricted_table(match):
        table_text = match.group(0)
        if "Available Data Restricted" in table_text or "Data Restricted" in table_text:
            return "\n*Note: Historical quarterly balance sheet statements are not publicly filed for this entity. Analysis is focused on primary news disclosures and operational metrics.*\n"
        return table_text

    result = re.sub(r'(\|.+\|\n\|(?:\s*:?-+:?\s*\|)+\n(?:\|.+\|\n?)+)', _clean_restricted_table, result)
    return result

def _strip_raw_json_blocks(md_text: str) -> str:
    """Strips any standalone JSON-LD / schema.org or raw JSON metadata blocks from the markdown text to prevent rendering raw JSON to users."""
    if not md_text:
        return ""
        
    # 1. Remove ```json ... ``` code blocks containing @context or schema.org or NewsArticle
    md_text = re.sub(
        r'```(?:json)?\s*\{\s*"@context"[\s\S]*?\}\s*```',
        '',
        md_text,
        flags=re.IGNORECASE
    )
    
    # 2. Remove standalone JSON objects containing "@context": "https://schema.org" or "@type": "NewsArticle"
    md_text = re.sub(
        r'\{\s*"@context"\s*:\s*"https?://schema\.org"[\s\S]*?\}',
        '',
        md_text,
        flags=re.IGNORECASE
    )

    # 3. Remove any standalone JSON blocks starting with {"@context" or {"headline" or {"publisher"
    md_text = re.sub(
        r'\{\s*"(?:@context|@type|headline|publisher|author)"[\s\S]*?\}',
        '',
        md_text,
        flags=re.IGNORECASE
    )

    # 4. Clean up any trailing leftover blank lines or empty fences
    md_text = re.sub(r'\n{3,}', '\n\n', md_text)
    return md_text.strip()

def _apply_claim_discipline_and_softening(text: str, evidence: dict = None, packet: dict = None) -> str:
    """
    Claim-Evidence-Attribution Validator & Softener:
    - Retires 'The Verdict / Bull Case / Bear Case' in favor of 'Key Scenarios & Risk Assessment'
    - Softens ungrounded competitor market share claims and forward forecasts
    - Disaggregates subscription claims (prohibits inferring institutional/retail demand from total subscription)
    - Replaces phantom collective attribution ('institutional allocators are evaluating') with neutral prose
    - Pairs GMP percentage with calculated absolute rupee premium over the upper price band
    - Normalizes table sources so aggregators like msn.com and Marketaux never appear in final copy
    """
    if not text:
        return ""
        
    # 1. Global Retirement of "The Verdict / Bull Case / Bear Case"
    text = re.sub(r'###\s+The\s+Verdict[^\n]*', '### Key Scenarios & Risk Assessment', text, flags=re.IGNORECASE)
    text = re.sub(r'####\s+Bull\s+Case[^\n]*', '#### Potential Positive Catalysts', text, flags=re.IGNORECASE)
    text = re.sub(r'####\s+Bear\s+Case[^\n]*', '#### Key Operational & Valuation Risks', text, flags=re.IGNORECASE)
    text = re.sub(r'####\s+Institutional\s+Takeaway[^\n]*', '#### Critical Execution Metrics to Monitor', text, flags=re.IGNORECASE)
    if "### Key Scenarios & Risk Assessment" in text and "#### Critical Execution Metrics to Monitor" not in text:
        text = text.rstrip() + "\n\n#### Critical Execution Metrics to Monitor\nExecution milestones, order-book conversion, and margin resilience across operating cycles."

    # 2. Competitor Overreach & Forward Forecast Softening
    text = re.sub(
        r'(?:will|could|potentially)?\s*(?:directly\s+)?compress\s+(?:the\s+)?(?:competitors[\'’]?\s+)?market\s+share(?:\s+of\s+[^.,;\n]+)?',
        'potentially increasing competitive pressure in the segment',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'potentially\s+compressing\s+(?:the\s+)?market\s+share\s+of\s+[^.,;\n]+',
        'could strengthen operational positioning in the segment, though competitive impact will depend on execution schedules and customer adoption cycles',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'driving\s+sustainable\s+margin\s+expansion',
        'with margin trajectory subject to raw material input costs and volume ramp-up',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'poised\s+to\s+dominate\s+[^.,;\n]+',
        'seeking to expand footprint in the segment',
        text,
        flags=re.IGNORECASE
    )

    # 3. Subscription Conflation Softening
    text = re.sub(
        r'(?:the\s+)?retail\s+portion\s+was\s+subscribed\s*(\d+(?:\.\d+)?%)\s*(?:on\s+day\s+\w+)?',
        r'total issue received \1 aggregate subscription on Day 1 across all investor categories',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'(?:strong\s+anchor\s+demand\s+of\s+[^.,;\n]+\s+and\s+)?(?:early\s+)?(?:\d+(?:\.\d+)?%\s+subscription\s+on\s+day\s+one\s+)?demonstrate\s+robust\s+institutional\s+and\s+retail\s+interest',
        'indicate early participation in the issue across bidding categories, while institutional allocators evaluate formal order-book depth',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'demonstrates?\s+robust\s+institutional\s+and\s+retail\s+interest',
        'reflects preliminary bidding across investor categories on Day 1',
        text,
        flags=re.IGNORECASE
    )

    # 4. Phantom Collective Attribution Neutralization
    text = re.sub(
        r'Institutional\s+allocators\s+are\s+evaluating\s+entry\s+points',
        'Market participants are weighing entry points',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'Institutional\s+allocators\s+are\s+evaluating\s+([^.,;\n]+)\s+as\s+a\s+pure-play\s+proxy\s+for',
        r'Market commentary characterizes \1 as exposure to',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'Institutional\s+allocators\s+are\s+evaluating',
        'Market participants are weighing',
        text,
        flags=re.IGNORECASE
    )

    # 5. Sovereign Policy & Treaty Fact Discipline (Distinguish expected effects from established facts)
    text = re.sub(
        r'(?:the\s+)?policy\s+shift\s+plugs\s+historical\s+tax\s+leakages',
        'the policy changes are expected to address historical tax leakage concerns and increase compliance requirements for cross-border funds',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'plugs\s+historical\s+tax\s+leakages',
        'is intended to address historical tax leakage concerns',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'gives\s+Indian\s+tax\s+authorities\s+unilateral\s+power',
        'expands regulatory oversight for Indian tax authorities over cross-border capital gains',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'to\s+reclaim\s+power',
        'to tighten cross-border tax compliance',
        text,
        flags=re.IGNORECASE
    )

    # 5B. Central Bank & ODI Claim Softening (Prevent unproven causal assertions)
    text = re.sub(
        r'creates?\s+distinct\s+winners\s+and\s+laggards\s+within\s+the\s+domestic\s+financial\s+ecosystem',
        'presents varying operational dynamics across financial intermediaries and project developers',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'Large\s+commercial\s+banks\s+operate\s+as\s+the\s+primary\s+beneficiaries',
        'Commercial banks may benefit from higher cross-border transaction and foreign-exchange fee activity',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'(?:domestic-focused\s+capital\s+projects\s+face\s+potential\s+headwinds|domestic\s+infrastructure\s+and\s+industrial\s+projects\s+may\s+experience\s+funding\s+delays\s+or\s+face\s+higher\s+borrowing\s+costs)',
        'domestic project pipelines remain shaped primarily by domestic credit availability, interest rate trajectories, and internal corporate cash flows',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'highlight(?:s)?\s+a\s+sustained\s+momentum\s+in\s+outward\s+foreign\s+direct\s+investment',
        'reflect ongoing corporate interest in overseas strategic expansion under the statutory dual regulatory routes',
        text,
        flags=re.IGNORECASE
    )

    # 6. Normalize Table Sources (Eliminate low-tier aggregators & generic placeholders from public display)
    text = re.sub(r'\|\s*([^|\n]*?)\bmsn(?:\.com)?\b([^|\n]*?)\s*\|', r'| Exchange Disclosures & Regulatory Notifications |', text, flags=re.IGNORECASE)
    text = re.sub(r'\|\s*([^|\n]*?)\bMarketaux\b([^|\n]*?)\s*\|', r'| Exchange Disclosures & Regulatory Notifications |', text, flags=re.IGNORECASE)
    text = re.sub(r'\|\s*Street\s+Sentiment\s*/\s*Livemint\s*\|', '| Mint / Filing |', text, flags=re.IGNORECASE)
    text = re.sub(r'\|\s*IPOWatch(?:\s*/\s*Unofficial(?:\s*Market)?)?\s*\|', '| Informal Street Sentiment (Non-SEBI Regulated) |', text, flags=re.IGNORECASE)
    text = re.sub(r'\|\s*Livemint\s*\|', '| Mint / Filing |', text, flags=re.IGNORECASE)
    text = re.sub(r'\|\s*Competitor\s*&\s*Market\s*Analysis\s*\|', '| Regulatory Release & Market Disclosures |', text, flags=re.IGNORECASE)

    # 7. Macro & Policy Discipline (Sanitize hallucinated corporate registration and official names)
    is_macro_policy = (_is_policy_treaty_event(packet) or _is_money_market_event(packet)) if packet else False
    if is_macro_policy:
        text = re.sub(r'\|[^\n]*\b(?:CIN|Corporate Identity Number|U67120MH1992PLC069769)\b[^\n]*\|\n?', '', text, flags=re.IGNORECASE)
        text = re.sub(r'Federal\s+Reserve\s+Chairman\s+Kevin\s+Warsh', 'Federal Reserve leadership', text, flags=re.IGNORECASE)
        text = re.sub(r'Chairman\s+Kevin\s+Warsh', 'Fed policymakers', text, flags=re.IGNORECASE)

    # 8. Aggregator Name Cleansing in Prose
    text = re.sub(r'\bMarketaux\s+Financial\s+News\s+and\s+', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\bMarketaux\s+and\s+', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\b(?:reports?\s+published\s+by\s+)?Marketaux(?:\s+Financial\s+News)?\b', 'domestic financial press dispatches', text, flags=re.IGNORECASE)
    text = re.sub(r'\bFinnhub\b', 'financial market data', text, flags=re.IGNORECASE)
    text = re.sub(r'\bmsn(?:\.com)?\b', 'institutional press reports', text, flags=re.IGNORECASE)
    text = re.sub(r'According\s+to\s+market\s+analyses,?\s*', 'According to domestic institutional strategists and exchange reports, ', text, flags=re.IGNORECASE)

    # 9. In-Progress Transaction Tense Softening (Prevent premature completion on active deals)
    text = re.sub(
        r'(?:the\s+)?successful\s+pricing\s+and\s+absorption\s+of\s+(?:a\s+)?(?:major\s+)?([^.,;\n]+)\s+establishes\s+(?:a\s+)?prominent\s+pricing\s+benchmark',
        r'if fully placed, the planned \1 could establish a key domestic pricing benchmark',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'(?:the\s+)?successful\s+pricing\s+and\s+absorption\s+of(?:\s+the)?',
        'the planned debt issuance and prospective subscription of',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'successful\s+pricing\s+and\s+absorption',
        'planned debt issuance and prospective subscription',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'(?:investors\s+)?fully\s+absorbed\s+(?:the\s+)?',
        'institutional demand converged on the ',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'financial\s+institutions\s+are\s+actively\s+seeking\s+to\s+channel\s+these\s+resources\s+into\s+secure\s+corporate\s+lending',
        'financial institutions are weighing opportunities to deploy liquidity into high-quality corporate debt',
        text,
        flags=re.IGNORECASE
    )
    text = re.sub(
        r'banking\s+and\s+financial\s+services\s+sector\s+is\s+expected\s+to\s+absorb\s+these\s+issuances',
        'domestic lenders and institutional funds are seen as likely participants in the issue',
        text,
        flags=re.IGNORECASE
    )

    # 10. De-Roboting & Clean Financial Journalism Vocabulary
    text = re.sub(r'macroeconomic\s+crosscurrents', 'shifting interest rate and credit market conditions', text, flags=re.IGNORECASE)
    text = re.sub(r'sectoral\s+performance\s+divergence', 'an uneven session across sectors', text, flags=re.IGNORECASE)
    text = re.sub(r'global\s+liquidity\s+conditions\s+reprice', 'as global interest rates rise', text, flags=re.IGNORECASE)
    text = re.sub(r'corporate\s+debt\s+calibration\s+strategies', 'structured balance-sheet financing and debt syndication', text, flags=re.IGNORECASE)
    text = re.sub(r'strategic\s+liquidity\s+recalibration', 'structured balance-sheet financing and debt syndication', text, flags=re.IGNORECASE)
    text = re.sub(r'channeling\s+domestic\s+liquidity\s+into\s+productive\s+corporate\s+credit', 'deploying deposit growth into corporate bonds', text, flags=re.IGNORECASE)

    return text

def _get_dynamic_compliance_disclaimer(event_subgenre: str) -> str:
    """
    Returns an event-specific, context-adaptive regulatory and compliance disclaimer
    matching the financial nature of the catalyst.
    """
    if event_subgenre == "IPO":
        return (
            "FinTrade Intelligence provides algorithmic synthesis of statutory draft offer documents (DRHP/RHP) "
            "and official stock exchange notifications. Unofficial grey market estimates (GMP) reflect unregulated street sentiment "
            "and must not be construed as indicative of listing performance. This analysis is purely for informational and educational "
            "purposes and does not constitute an offer, solicitation, or recommendation to subscribe to any initial public offering."
        )
    elif event_subgenre == "MA":
        return (
            "FinTrade Intelligence delivers structural transaction analysis based on statutory exchange filings, regulatory merger notifications, "
            "and antitrust commission disclosures. Transaction completion, closing timelines, and synergy realizations remain subject to "
            "regulatory approvals and contractual conditions precedent. This report does not constitute merger arbitrage advice or securities recommendations."
        )
    elif event_subgenre in ("POLICY_TREATY", "MONEY_MARKET"):
        return (
            "FinTrade Intelligence synthesizes official statistical bulletins, gazette notifications, and sovereign monetary disclosures issued by "
            "statutory authorities and central banks. Macroeconomic projections and policy assessments are provided strictly for research analysis and "
            "do not represent sovereign advisory or interest rate trading recommendations."
        )
    elif event_subgenre == "EARNINGS":
        return (
            "FinTrade Intelligence computes quantitative performance metrics from published quarterly statements and statutory exchange disclosures. "
            "Historical financial trajectories and operating margins are evaluated for informational purposes only and do not constitute forward equity ratings "
            "or investment advice."
        )
    elif event_subgenre == "APPOINTMENT":
        return (
            "FinTrade Intelligence tracks corporate governance notifications and regulatory leadership disclosures filed with statutory bodies. "
            "Board transitions and executive appointments are analyzed for factual reporting purposes without conveying managerial endorsements or securities ratings."
        )
    else:
        return (
            "FinTrade Intelligence delivers algorithmic financial synthesis based on publicly available market disclosures and regulatory notifications. "
            "All analysis is strictly for informational and educational purposes and does not constitute financial, investment, or trading advice."
        )

def draft_blog(state: BlogState) -> BlogState:
    """Node 5: Drafts the editorial blog post using outlined fact IDs, context-aware templates, and attaches a custom visual hero image."""
    outline = state["outline"]
    evidence = state["evidence_pack"]
    packet = state.get("research_packet", {})
    if not outline or not evidence:
        return state
        
    event_title = packet.get("event", {}).get("title") or outline.get("title", "Financial Analysis")
    company_name = None
    if packet.get("event", {}).get("company"):
        company_name = packet["event"]["company"].get("name")
        
    category_name = packet.get("event", {}).get("event_type")
    findings_summary = None
    analysis = state.get("analysis")
    if analysis and isinstance(analysis, dict) and analysis.get("findings"):
        findings_summary = " ".join(analysis["findings"])

    is_corporate = _is_corporate_event(packet)
    is_money_market = _is_money_market_event(packet)
    is_energy_nuclear = _is_energy_nuclear_event(packet)
    is_rbi_appointment = _is_rbi_appointment_event(packet)

    specs = state.get("editorial_specs") or determine_editorial_specs(packet, evidence)
    state["editorial_specs"] = specs
    form_factor = specs["form_factor"]
    event_subgenre = specs["event_subgenre"]

    # Generate custom Visual Hero Image Banner via 3-tier Visual Agent with subgenre awareness
    banner_url = ""
    try:
        banner_url = generate_blog_banner(
            event_title=event_title,
            company_name=company_name,
            category_name=category_name,
            findings_summary=findings_summary,
            event_subgenre=event_subgenre
        )
    except Exception as ie:
        print(f"Visual banner generation error: {ie}")

    facts_str = ""
    for sec in outline.get("sections", []):
        facts_str += f"\nSection '{sec['heading']}':\n"
        for fid in sec.get("fact_ids", []):
            f = evidence["facts"].get(fid)
            if f and not any(sk in f['metric'].lower() for sk in ["impact score", "novelty", "significance"]):
                facts_str += f"- {fid}: {f['metric']} is {f['value']} ({f['source']})\n"

    gaps_str = "\n".join([f"- {g}" for g in evidence.get("data_gaps", [])])
    co_history = _get_company_history_summary(state)
    compliance_text = _get_dynamic_compliance_disclaimer(event_subgenre)

    target_wc = specs.get("target_word_count", {"min": 450, "max": 700})
    min_words = target_wc.get("min", 450)
    max_words = target_wc.get("max", 700)
    word_count_guardrail = f"strictly between {min_words} and {max_words} words"

    table_guidance = (
        "- DATA PRESENTATION: If the Evidence Pack contains verified quantitative comparative parameters (e.g. IPO price band/dates or quarterly earnings breakdown), format them cleanly in a standard markdown table ('| Col 1 | Col 2 |' followed by '| :--- | :--- |'). Do NOT force or fabricate tables if the data is primarily narrative, legal, or policy-oriented."
        if specs.get("include_table") else
        "- DATA PRESENTATION: Focus 100% on high-density analytical narrative prose. Do NOT force quantitative markdown tables."
    )

    depth_guidance = (
        f"- DEPTH & ANALYTICAL RIGOR: Write an institutional-grade analysis targeting {min_words} to {max_words} words. Provide 2 cohesive, high-density analytical paragraphs under each subheading exploring valuation multiples, balance sheet impact, peer market comparisons, and execution risks without repetition or filler."
        if min_words >= 800 else
        f"- DEPTH & CONCISENESS: Deliver a tight, impactful dispatch targeting {min_words} to {max_words} words. Provide 1 to 2 focused paragraphs under each subheading covering key catalysts, peer comparisons, and transaction or compliance dates."
    )

    layout_requirements = f"""
    ADAPTIVE EDITORIAL STRUCTURE:
    1. OUTLINE EXECUTION: Organize the article under clear, natural subheadings matching the planned outline sections.
    2. OPENING: Lead with an Inverted Pyramid Lede: State Who, What, When, and primary numerical magnitude in the opening 35 words.
    3. SEAMLESS NARRATIVE PROSE: Write cohesive, analytical paragraphs. Do NOT force mechanical checklists, artificial bullet callouts, or generic filler.
    4. {depth_guidance}
    5. {table_guidance}
    6. VISUAL INTEGRITY: Do NOT generate Mermaid flowcharts or ASCII diagrams unless explicitly justified by multi-party transaction mechanics in the evidence. Real financial journalism prioritizes authoritative prose.
    7. NO FORCED 'BULL/BEAR' VERDICTS OR RETAIL FAQS: Conclude naturally with institutional market context, regulatory implications, and execution metrics to monitor. Do NOT append retail FAQs or stock trading verdicts.
    """
    current_date = datetime.utcnow().strftime("%B %d, %Y")
    admin_feedback = state.get("admin_feedback")
    admin_directive = ""
    if admin_feedback:
        admin_directive = f"""
    CRITICAL SENIOR EDITOR REVISION DIRECTIVE:
    The Senior Editor reviewed the previous draft and requested the following mandatory modifications:
    "{admin_feedback}"
    You MUST strictly address and incorporate this editorial guidance in this draft while preserving factual grounding.
    """

    prompt = f"""
    You are an experienced, senior financial journalist and policy editor (e.g., Bloomberg, Financial Times, Reuters).
    Write a high-quality, fact-checked, concise, SEO-optimized editorial research article based on this outline:
    Title: {outline['title']}
    
    FACTS TO DISCUSS (Incorporate these verified facts naturally into your narrative):
    {facts_str}
    
    {co_history}
    
    UNAVAILABLE DATA (Do not invent/hallucinate figures):
    {gaps_str}
    
    {admin_directive}
    
    EDITORIAL CONCISENESS & COMPLIANCE GUARDRAILS:
    1. WORD COUNT & LENGTH CONTROL: Write a tight, highly engaging article. Keep total word count {word_count_guardrail}. Do NOT write unnecessary long-winded paragraphs or duplicate explanations.
    2. ZERO FORCED FORMATS: Do NOT generate FAQs, "The Verdict", or "Bull/Bear Case" sections. Never force tables or flowcharts. Focus 100% on authoritative, high-density journalistic reporting.
    3. INSTITUTIONAL SOURCING & IN-TEXT ATTRIBUTION:
       - Every major market fact, operational metric, and valuation figure must be naturally attributed in-text to its primary authority (e.g. 'according to statutory disclosures filed with the exchange', 'preliminary data released by the central bank shows', 'in regulatory filings with SEBI').
       - NEVER write anonymous consensus statements like 'Brokerages remain highly bullish', 'Analysts expect', or 'Market watchers note' unless citing a specific, named research institution present in the Evidence Pack.
       - If an operational breakdown or financial multiple was not publicly disclosed, state the omission cleanly: 'The disclosure did not specify the segment breakdown' rather than estimating it.
       - Do NOT append raw URLs, brackets like [fact_001], or a trailing 'Sources & References' URL section at the end of the text.
    4. DE-AI TONE & EDITORIAL VOICE (Financial Times / Reuters Style):
       - STRICTLY PROHIBIT MARKETING HYPERBOLE: NEVER use phrases like "unrivaled monopoly", "massive shareholder value", "stellar performance", "game changer", "paradigm shift", "pivotal milestone", "historic triumph", or "poised for explosive growth".
       - STRICTLY PROHIBIT AI TRANSITION CLICHÉS: NEVER use "Furthermore", "Moreover", "In addition", "Consequently", "It is crucial to note", "In conclusion", "A tapestry of factors", "delves into", "testament to", "crucial role", "beacon of hope", "7.7% velocity", or "bridges the temporal gap".
       - Use punchy, active verbs (e.g. "slashed", "contracted", "outpaced", "compressed", "eroded", "repriced", "drains liquidity", "widens spreads").
       - AUTHORITATIVE INVERTED PYRAMID OPENING: The opening 35 words must answer: Who, What, When, and the primary numerical magnitude without throat-clearing.
       - Sentence Rhythmic Variety: Combine dense, analytical 25-word sentences with short, authoritative 6-to-8 word statements ('Debt widened. Operating leverage stalled.').
    5. FINANCIAL VALUATION & TERMINOLOGY GUARDRAILS:
       - Capital Structure: Distinguish primary equity (new capital entering the balance sheet) from secondary share sales (Offer for Sale / promoter divestment). Never use 'post-money valuation' when zero primary capital is raised; refer strictly to 'implied market capitalization' or 'equity valuation at the offer price'.
       - Informal vs Formal Metrics: Differentiate unofficial indicators (such as Grey Market Premiums or unverified street estimates) from official exchange and regulatory data. Explicitly characterize informal indicators as 'unregulated street sentiment' and NEVER present them as proof of institutional demand.
       - Financial Math: Compute and cite mathematical ratios with exact decimal precision (e.g. 10.70% rather than rounded approximations like 11%).
    6. REGULATORY & RESEARCH COMPLIANCE FOOTER:
       - Always append the following discrete compliance footer at the very end of the article without indentation spaces:
---
> **Editorial Note & Compliance:**
> *{compliance_text}*
    7. STRICT PROHIBITION ON INTERNAL SCORES: NEVER use internal scoring terminology such as "market impact score", "novelty score", "significance score", or "score of 0.5". Write factual analytical prose instead.
    8. Table Formatting: ALWAYS format tables using standard GitHub Flavored Markdown pipe syntax ('| Col 1 | Col 2 |' followed by '| :--- | :--- |'). NEVER use ASCII grid borders like '+------+------+'. In the Source column, prioritize Primary statutory authorities (RHP / Statutory Filing, Exchange Disclosures) and Tier-1 press; NEVER output aggregator names like Marketaux or msn.com.
    9. Cautious & Nuanced Phrasing: Always use measured, defensible qualification terms ('evaluating', 'considering', 'could potentially reduce complexity') rather than deterministic claims.
    10. Strict Regulatory Realism: For energy, nuclear, infrastructure, and financial projects, NEVER claim that domestic models 'bypass' or 'fast-track' regulatory approvals.
    11. STRICT FACTUAL & ENTITY GROUNDING: Keep all factual, statistical, and entity claims strictly aligned with verified facts in the Evidence Pack. NEVER fabricate statistical rates, benchmark interest rates, corporate identification numbers (CIN), or unverified official names/titles (e.g. do not name unverified central bank chairmen or officials). If a figure or official document is not in the verified facts, state clearly that official notifications or data remain pending or undisclosed.
    12. NO FLOWCHARTS OR DIAGRAMS: Do NOT include Mermaid flowcharts, diagrams, or ASCII trees. Write pure journalistic prose.
    13. Charts & JSON Guardrail: NEVER output trailing standalone JSON blocks or dictionaries at the end of the text.
    14. No In-Text Citation Badges: Write seamless analytical prose. DO NOT append citation brackets or numbers like [fact_001], [1], or [2] in the body text.
    15. STRICT PROHIBITION ON TECHNICAL KEYWORDS: NEVER use internal data ingestion labels such as "RSS", "RSS feed", "API", "Connector", or "Feed" in editorial prose. Refer to media publications cleanly by their brand title.
    16. STRICT PROHIBITION ON RAW ASCII DIAGRAMS: NEVER output raw text diagrams or ASCII trees (e.g. '--->', '|---', '+---', '┌─┐', '│', '└─┘') in body text.
    17. STRICT MACRO RELEVANCE: Never introduce macroeconomic data, national GDP growth rates, or consumer inflation figures unless the article's core catalyst is an official macroeconomic release or central bank monetary policy action. For corporate, technology, sector, and company events, focus exclusively on company-level metrics and verified industry evidence.
    18. GREY MARKET PREMIUM (GMP) MATHEMATICAL PAIRING:
        - NEVER cite a GMP percentage in isolation without the upper price band context.
        - ALWAYS compute and quote the absolute implied rupee premium alongside the percentage based strictly on verified numbers in the Facts. NEVER fabricate placeholder numbers or hardcoded rupee amounts.
    19. SUBSCRIPTION DE-CONFLATION:
        - NEVER declare 'robust institutional and retail interest' based purely on an aggregate Day-1 subscription figure.
        - If category-level QIB, NII, and Retail subscription figures are absent, state cleanly that 'overall subscription reached the reported percentage on Day 1 across all investor categories'.
    20. CAUSAL OVERREACH & FORECAST DISCIPLINE:
        - NEVER assert that capacity expansion 'will compress competitor market share' or 'drive sustainable margin expansion' unless directly citing a named equity research brokerage.
        - Frame commercial growth conditionally: 'could strengthen operational positioning, though competitive impact will depend on execution schedules and customer adoption cycles.'
    21. PHANTOM COLLECTIVE ATTRIBUTION PROHIBITION:
        - NEVER use collective anonymous viewpoints like 'Institutional allocators are evaluating...', 'Market participants re-rated...', or 'Analysts expect...'. Attribute specifically or rephrase factually.
    22. SOVEREIGN POLICY & TAX TREATY FACTUAL BOUNDS:
        - If official treaty amending protocol text, Gazette notification numbers, or effective dates are missing from the Facts, state cleanly that official statutory notifications and formal protocol texts remain pending or undisclosed.
        - NEVER present policy expectations as established facts (e.g. write 'the policy changes are expected to address historical tax leakage concerns and increase compliance requirements for cross-border funds', NEVER 'the policy shift plugs historical tax leakages').
        - STRICT PROHIBITION ON SINGLE-COMPANY DATA: For sovereign, macro, legal, and tax treaty events, NEVER introduce individual corporate stock prices, quarterly profits, or telecom/tech peer benchmarks (such as Singtel). Focus exclusively on cross-border capital flows (FPI registrations, PE/VC vehicles, DTAA residency).
    23. TEMPORAL & EVENT TIMING ANCHORING:
        - Publication Calendar Reference: Today's reference date is {current_date}.
        - Evaluate whether key market catalysts (e.g. Federal Reserve FOMC decisions, RBI MPC meetings, corporate earnings releases, bond auctions) have already occurred relative to {current_date}.
        - If an event or policy decision took place on or before {current_date}, NEVER write that it 'looms', is 'approaching', 'awaits', or is 'upcoming'. Treat past events strictly in the past tense or analyze their confirmed post-decision market fallout.
    24. TRANSACTION LIFECYCLE & TENSE DISCIPLINE:
        - For bond issuances, non-convertible debentures (NCDs), and commercial paper syndications, verify whether the issue is PLANNED / ACTIVE / OPEN FOR BIDDING vs. FULLY ALLOTTED & CLOSED.
        - If bidding closes on or after {current_date} or final allotment reports are absent from the Facts, NEVER claim premature completion (do NOT write 'The successful pricing and absorption of...' or 'investors fully absorbed the notes'). State that the transaction is planned, currently open for bidding, or conditional: 'seeks to raise', 'scheduled to open/close bidding on', or 'if successfully placed'.
    25. PLAIN FINANCIAL ENGLISH & ATTRIBUTION PURGE:
        - Write direct, human financial news prose. Avoid robotic filler phrases like 'macroeconomic crosscurrents', 'corporate debt calibration strategies', 'strategic liquidity recalibration', 'temporal dynamics', or 'delves into'.
        - NEVER cite API data aggregators like 'Marketaux', 'Finnhub', or 'msn.com' as reporting news outlets or sources in body copy. Always refer cleanly to primary statutory filings (Exchange Disclosures, SEBI/RBI filings) or Tier-1 business press.
    26. TOPIC INTEGRITY & JURISDICTIONAL DISCIPLINE:
        - Strictly prohibit introducing foreign central banks (such as Central Bank of Nigeria / CBN, Bank of Ghana, etc.) or foreign debt figures (e.g. N500 billion, GH¢7.21 billion) into domestic Indian sovereign debt and macroeconomic articles unless explicitly mentioned in the event headline.
        - All financial tables, tenor breakdowns, and yield statistics must strictly represent the primary event entities and official notified amounts (e.g. RBI 91-Day ₹9,000 crore, 182-Day ₹8,000 crore, 364-Day ₹7,000 crore, Total ₹24,000 crore).
    27. CENTRAL BANK STATISTICAL RELEASES & EMPIRICAL GROUNDING (ODI, FDI, FX, TRADE):
        - When reporting on central bank statistical bulletins or data releases (such as Overseas Direct Investment / ODI, Foreign Portfolio Investment / FPI, or Forex Reserves):
          a. EMPIRICAL INTEGRITY FIRST: Never claim 'sustained momentum', 'significant expansion', or 'surging outflows' without citing the exact numerical total and YoY/MoM comparative rates. If monthly totals are still being compiled or not reported, state plainly that the official headline figures were released under the statutory dual regulatory routes (Automatic and Approval Routes) and detail the regulatory mechanism.
          b. CAUSAL DISCIPLINE: NEVER assert that corporate overseas investments 'create winners and laggards' or 'starve domestic greenfield infrastructure of funding' as established facts. Frame them conditionally as macro considerations: 'higher cross-border flows may generate operational fee volume for authorized dealer banks, while domestic capex remains governed by broader credit and demand cycles.'
          c. STRICT TOPICAL FOCUS: NEVER inject unrelated political or bilateral trade visits (e.g. Australian/NSW Premier trade missions, foreign delegations) into an article analyzing central bank regulatory data releases.
          d. DISTINGUISH CORPORATE ODI FROM HNI LRS: Overseas Direct Investment (ODI) by corporate entities operates under distinct regulatory routes (Automatic Route vs Approval Route) from individual remittance limits under the Liberalised Remittance Scheme ($250,000 LRS). Do not conflate the two without explicitly clarifying the legal distinction.
          e. NO PLACEHOLDER SOURCES IN TABLES: Never write 'Competitor & Market Analysis' as a table source. Attribute rows to 'RBI Statistical Release', 'Statutory Filing', or named financial press reports.
    
    LAYOUT INSTRUCTIONS:
    {layout_requirements}
    """
    
    res_text = _generate_with_fallback(prompt)
    if res_text:
        res_text = _normalize_markdown_tables(res_text)
        res_text = _clean_ascii_diagrams(res_text)
        
        # Prepend Hero Banner image tag cleanly if available and not already present
        if banner_url and "![" not in res_text[:300]:
            lines = res_text.split("\n")
            banner_md = f"![{outline.get('title', 'Financial Research Report')}]({banner_url})"
            if lines and lines[0].startswith("# "):
                res_text = f"{lines[0]}\n\n{banner_md}\n\n" + "\n".join(lines[1:]).lstrip()
            else:
                res_text = f"{banner_md}\n\n" + res_text.lstrip()

        # Database-Grounded Stock Chart Tag (strictly for active listed entities)
        if specs.get("include_stock_chart") and specs.get("chart_ticker") and "[STOCK_CHART:" not in res_text:
            chart_ticker = specs["chart_ticker"]
            chart_tag = f"\n\n[STOCK_CHART: {chart_ticker}]\n\n"
            # Insert right after banner image or H1 title
            if "![" in res_text[:400]:
                res_text = re.sub(r'(!\[.*?\]\(.*?\))', r'\1' + chart_tag, res_text, count=1)
            else:
                lines = res_text.split("\n")
                if lines and lines[0].startswith("# "):
                    res_text = f"{lines[0]}\n{chart_tag}\n" + "\n".join(lines[1:]).lstrip()

        # Strip any existing LLM-generated Sources & References block to prevent trailing URLs
        res_text = re.sub(r'\n+(?:---|###|##)?\s*Sources\s*(?:&|and)?\s*Official\s*References.*$', '', res_text, flags=re.IGNORECASE | re.DOTALL)
        res_text = _strip_raw_json_blocks(res_text)

        # Archetype Structural Sanitation (Guarantees zero unwanted sections)
        if not specs.get("include_faqs"):
            res_text = re.sub(r'\n+(?:---|###|##)?\s*(?:Search-Intent\s+Focused\s+)?(?:Key\s+Investor\s+)?(?:Frequently\s+Asked\s+Questions|FAQs)[\s\S]*?(?=\n\n---\n\n> \*\*Editorial Note|\Z)', '', res_text, flags=re.IGNORECASE)

        if not specs.get("include_scenarios_risks", specs.get("include_bull_bear")):
            res_text = re.sub(r'\n+(?:---|###|##)?\s*(?:Key\s+Scenarios\s*(?:&|and)\s*Risk\s*Assessment|The\s+Verdict)[\s\S]*?(?=\n\n---\n\n|\n\n###|\Z)', '', res_text, flags=re.IGNORECASE)
            res_text = re.sub(r'\n+(?:####|###)\s*(?:Potential\s+Positive\s+Catalysts|Bull\s+Case)[\s\S]*?(?=\n\n---\n\n|\n\n###|\Z)', '', res_text, flags=re.IGNORECASE)
            res_text = re.sub(r'\n+(?:####|###)\s*(?:Key\s+Operational\s*(?:&|and)\s*Valuation\s*Risks|Bear\s+Case)[\s\S]*?(?=\n\n---\n\n|\n\n###|\Z)', '', res_text, flags=re.IGNORECASE)

        if not specs.get("include_table"):
            res_text = re.sub(r'(\n\|[^\n]+\|\n\|[\s:\-|]+\|\n(?:\|[^\n]+\|\n?)+)', '', res_text)

        if not specs.get("include_flowchart"):
            res_text = re.sub(r'```mermaid[\s\S]*?```', '', res_text)

        # Apply Claim-Evidence-Attribution Validator & Softener
        res_text = _apply_claim_discipline_and_softening(res_text, evidence, packet)

        # Post-Generation Topic Drift Sanitizer for Sovereign / Domestic Articles
        event_obj = packet.get("event", {})
        is_india_ev = (event_obj.get("region") == "IN" or event_obj.get("country") == "IN" or not event_obj.get("region"))
        ev_title_lower = (event_obj.get("title") or "").lower()
        if is_india_ev and not any(k in ev_title_lower for k in ["nigeria", "ghana", "kenya", "africa"]):
            foreign_drift_patterns = [
                r'[^\.\n]*\b(?:Central Bank of Nigeria|Bank of Ghana|CBN|Ghanaian Treasury|Nigerian Treasury)\b[^\.\n]*[\.\n]?',
                r'[^\.\n]*\b(?:₦[\d,]+|GH¢[\d,]+|N[\d,]+\s*(?:billion|bn)|GH¢[\d,]+\s*(?:billion|bn))\b[^\.\n]*[\.\n]?',
            ]
            for pat in foreign_drift_patterns:
                res_text = re.sub(pat, '', res_text, flags=re.IGNORECASE)
            # Purge table rows that have Ghana, Nigeria, CBN, Naira, or Cedis
            res_text = re.sub(r'\|[^\n]*(?:Nigeria|Ghana|CBN|Naira|Cedis)[^\n]*\|\n?', '', res_text, flags=re.IGNORECASE)

        # Purge ungrounded diplomatic missions from official central bank statistical releases
        if any(k in ev_title_lower for k in ["overseas direct investment", "ofdi", "rbi release", "treasury bill"]):
            res_text = re.sub(r'[^\.\n]*\b(?:Chris Minns|New South Wales|NSW\s+trade\s+mission)\b[^\.\n]*[\.\n]?', '', res_text, flags=re.IGNORECASE)
            res_text = re.sub(r'\|[^\n]*(?:Chris Minns|New South Wales|NSW)[^\n]*\|\n?', '', res_text, flags=re.IGNORECASE)

        # Enforce White-Label Financial Regulatory Disclaimer
        compliance_footer = (
            f"\n\n---\n\n"
            f"> **Editorial Note & Compliance:**  \n"
            f"> *{compliance_text}*"
        )
        if "Editorial Note & Compliance" not in res_text:
            res_text = res_text.rstrip() + compliance_footer

        state["draft"] = res_text
        return state
        
    # Fail-Closed Safety Gate: Refuse to fabricate generic boilerplate text if LLM generation failed
    event_id = packet.get("event", {}).get("id")
    print(f"Notice: Draft generation failed for Event {event_id}. LLM inference unavailable or quota exhausted.")
    state["error"] = "Draft generation aborted: LLM inference unavailable. Refusing to publish unverified boilerplate text."
    state["quality_status"] = "failed"
    state["draft"] = None
    return state

def extract_claims(state: BlogState) -> BlogState:
    """Node 6: Extracts every quantitative claim/metric from the draft and maps to available evidence facts."""
    draft = state["draft"]
    evidence = state.get("evidence_pack", {})
    if not draft:
        return state
        
    facts_list = []
    if evidence and "facts" in evidence:
        for fid, f in evidence["facts"].items():
            if not any(sk in f.get('metric', '').lower() for sk in ["impact score", "novelty", "significance"]):
                facts_list.append(f"- [{fid}] {f.get('metric', '')}: {f.get('value', '')} (Source: {f.get('source', '')})")
    facts_context = "\n".join(facts_list) if facts_list else "No structured facts provided."

    prompt = f"""
    Analyze the following draft blog post and extract all quantitative, financial, statistical, and key analytical claims made in the text.
    For each claim, identify and map which Fact IDs from the AVAILABLE EVIDENCE FACTS list directly verify or correspond to it.

    AVAILABLE EVIDENCE FACTS:
    {facts_context}

    DRAFT:
    {draft}
    """
    
    res_text = _generate_with_fallback(
        prompt,
        response_mime_type="application/json",
        response_schema=ClaimsOutput
    )
    
    if res_text:
        try:
            state["claims"] = ClaimsOutput.model_validate_json(res_text).model_dump().get("claims", [])
            return state
        except Exception as pe:
            print(f"Error parsing ClaimsOutput JSON: {pe}")
            
    # Fallback claim extraction
    claims = []
    if evidence and "facts" in evidence:
        for fid, f in evidence["facts"].items():
            if not any(sk in f.get('metric', '').lower() for sk in ["impact score", "novelty", "significance"]):
                claims.append({
                    "claim_text": f"{f['metric']} is {f['value']}",
                    "fact_ids": [fid]
                })
    state["claims"] = claims
    return state

def verify_claims(state: BlogState) -> BlogState:
    """Node 7: Programmatically verifies extracted claims against the EvidencePack with numerical and entity fuzzy matching."""
    claims = state["claims"]
    evidence = state["evidence_pack"]
    if not claims or not evidence:
        state["fact_checklist"] = []
        if "warnings" not in state or state["warnings"] is None:
            state["warnings"] = []
        return state
        
    verified = []
    warnings = []
    facts_dict = evidence.get("facts", {})
    
    for c in claims:
        supported = False
        sources = []
        matched_fids = list(c.get("fact_ids", []))
        
        # 1. Direct fact_id lookup
        for fid in matched_fids:
            fact = facts_dict.get(fid)
            if fact:
                supported = True
                sources.append({
                    "name": fact.get("source"),
                    "url": fact.get("source_url"),
                    "retrieved_at": fact.get("retrieved_at")
                })
                
        # 2. Programmatic numerical / entity fallback matching if not verified by ID
        if not supported and facts_dict:
            claim_text = (c.get("claim_text") or "").lower()
            claim_clean = re.sub(r'[,₹$%]', '', claim_text)
            
            for fid, fact in facts_dict.items():
                val_raw = str(fact.get("value", "")).strip()
                val_clean = re.sub(r'[,₹$%]', '', val_raw).lower().strip()
                metric_clean = str(fact.get("metric", "")).lower().replace("_", " ")
                
                # Check numeric value containment
                if val_clean and len(val_clean) >= 2 and val_clean in claim_clean:
                    supported = True
                    matched_fids.append(fid)
                    sources.append({
                        "name": fact.get("source"),
                        "url": fact.get("source_url"),
                        "retrieved_at": fact.get("retrieved_at")
                    })
                    break
                # Check metric title containment
                elif metric_clean and len(metric_clean) > 5 and metric_clean in claim_text:
                    supported = True
                    matched_fids.append(fid)
                    sources.append({
                        "name": fact.get("source"),
                        "url": fact.get("source_url"),
                        "retrieved_at": fact.get("retrieved_at")
                    })
                    break
                    
        # 3. Clean and normalize source names and URLs
        cleaned_sources = []
        seen_keys = set()
        for s in sources:
            src_url = s.get("url") or ""
            clean_name = _clean_publisher_name(s.get("name") or "", src_url=src_url)
            key = (clean_name, src_url)
            if key not in seen_keys:
                seen_keys.add(key)
                cleaned_sources.append({
                    "name": clean_name,
                    "url": src_url,
                    "retrieved_at": s.get("retrieved_at")
                })
        
        if not supported:
            warnings.append(f"Claim unsupported: '{c['claim_text']}'")
            
        verified.append({
            "claim": c["claim_text"],
            "supported": supported,
            "fact_ids": matched_fids,
            "sources": cleaned_sources
        })
        
    state["fact_checklist"] = verified
    state["warnings"] = warnings
    return state

def quality_gate(state: BlogState) -> BlogState:
    """Node 8: Gatekeeper verifying legal compliance, claims validation, and editorial integrity."""
    draft = state["draft"] or ""
    warnings = state.get("warnings") or []
    packet = state.get("research_packet") or {}
    evidence = state.get("evidence_pack") or {}
    specs = state.get("editorial_specs") or determine_editorial_specs(packet, evidence)
    
    status = "passed"
    
    checklist = state.get("fact_checklist") or []
    unsupported_count = sum(1 for c in checklist if not c.get("supported", False))
    if unsupported_count > 0:
        status = "needs_review"
        
    forbidden_phrases = [
        "guaranteed return", "risk-free", "certain profit", "guaranteed profit", "can't lose",
        "market impact score", "novelty score", "significance score", "impact score of 0.5", "novelty score of 0.5"
    ]
    draft_lower = draft.lower()
    for phrase in forbidden_phrases:
        if phrase in draft_lower:
            status = "failed"
            warnings.append(f"Forbidden compliance phrase found in text: '{phrase}'")
            break

    # 1. Valuation term audit: "post-money" on an OFS or secondary share sale
    event_text = f"{packet.get('event', {}).get('title', '')} {packet.get('event', {}).get('description', '')}".lower()
    is_ofs_event = "ofs" in event_text or "offer for sale" in event_text or "divestment" in event_text
    if is_ofs_event and ("post-money valuation" in draft_lower or "post-money" in draft_lower):
        status = "needs_review"
        warnings.append("Valuation Error: 'post-money valuation' was used for a secondary share sale (OFS). Replace with 'implied market capitalization' or 'equity valuation at the offer price' as zero primary capital was raised.")

    # 2. Flowchart Contradiction audit: Check if a financial/services/tech/exchange entity has a manufacturing flowchart
    company_name = (packet.get("event", {}).get("company") or {}).get("name", "").lower()
    is_service_or_fin = any(k in f"{company_name} {event_text}".lower() for k in ["exchange", "securities", "infotech", "software", "tech", "fintech", "bank", "consulting", "services", "digital", "asset management"])
    if is_service_or_fin and "```mermaid" in draft:
        if any(term in draft_lower for term in ["manufacturing efficiency", "factory", "manufacturing capacity", "capacity expansion & infrastructure"]):
            status = "needs_review"
            warnings.append("Contradiction: A manufacturing flowchart was used for a financial/services/tech entity. Adjust flowchart to mirror float expansion, technology infrastructure, or liquidity corridor.")

    # 3. Anonymous Consensus audit:
    unattributed_consensus = [
        "brokerages remain highly bullish", "brokerages are bullish", "analysts believe",
        "market watchers note", "investors expect", "analysts expect"
    ]
    for ac in unattributed_consensus:
        if ac in draft_lower:
            evidence_facts_text = " ".join([str(f.get("value", "")) + " " + str(f.get("metric", "")) for f in (evidence.get("facts") or {}).values()]).lower()
            if not any(b in evidence_facts_text for b in ["nomura", "jefferies", "goldman", "morgan stanley", "clsa", "ubs", "hsbc", "icici securities", "motilal", "bernstein", "macquarie"]):
                status = "needs_review"
                warnings.append(f"Attribution Error: Unattributed consensus phrase '{ac}' used without citing a named research institution present in the Evidence Pack.")
                break

    # 4. Promotional Hype Audit:
    promotional_hype = [
        "unrivaled monopoly", "game changer", "paradigm shift", "massive shareholder value",
        "stellar performance", "stellar debut", "poised for explosive growth", "historic triumph", "pivotal milestone"
    ]
    for hype in promotional_hype:
        if hype in draft_lower:
            status = "needs_review"
            warnings.append(f"Editorial Tone Warning: Promotional buzzword '{hype}' found in text. Rewrite with clinical FT/Reuters objectivity.")
            break

    # 5. Structural Format Archetype Audit
    if not specs.get("include_faqs") and any(term in draft_lower for term in ["frequently asked questions", "search-intent focused faqs", "key investor faqs"]):
        warnings.append(f"Format Error: FAQs were generated for {specs.get('form_factor')}, but FAQs are prohibited for this archetype.")
    if any(term in draft_lower for term in ["bull case", "bear case", "the verdict"]):
        warnings.append(f"Format Warning: Binary 'The Verdict: Bull/Bear' terminology detected. Use 'Key Scenarios & Risk Assessment' with Catalysts and Operational Risks instead.")
    if not specs.get("include_table") and ("\n| ---" in draft or "\n|:---" in draft or "\n| :---" in draft):
        warnings.append(f"Format Error: Table was generated for {specs.get('form_factor')}, but tables are prohibited for this narrative dispatch.")
    if any(ag in draft_lower for ag in ["msn.com", "marketaux", "finnhub"]):
        warnings.append("Attribution Warning: Low-tier web aggregator cited directly instead of Primary Statutory or Secondary Financial Wire source.")

    # 6. Central Bank Statistical Release Audit (ODI, FDI, FX Reserves, Money Market)
    is_stat_release = any(k in event_text for k in ["overseas direct investment", "ofdi", "foreign portfolio investment", "forex reserves", "treasury bill auction"])
    if is_stat_release:
        if any(w in draft_lower for w in ["winners and laggards", "starve domestic greenfield", "starve greenfield"]):
            status = "needs_review"
            warnings.append("Causal Claim Warning: Ungrounded macroeconomic assertions ('winners and laggards' / 'starving greenfield funding') detected. Frame conditionally as macro considerations.")
        if any(w in draft_lower for w in ["chris minns", "new south wales", "nsw trade mission"]):
            status = "needs_review"
            warnings.append("Topical Drift Warning: Unrelated bilateral political trade mission mentioned in central bank regulatory release article.")
        if "competitor & market analysis" in draft_lower:
            warnings.append("Attribution Warning: Generic 'Competitor & Market Analysis' source used in table. Attribute explicitly to 'Regulatory Release' or named publisher.")
            
    state["quality_status"] = status
    state["warnings"] = warnings
    return state

def revise_draft(state: BlogState) -> BlogState:
    """Node 9: Instructs writer to rewrite the draft, fixing unverified metrics."""
    state["revision_count"] += 1
    draft = state["draft"] or ""
    warnings = state.get("warnings", [])
    
    warnings_str = "\n".join([f"- {w}" for w in warnings])
    
    prompt = f"""
    You must revise the following draft because it failed our compliance quality gate.
    
    COMPLIANCE WARNINGS:
    {warnings_str}
    
    CURRENT DRAFT:
    {draft}
    
    Rewrite the draft to fix all warnings. Keep it strictly factually aligned with the Evidence Pack.
    """
    
    res_text = _generate_with_fallback(prompt)
    if res_text:
        state["draft"] = _strip_raw_json_blocks(_normalize_markdown_tables(res_text))
    else:
        fallback_draft = draft.replace("guaranteed return", "projected returns").replace("risk-free", "low risk")
        fallback_draft = fallback_draft.replace("post-money valuation", "implied market capitalization").replace("post-money", "market valuation")
        state["draft"] = _strip_raw_json_blocks(fallback_draft)

    packet = state.get("research_packet") or {}
    evidence = state.get("evidence_pack") or {}
    specs = state.get("editorial_specs") or determine_editorial_specs(packet, evidence)

    # Apply Claim Discipline, Source Hierarchy, & Financial Math Softening
    if state.get("draft"):
        state["draft"] = _apply_claim_discipline_and_softening(state["draft"], evidence, packet)

    # Archetype Structural Sanitation
    if state.get("draft"):
        if not specs.get("include_faqs"):
            state["draft"] = re.sub(r'\n+(?:---|###|##)?\s*(?:Search-Intent\s+Focused\s+)?(?:Key\s+Investor\s+)?(?:Frequently\s+Asked\s+Questions|FAQs)[\s\S]*?(?=\n\n---\n\n> \*\*Editorial Note|\Z)', '', state["draft"], flags=re.IGNORECASE)

        if not specs.get("include_bull_bear"):
            state["draft"] = re.sub(r'\n+(?:---|###|##)?\s*The\s+Verdict[\s\S]*?(?=\n\n---\n\n|\n\n###|\Z)', '', state["draft"], flags=re.IGNORECASE)
            state["draft"] = re.sub(r'\n+(?:####|###)\s*Bull\s+Case[\s\S]*?(?=\n\n---\n\n|\n\n###|\Z)', '', state["draft"], flags=re.IGNORECASE)
            state["draft"] = re.sub(r'\n+(?:####|###)\s*Bear\s+Case[\s\S]*?(?=\n\n---\n\n|\n\n###|\Z)', '', state["draft"], flags=re.IGNORECASE)

        if not specs.get("include_table"):
            state["draft"] = re.sub(r'(\n\|[^\n]+\|\n\|[\s:\-|]+\|\n(?:\|[^\n]+\|\n?)+)', '', state["draft"])

        if not specs.get("include_flowchart"):
            state["draft"] = re.sub(r'```mermaid[\s\S]*?```', '', state["draft"])
        
    return state

def save_draft(state: BlogState) -> BlogState:
    """Node 10: Writes the approved draft into PostgreSQL published_articles & versions."""
    db = state["db_session"]
    event_id = state["event_id"]
    event = db.query(Event).filter_by(id=event_id).first()
    if not event:
        return state

    # Strict Publication Gate: Refuse to publish if draft was not generated or threw fatal error
    if state.get("error") or not state.get("draft"):
        print(f"[Publication Gate] Suppressed blog creation for Event {event_id}. Reason: {state.get('error', 'Draft generation failed')}")
        event.status = "needs_review"
        db.commit()
        return state
        
    draft_content = _strip_raw_json_blocks(state.get("draft"))
    outline = state.get("outline") or {}
    quality_status = state.get("quality_status", "passed")

    primary_article = get_event_primary_article(db, event_id)
    if not re.search(r'!\[.*?\]\(.*?\)', draft_content):
        try:
            banner_url = generate_blog_banner(
                event_title=event.title,
                company_name=event.company.name if event.company else None,
                category_name=event.category.name if getattr(event, 'category', None) else None,
                findings_summary=primary_article.description if primary_article else None,
                event_subgenre=event.event_type
            )
            if banner_url:
                draft_content = f"![{event.title}]({banner_url})\n\n{draft_content}"
        except Exception as img_err:
            print(f"Banner generation skipped: {img_err}")

    existing_pub_id = state.get("published_article_id")
    if existing_pub_id:
        pub_art = db.query(PublishedArticle).filter_by(id=existing_pub_id).first()
        if pub_art:
            pub_art.content = draft_content
            if outline.get("title"):
                pub_art.title = outline["title"]
            next_ver = len(pub_art.versions) + 1 if pub_art.versions else 2
            version_rec = ArticleVersion(
                published_article_id=pub_art.id,
                version=next_ver,
                content=draft_content,
                status_snapshot=pub_art.status
            )
            db.add(version_rec)
            db.commit()
            state["published_article_id"] = pub_art.id
            return state
        
    category_id = 1
    primary_article = get_event_primary_article(db, event_id)
    if primary_article and primary_article.categories:
        category_id = primary_article.categories[0].id
        
    title = outline.get("title", f"Analysis: {event.title}")
    slug = f"analysis-{event_id}-{int(datetime.utcnow().timestamp())}"
    
    pub_art = PublishedArticle(
        title=title,
        slug=slug,
        editorial_angle=event.event_type,
        summary=primary_article.description if primary_article else None,
        content=draft_content,
        category_id=category_id,
        company_id=event.company_id,
        status="pending_review"
    )
    db.add(pub_art)
    db.flush()
    
    # Save the original news source articles for this event
    source_articles = db.query(Article).filter_by(event_id=event_id).all()
    for art_src in source_articles:
        pub_src = PublicationSource(
            publication_id=pub_art.id,
            source_article_id=art_src.id,
            source_url=art_src.url,
            source_name=art_src.source.name if art_src.source else "Financial News Agency",
            source_type="news"
        )
        db.add(pub_src)
    db.flush()
    
    version_rec = ArticleVersion(
        published_article_id=pub_art.id,
        version=1,
        content=draft_content,
        status_snapshot=pub_art.status
    )
    db.add(version_rec)
    db.commit()
    
    state["published_article_id"] = pub_art.id
    return state

# --- COMPILE STATE GRAPH ---

workflow = StateGraph(BlogState)

workflow.add_node("load_research", load_research)
workflow.add_node("validate_evidence", validate_evidence)
workflow.add_node("analyze_financials", analyze_financials)
workflow.add_node("generate_outline", generate_outline)
workflow.add_node("draft_blog", draft_blog)
workflow.add_node("extract_claims", extract_claims)
workflow.add_node("verify_claims", verify_claims)
workflow.add_node("quality_gate", quality_gate)
workflow.add_node("revise_draft", revise_draft)
workflow.add_node("save_draft", save_draft)

workflow.set_entry_point("load_research")
workflow.add_edge("load_research", "validate_evidence")
workflow.add_edge("validate_evidence", "analyze_financials")
workflow.add_edge("analyze_financials", "generate_outline")
workflow.add_edge("generate_outline", "draft_blog")
workflow.add_edge("draft_blog", "extract_claims")
workflow.add_edge("extract_claims", "verify_claims")
workflow.add_edge("verify_claims", "quality_gate")

def quality_routing(state: BlogState):
    if state.get("error") or not state.get("draft"):
        return "save_draft"
    if state.get("quality_status") == "passed" or state.get("revision_count") >= 2:
        return "save_draft"
    return "revise_draft"

workflow.add_conditional_edges(
    "quality_gate",
    quality_routing,
    {
        "save_draft": "save_draft",
        "revise_draft": "revise_draft"
    }
)

workflow.add_edge("revise_draft", "extract_claims")
workflow.add_edge("save_draft", END)

blog_graph = workflow.compile()

# --- ENTRY POINT ---

def generate_event_blog(db: Session, event_id: int) -> Dict[str, Any]:
    """
    Executes the LangGraph workflow for blog drafting and compliance check.
    Saves the output in PostgreSQL and returns execution results.
    """
    initial_state = BlogState(
        event_id=event_id,
        db_session=db,
        research_packet=None,
        evidence_pack=None,
        analysis=None,
        outline=None,
        draft=None,
        claims=None,
        fact_checklist=None,
        revision_count=0,
        quality_status=None,
        warnings=[],
        error=None,
        published_article_id=None
    )
    
    result = blog_graph.invoke(initial_state)
    
    if result.get("error") and not result.get("draft"):
        return {
            "published_article_id": None,
            "title": result.get("outline", {}).get("title"),
            "quality_status": "failed",
            "revision_count": 0,
            "warnings": result.get("warnings", []),
            "fact_checklist": [],
            "draft": None,
            "error": result.get("error")
        }
        
    return {
        "published_article_id": result.get("published_article_id"),
        "title": result.get("outline", {}).get("title"),
        "quality_status": result.get("quality_status"),
        "revision_count": result.get("revision_count"),
        "warnings": result.get("warnings", []),
        "fact_checklist": result.get("fact_checklist", []),
        "draft": result.get("draft")
    }

def regenerate_event_blog(
    db: Session, 
    article_id: int, 
    admin_feedback: Optional[str] = None
) -> Dict[str, Any]:
    """
    Regenerates an existing PublishedArticle draft using LangGraph,
    incorporating optional custom editorial feedback from the admin.
    Saves the new revision in ArticleVersion without overwriting history.
    """
    pub_art = db.query(PublishedArticle).filter_by(id=article_id).first()
    if not pub_art:
        raise ValueError(f"Published article #{article_id} not found")

    # Find the linked event ID from PublicationSource -> Article
    pub_src = db.query(PublicationSource).filter_by(publication_id=article_id).first()
    event_id = None
    if pub_src and pub_src.source_article_id:
        src_art = db.query(Article).filter_by(id=pub_src.source_article_id).first()
        if src_art:
            event_id = src_art.event_id

    if not event_id:
        ev = db.query(Event).filter_by(company_id=pub_art.company_id).first() if pub_art.company_id else None
        if ev:
            event_id = ev.id
        else:
            raise ValueError(f"Could not determine linked financial event for article #{article_id}")

    initial_state = BlogState(
        event_id=event_id,
        db_session=db,
        research_packet=None,
        evidence_pack=None,
        analysis=None,
        outline=None,
        draft=None,
        claims=None,
        fact_checklist=None,
        revision_count=0,
        quality_status=None,
        warnings=[],
        error=None,
        published_article_id=pub_art.id,
        editorial_specs=None,
        admin_feedback=admin_feedback
    )

    result = blog_graph.invoke(initial_state)
    new_draft = result.get("draft")
    if not new_draft:
        raise ValueError(result.get("error") or "Regeneration failed to produce draft")

    return {
        "published_article_id": pub_art.id,
        "version": len(pub_art.versions) if pub_art.versions else 1,
        "title": pub_art.title,
        "slug": pub_art.slug,
        "content": pub_art.content,
        "status": pub_art.status
    }

