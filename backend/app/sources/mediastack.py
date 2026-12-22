import json
import hashlib
from datetime import datetime
from typing import List
from backend.app.config import settings
from backend.app.sources.base import SourceConnector, StandardizedArticle

class MediaStackConnector(SourceConnector):
    """
    Connector for fetching Indian business and finance news from MediaStack API (mediastack.com).
    """

    def fetch(self) -> List[StandardizedArticle]:
        api_key = settings.MEDIASTACK_API_KEY
        if not api_key:
            print("MediaStack API key is missing in config. Skipping MediaStack fetch.")
            return []

        endpoint = self.feed_url or "http://api.mediastack.com/v1/news?countries=in&categories=business&languages=en"
        api_url = f"{endpoint}&access_key={api_key}" if "?" in endpoint else f"{endpoint}?access_key={api_key}"

        response_text = self._fetch_with_retry(api_url)
        if not response_text:
            print("Failed to fetch news from MediaStack API.")
            return []

        try:
            payload = json.loads(response_text)
            if "error" in payload:
                print(f"MediaStack error: {payload.get('error')}")
                return []
            articles_data = payload.get("data", [])
        except Exception as e:
            print(f"Error parsing MediaStack response: {e}")
            return []

        standardized_articles = []
        seen_urls = set()

        for item in articles_data:
            title = item.get("title")
            url = item.get("url")
            if not title or not url or url in seen_urls:
                continue

            seen_urls.add(url)
            description = item.get("description") or title
            author = item.get("author")
            image_url = item.get("image")
            source_name = item.get("source") or self.name

            # SHA256 content hash
            hash_str = f"{title}{url}"
            content_hash = hashlib.sha256(hash_str.encode("utf-8")).hexdigest()

            # Date parsing ("published_at": "2026-08-17T09:30:00+00:00")
            pub_date_str = item.get("published_at")
            published_at = datetime.utcnow()
            if pub_date_str:
                try:
                    clean_date = pub_date_str.replace("Z", "+00:00")
                    published_at = datetime.fromisoformat(clean_date)
                    if published_at.tzinfo is not None:
                        published_at = published_at.astimezone().replace(tzinfo=None)
                except Exception as de:
                    print(f"Could not parse MediaStack date '{pub_date_str}': {de}")

            try:
                std_art = StandardizedArticle(
                    title=title,
                    description=description,
                    content=description,
                    url=url,
                    canonical_url=url,
                    source_id=self.source_id,
                    source_name=source_name,
                    published_at=published_at,
                    country=self.country or "IN",
                    region=self.region or "IN",
                    source_type=self.source_type,
                    language=self.language or "en",
                    author=author,
                    content_hash=content_hash,
                    image_url=image_url if image_url and image_url.startswith("http") else None
                )
                standardized_articles.append(std_art)
            except Exception as ae:
                print(f"Error instantiating StandardizedArticle for MediaStack item '{title}': {ae}")

        print(f"Fetched {len(standardized_articles)} articles from MediaStack API.")
        return standardized_articles
