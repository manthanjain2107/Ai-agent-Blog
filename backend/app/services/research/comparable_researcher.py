from typing import Dict, Any, List
from datetime import datetime
from sqlalchemy.orm import Session
import sqlalchemy as sa
import re

from backend.app.db.models import Event, Company, Article

def _get_topic_keywords(title: str) -> List[str]:
    if not title:
        return []
    clean = re.sub(r'[^\w\s]', ' ', title.lower())
    stop_words = {'with', 'from', 'this', 'that', 'have', 'more', 'over', 'into', 'under', 'were', 'been', 'their', 'result', 'results', 'august', 'july', 'june', 'dated'}
    return [w for w in clean.split() if len(w) >= 4 and w not in stop_words]

from backend.app.services.research.free_web_researcher import fetch_free_web_research

def search_comparable_events(db: Session, event_id: int) -> Dict[str, Any]:
    """
    Comparable Event Researcher Node:
    Historical and comparable research is powered 100% by free Google News RSS and DuckDuckGo search.
    """
    web_res = fetch_free_web_research(db, event_id)
    comparables = []
    if web_res.get("status") == "success" and web_res.get("data"):
        comparables = web_res["data"].get("comparable_events", [])
    
    return {
        "status": "success",
        "source": "Google News RSS & DuckDuckGo",
        "reason": None,
        "data_freshness": "fresh",
        "data": comparables
    }

