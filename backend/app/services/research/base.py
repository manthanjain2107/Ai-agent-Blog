from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any

class Fact(BaseModel):
    metric: str = Field(description="The name of the metric, e.g. 'revenue', 'net_income', 'interest_rate'")
    value: Any = Field(description="The numeric or categorical value of the metric")
    currency: Optional[str] = Field(None, description="The currency unit if applicable (e.g. 'USD', 'INR')")
    period: str = Field(description="The period this fact covers, e.g. 'FY2025', 'Q3_2024', '2026-08-10'")
    source: str = Field(description="The origin source of the fact (e.g. 'SEC 10-K', 'RBI Circular')")
    source_url: Optional[str] = Field(None, description="Direct link to source document")
    retrieved_at: str = Field(description="ISO timestamp of when the data was retrieved")

class ResearchPacket(BaseModel):
    event: Dict[str, Any] = Field(description="Core event metrics: id, title, event_type, region, latest_update_at")
    current_facts: List[Fact] = Field(default_factory=list, description="Factual metrics extracted from the current event's articles")
    historical_events: List[Dict[str, Any]] = Field(default_factory=list, description="List of previous related events from PostgreSQL")
    historical_articles: List[Dict[str, Any]] = Field(default_factory=list, description="List of past related news coverage")
    official_disclosures: List[Fact] = Field(default_factory=list, description="Historical official disclosures/filings as structured facts")
    comparable_events: List[Dict[str, Any]] = Field(default_factory=list, description="List of semantically similar comparable events")
    market_context: Optional[Dict[str, Any]] = Field(None, description="Market data indicators (stock charts, trends) or data gap notes")
    industry_ripple_effects: Optional[Dict[str, Any]] = Field(None, description="Competitor dynamics, direct beneficiaries, pressured firms, and sector realignment")
    macro_context: Optional[Dict[str, Any]] = Field(None, description="Macroeconomic indicators (inflation, policy rate) or data gap notes")
    previous_publications: List[Dict[str, Any]] = Field(default_factory=list, description="Memory of previous articles written by our system")
    web_grounding: Optional[Dict[str, Any]] = Field(None, description="Gemini Google Search Grounding & Multi-Source Live Web Historical Data")
    free_web_research: Optional[Dict[str, Any]] = Field(None, description="Free Google News RSS & DuckDuckGo Web Research & Historical Context")
    sources: List[Dict[str, Any]] = Field(default_factory=list, description="Publisher list with URL and trust credentials")
    data_gaps: List[str] = Field(default_factory=list, description="List of fields or metrics that were unavailable")

