from typing import Dict, Any, List
from datetime import datetime
from sqlalchemy.orm import Session
import sqlalchemy as sa

import urllib.parse
import xml.etree.ElementTree as ET
import urllib.request

from backend.app.db.models import Article, Event, Source, Company
from backend.app.services.research.sec_data import fetch_sec_xbrl_facts

def _fetch_bse_announcements(company_name: str, ticker: str = None) -> List[Dict[str, Any]]:
    """Fetches official corporate announcements for Indian equities from BSE/NSE exchange RSS stream."""
    items = []
    search_term = (company_name or ticker or "").strip()
    if not search_term:
        return items
        
    encoded_query = urllib.parse.quote(f"{search_term} site:bseindia.com OR site:nseindia.com")
    rss_url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-IN&gl=IN&ceid=IN:en"
    
    try:
        req = urllib.request.Request(rss_url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(req, timeout=5) as resp:
            xml_data = resp.read()
            root = ET.fromstring(xml_data)
            for item in root.findall('.//item')[:3]:
                title = item.find('title').text if item.find('title') is not None else ""
                link = item.find('link').text if item.find('link') is not None else "https://www.bseindia.com"
                pub_date = item.find('pubDate').text if item.find('pubDate') is not None else ""
                if title:
                    items.append({
                        "metric": "Exchange Corporate Disclosure",
                        "value": title[:200],
                        "period": pub_date[:16] if pub_date else "Recent",
                        "source": "BSE / NSE Corporate Actions",
                        "source_url": link,
                        "retrieved_at": datetime.utcnow().isoformat()
                    })
    except Exception as e:
        print(f"Notice: Exchange Announcement fetch notice: {e}")
    return items



def get_official_evidence(db: Session, event_id: int) -> Dict[str, Any]:
    """
    Official Source Researcher Node:
    Gathers regulatory filings, exchange disclosures, and official announcements.
    If the event is associated with a company having a CIK, it pulls SEC EDGAR details.
    Does not use an LLM (deterministic).
    """
    try:
        event = db.query(Event).filter_by(id=event_id).first()
        if not event:
            return {
                "status": "unavailable",
                "source": "OfficialSources",
                "reason": f"Event {event_id} not found",
                "data_freshness": "stale",
                "data": []
            }

        official_articles = []
        sec_facts = []

        # 1. Fetch SEC Edgar facts or BSE Exchange disclosures if linked to a company
        bse_facts = []
        if event.company_id:
            company = db.query(Company).filter_by(id=event.company_id).first()
            if company:
                if company.sec_cik:
                    facts = fetch_sec_xbrl_facts(company.sec_cik, company.name)
                    sec_facts = [
                        {
                            "metric": f.metric,
                            "value": f.value,
                            "currency": f.currency,
                            "period": f.period,
                            "source": f.source,
                            "source_url": f.source_url,
                            "retrieved_at": f.retrieved_at
                        } for f in facts
                    ]
                # Also query BSE exchange announcements for Indian company tickers
                bse_facts = _fetch_bse_announcements(company.name, company.ticker)


        # 2. Get official articles associated with this event from regulatory/exchange/government sources
        articles = db.query(Article).join(Source).filter(
            Article.event_id == event_id,
            sa.or_(
                Source.source_type == "official",
                Source.source_type == "exchanges",
                Source.source_type == "government"
            )
        ).all()

        for art in articles:
            official_articles.append({
                "id": art.id,
                "title": art.title,
                "url": art.url,
                "source_name": art.source.name,
                "source_type": art.source.source_type,
                "published_at": art.published_at.isoformat() if art.published_at else None,
                "attachment_url": art.attachment_url,
                "document_type": art.document_type
            })

        all_disclosures = sec_facts + bse_facts
        data = {
            "sec_disclosures": all_disclosures,
            "regulatory_articles": official_articles
        }

        # If both are empty, status is "partial" or "success" with empty data
        status = "success"
        if not all_disclosures and not official_articles:
            status = "partial"


        return {
            "status": status,
            "source": "OfficialSources",
            "reason": None,
            "data_freshness": "fresh",
            "data": data
        }

    except Exception as e:
        return {
            "status": "unavailable",
            "source": "OfficialSources",
            "reason": str(e),
            "data_freshness": "stale",
            "data": []
        }
