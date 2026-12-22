import json
import hashlib
from datetime import datetime
from typing import List
from backend.app.config import settings
from backend.app.sources.base import SourceConnector, StandardizedArticle

class NewsAPIConnector(SourceConnector):
    """
    Connector for fetching Indian business and financial news from NewsAPI.org.
    """

    def fetch(self) -> List[StandardizedArticle]:
        api_key = settings.NEWSAPI_KEY
        if not api_key:
            print("NewsAPI key is missing in config. Skipping NewsAPI fetch.")
            return []

        endpoint = self.feed_url or "https://newsapi.org/v2/top-headlines?country=in&category=business"
        if "country=" not in endpoint and "sources=" not in endpoint and "q=" not in endpoint:
            separator = "&" if "?" in endpoint else "?"
            endpoint = f"{endpoint}{separator}country=in&category=business"

        api_url = f"{endpoint}&apiKey={api_key}" if "?" in endpoint else f"{endpoint}?apiKey={api_key}"

        response_text = self._fetch_with_retry(api_url)
        if not response_text:
            print("Notice: No response from NewsAPI.org (possibly rate limited or invalid query). Skipping.")
            return []

        try:
            payload = json.loads(response_text)
            if payload.get("status") != "ok":
                print(f"NewsAPI error response: {payload.get('message')}")
                return []
            articles_data = payload.get("articles", [])
        except Exception as e:
            print(f"Error parsing NewsAPI response: {e}")
            return []

        standardized_articles = []
        seen_urls = set()

        for item in articles_data:
            title = item.get("title")
            url = item.get("url")
            if not title or not url or url in seen_urls or title == "[Removed]":
                continue

            seen_urls.add(url)
            description = item.get("description") or title
            content = item.get("content") or description
            author = item.get("author")
            image_url = item.get("urlToImage")
            source_info = item.get("source") or {}
            source_name = source_info.get("name") or self.name

            # SHA256 content hash
            hash_str = f"{title}{url}"
            content_hash = hashlib.sha256(hash_str.encode("utf-8")).hexdigest()

            # Date parsing
            pub_date_str = item.get("publishedAt")
            published_at = datetime.utcnow()
            if pub_date_str:
                try:
                    clean_date = pub_date_str.replace("Z", "+00:00")
                    published_at = datetime.fromisoformat(clean_date)
                    if published_at.tzinfo is not None:
                        published_at = published_at.astimezone().replace(tzinfo=None)
                except Exception as de:
                    print(f"Could not parse NewsAPI publishedAt '{pub_date_str}': {de}")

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
                    author=author,
                    content_hash=content_hash,
                    image_url=image_url if image_url and image_url.startswith("http") else None
                )
                standardized_articles.append(std_art)
            except Exception as ae:
                print(f"Error instantiating StandardizedArticle for NewsAPI item '{title}': {ae}")

        print(f"Fetched {len(standardized_articles)} articles from NewsAPI.org.")
        return standardized_articles
