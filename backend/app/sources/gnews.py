import json
import hashlib
from datetime import datetime
from typing import List
from backend.app.config import settings
from backend.app.sources.base import SourceConnector, StandardizedArticle

class GNewsConnector(SourceConnector):
    """
    Connector for fetching Indian business and news headlines from GNews API (gnews.io).
    """

    def fetch(self) -> List[StandardizedArticle]:
        api_key = settings.GNEWS_API_KEY
        if not api_key:
            print("GNews API key is missing in config. Skipping GNews fetch.")
            return []

        endpoint = self.feed_url or "https://gnews.io/api/v4/top-headlines?category=business&country=in&lang=en"
        api_url = f"{endpoint}&apikey={api_key}" if "?" in endpoint else f"{endpoint}?apikey={api_key}"

        response_text = self._fetch_with_retry(api_url)
        if not response_text:
            print("Failed to fetch news from GNews API.")
            return []

        try:
            payload = json.loads(response_text)
            articles_data = payload.get("articles", [])
        except Exception as e:
            print(f"Error parsing GNews response: {e}")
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
            content = item.get("content") or description
            image_url = item.get("image")
            source_info = item.get("source") or {}
            source_name = source_info.get("name") or self.name

            # SHA256 content hash
            hash_str = f"{title}{url}"
            content_hash = hashlib.sha256(hash_str.encode("utf-8")).hexdigest()

            # Publication Date
            pub_date_str = item.get("publishedAt")
            published_at = datetime.utcnow()
            if pub_date_str:
                try:
                    clean_date = pub_date_str.replace("Z", "+00:00")
                    published_at = datetime.fromisoformat(clean_date)
                    if published_at.tzinfo is not None:
                        published_at = published_at.astimezone().replace(tzinfo=None)
                except Exception as de:
                    print(f"Could not parse GNews publishedAt '{pub_date_str}': {de}")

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
                    country=self.country or "IN",
                    region=self.region or "IN",
                    source_type=self.source_type,
                    language=self.language or "en",
                    content_hash=content_hash,
                    image_url=image_url if image_url and image_url.startswith("http") else None
                )
                standardized_articles.append(std_art)
            except Exception as ae:
                print(f"Error instantiating StandardizedArticle for GNews item '{title}': {ae}")

        print(f"Fetched {len(standardized_articles)} articles from GNews API.")
        return standardized_articles
