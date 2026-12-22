import json
import hashlib
from datetime import datetime
from typing import List, Optional
from backend.app.config import settings
from backend.app.sources.base import SourceConnector, StandardizedArticle

class MarketauxConnector(SourceConnector):
    """
    Connector for fetching market news and financial articles 
    from the Marketaux API.
    """

    def fetch(self) -> List[StandardizedArticle]:
        api_key = settings.MARKETAUX_API_KEY
        if not api_key:
            print("Marketaux API key is missing. Skipping Marketaux fetch.")
            return []

        feed_url = self.feed_url or "https://api.marketaux.com/v1/news/all"
        standardized_articles = []
        seen_urls = set()

        # Fetch 5 pages to retrieve 15 Indian financial news articles (3 per page)
        max_pages = 5
        print(f"Fetching Indian financial news from Marketaux across {max_pages} pages...")

        for page in range(1, max_pages + 1):
            api_url = f"{feed_url}?api_token={api_key}&countries=in&language=en&page={page}"
            response_text = self._fetch_with_retry(api_url)
            if not response_text:
                print(f"Failed to fetch page {page} from Marketaux API.")
                continue

            try:
                payload = json.loads(response_text)
                data = payload.get("data", [])
            except Exception as e:
                print(f"Error parsing Marketaux JSON response on page {page}: {e}")
                continue

            for item in data:
                title = item.get("title")
                url = item.get("url")
                if not title or not url or url in seen_urls:
                    continue

                seen_urls.add(url)

                # Description or snippet fallback
                description = item.get("description") or item.get("snippet") or title
                content = item.get("snippet") or description

                # Compute content hash for exact deduplication
                hash_str = f"{title}{url}"
                content_hash = hashlib.sha256(hash_str.encode("utf-8")).hexdigest()

                # Parse publication timestamp
                pub_date_str = item.get("published_at")
                published_at = datetime.utcnow()
                if pub_date_str:
                    try:
                        clean_date = pub_date_str.replace("Z", "+00:00")
                        published_at = datetime.fromisoformat(clean_date)
                        if published_at.tzinfo is not None:
                            published_at = published_at.astimezone().replace(tzinfo=None)
                    except Exception as de:
                        print(f"Could not parse Marketaux published_at timestamp '{pub_date_str}': {de}")

                # Extract stock ticker and company name from entities list if present
                entities = item.get("entities", [])
                ticker = None
                company_name = None
                if entities and isinstance(entities, list):
                    first_entity = entities[0]
                    ticker = first_entity.get("symbol")
                    company_name = first_entity.get("name")

                # Extract external UUID
                external_id = item.get("uuid")
                image_url = item.get("image_url")
                source_name = item.get("source") or self.name

                try:
                    std_art = StandardizedArticle(
                        title=title,
                        description=description,
                        content=content,
                        url=url,
                        canonical_url=url,
                        source_id=self.source_id,
                        source_name=source_name,
                        published_at=published_at,
                        country="IN",
                        region="IN",
                        source_type=self.source_type,
                        language=self.language or "en",
                        content_hash=content_hash,
                        external_id=external_id,
                        ticker=ticker,
                        company_name=company_name,
                        image_url=image_url if image_url and image_url.startswith("http") else None
                    )
                    standardized_articles.append(std_art)
                except Exception as ae:
                    print(f"Error instantiating StandardizedArticle for Marketaux item '{title}': {ae}")

        print(f"Fetched {len(standardized_articles)} Indian news articles from Marketaux API.")
        return standardized_articles

