import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from typing import Dict, Any, List
from datetime import datetime
from sqlalchemy.orm import Session
from google import genai

from backend.app.config import settings
from backend.app.db.models import Event, Company, Article

def _fetch_google_news_rss(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    """Fetches historical headline snippets and links from Google News RSS feed."""
    encoded_query = urllib.parse.quote(f"{query} site:moneycontrol.com OR site:livemint.com OR site:economictimes.indiatimes.com")
    rss_url = f"https://news.google.com/rss/search?q={encoded_query}&hl=en-IN&gl=IN&ceid=IN:en"
    items = []
    try:
        req = urllib.request.Request(rss_url, headers={'User-Agent': 'Mozilla/5.0'})

        with urllib.request.urlopen(req, timeout=5) as resp:
            xml_data = resp.read()
            root = ET.fromstring(xml_data)
            for item in root.findall('.//item')[:limit]:
                title = item.find('title').text if item.find('title') is not None else ""
                link = item.find('link').text if item.find('link') is not None else ""
                pub_date = item.find('pubDate').text if item.find('pubDate') is not None else ""
                if title:
                    items.append({
                        "title": title,
                        "url": link,
                        "published_at": pub_date,
                        "source": "Google News RSS"
                    })
    except Exception as e:
        print(f"Warning: Google News RSS fetch notice: {e}")
    return items

def fetch_gemini_web_research(db: Session, event_id: int) -> Dict[str, Any]:
    """
    Gemini Web Researcher Node:
    Calls Gemini API with Google Search Grounding targeted at trusted Indian financial & regulatory domains
    (RBI, SEBI, NSE, BSE, Moneycontrol, Mint, Economic Times) and merges Google News RSS feed items.
    """
    try:
        event = db.query(Event).filter_by(id=event_id).first()
        if not event:
            return {
                "status": "unavailable",
                "source": "Gemini Grounding / Google Search",
                "reason": f"Event {event_id} not found",
                "data": {}
            }

        event_title = event.title
        company_name = None
        if event.company_id:
            company = db.query(Company).filter_by(id=event.company_id).first()
            if company:
                company_name = company.name

        # 1. Fetch Google News RSS Snippets
        rss_items = _fetch_google_news_rss(event_title, limit=5)

        # 2. Call Gemini API with Google Search Grounding
        web_text = ""
        grounding_sources = []
        
        if settings.GEMINI_API_KEY:
            try:
                client = genai.Client(api_key=settings.GEMINI_API_KEY)
                
                prompt = f"""
                Perform a targeted search across trusted Indian financial & regulatory domains:
                (site:rbi.org.in OR site:sebi.gov.in OR site:bseindia.com OR site:nseindia.com OR site:moneycontrol.com OR site:livemint.com OR site:economictimes.indiatimes.com)

                Find historical background, past regulatory precedents, and numerical facts for:
                EVENT: {event_title}
                COMPANY: {company_name or 'N/A'}
                CATEGORY: {event.event_type}

                Provide a concise factual summary with:
                1. Key historical precedent or past event date.
                2. Official statutory/policy context (RBI, SEBI, or Ministry rules).
                3. Verified numerical benchmarks reported in primary media.
                """

                candidate_models = ["gemini-3.6-flash", "gemini-3.5-flash"]
                response = None
                for model_name in candidate_models:
                    try:
                        response = client.models.generate_content(
                            model=model_name,
                            contents=prompt,
                            config=genai.types.GenerateContentConfig(
                                tools=[{"google_search": {}}]  # Enables live web & historical grounding search
                            )
                        )
                        if response and hasattr(response, 'text') and response.text:
                            break
                    except Exception as m_err:
                        print(f"Gemini grounding model '{model_name}' notice: {m_err}.")
                        if "429" in str(m_err) or "RESOURCE_EXHAUSTED" in str(m_err):
                            # Grounding quota pool is shared; don't burn extra requests across remaining models
                            break
                        continue


                if response and hasattr(response, 'text') and response.text:
                    web_text = response.text

                # Extract grounding citations
                if response and hasattr(response, 'candidates') and response.candidates:
                    cand = response.candidates[0]
                    if hasattr(cand, 'grounding_metadata') and cand.grounding_metadata:
                        chunks = getattr(cand.grounding_metadata, 'grounding_chunks', []) or []
                        for chunk in chunks:
                            if hasattr(chunk, 'web') and chunk.web:
                                grounding_sources.append({
                                    "name": chunk.web.title or "Google Web Reference",
                                    "url": chunk.web.uri
                                })
            except Exception as ge:
                print(f"Warning: Gemini Search Grounding API notice: {ge}")

        # Combine RSS web sources and Grounding sources
        seen_urls = set()
        combined_sources = []
        for s in (grounding_sources + [{"name": item["source"], "url": item["url"]} for item in rss_items]):
            u = s.get("url")
            if u and u not in seen_urls:
                seen_urls.add(u)
                combined_sources.append(s)

        return {
            "status": "success" if (web_text or rss_items) else "partial",
            "source": "Gemini Grounding / Google Search / RSS",
            "data": {
                "summary": web_text,
                "rss_items": rss_items,
                "web_sources": combined_sources
            }
        }

    except Exception as e:
        return {
            "status": "unavailable",
            "source": "Gemini Grounding / Google Search",
            "reason": str(e),
            "data": {}
        }

