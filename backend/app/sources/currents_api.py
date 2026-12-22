import json
import hashlib
from datetime import datetime
from typing import List
from backend.app.config import settings
from backend.app.sources.base import SourceConnector, StandardizedArticle

class CurrentsAPIConnector(SourceConnector):
    """
    Connector for fetching Indian financial news from Currents API (currentsapi.services).
    """

    def fetch(self) -> List[StandardizedArticle]:
        api_key = settings.CURRENTS_API_KEY
        if not api_key:
            print("Currents API key is missing in config. Skipping Currents API fetch.")
            return []

        endpoint = self.feed_url or "https://api.currentsapi.services/v1/search?country=IN&category=finance&language=en"
        api_url = f"{endpoint}&apiKey={api_key}" if "?" in endpoint else f"{endpoint}?apiKey={api_key}"

        response_text = self._fetch_with_retry(api_url)
        if not response_text:
            print("Failed to fetch news from Currents API.")
            return []

        try:
            payload = json.loads(response_text)
            if payload.get("status") != "ok":
                print(f"Currents API error or non-ok status: {payload.get('status')}")
                return []
            news_data = payload.get("news", [])
        except Exception as e:
            print(f"Error parsing Currents API response: {e}")
            return []

        standardized_articles = []
        seen_urls = set()

        for item in news_data:
            title = item.get("title")
            url = item.get("url")
            if not title or not url or url in seen_urls:
                continue

            seen_urls.add(url)
            description = item.get("description") or title
            author = item.get("author")
            image_url = item.get("image")
            external_id = item.get("id")

            # SHA256 content hash
            hash_str = f"{title}{url}"
            content_hash = hashlib.sha256(hash_str.encode("utf-8")).hexdigest()

            # Date parsing ("published": "2026-08-17 10:00:00 +0000")
            pub_date_str = item.get("published")
            published_at = datetime.utcnow()
            if pub_date_str:
                try:
                    clean_date = pub_date_str.replace("Z", "+00:00")
                    published_at = datetime.fromisoformat(clean_date)
                    if published_at.tzinfo is not None:
                        published_at = published_at.astimezone().replace(tzinfo=None)
                except Exception as de:
                    print(f"Could not parse Currents API date '{pub_date_str}': {de}")

            try:
                std_art = StandardizedArticle(
                    title=title,
                    description=description,
                    content=description,
                    url=url,
                    canonical_url=url,
                    source_id=self.source_id,
                    source_name=self.name,
                    published_at=published_at,
                    country=self.country or "IN",
                    region=self.region or "IN",
                    source_type=self.source_type,
                    language=self.language or "en",
                    author=author,
                    external_id=external_id,
                    content_hash=content_hash,
                    image_url=image_url if image_url and image_url.startswith("http") and image_url != "None" else None
                )
                standardized_articles.append(std_art)
            except Exception as ae:
                print(f"Error instantiating StandardizedArticle for Currents item '{title}': {ae}")

        print(f"Fetched {len(standardized_articles)} articles from Currents API.")
        return standardized_articles
