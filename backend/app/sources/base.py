from datetime import datetime
from pydantic import BaseModel, HttpUrl
from typing import Optional

class StandardizedArticle(BaseModel):
    title: str
    description: Optional[str] = None
    content: Optional[str] = None
    url: HttpUrl
    canonical_url: Optional[HttpUrl] = None
    source_id: int
    source_name: str
    published_at: datetime
    region: str = "IN"
    country: str = "IN"
    source_type: str  # 'rss', 'official', 'exchanges', 'government'
    language: str = "en"
    author: Optional[str] = None
    image_url: Optional[HttpUrl] = None
    content_hash: Optional[str] = None
    external_id: Optional[str] = None
    company_name: Optional[str] = None
    ticker: Optional[str] = None
    document_type: Optional[str] = None
    article_type: str = "news"
    attachment_url: Optional[str] = None
    retrieved_at: datetime = datetime.utcnow()

class SourceConnector:
    def __init__(self, source_id: int, name: str, url: str, feed_url: Optional[str] = None,
                 source_type: str = "rss", country: str = "IN", region: str = "IN", language: str = "en"):
        self.source_id = source_id
        self.name = name
        self.url = url
        self.feed_url = feed_url
        self.source_type = source_type
        self.country = country
        self.region = region
        self.language = language

    def fetch(self) -> list[StandardizedArticle]:
        """
        Fetches articles from the source, parses them, 
        and returns them in a standardized schema.
        """
        raise NotImplementedError("Each source connector must implement fetch()")

    def _fetch_with_retry(self, url: str, headers: Optional[dict] = None, timeout: float = 10.0) -> Optional[str]:
        """Fetches URL contents with exponential backoff on retryable status codes/exceptions."""
        import httpx
        import time
        
        retries = 3
        backoff = 1.0
        
        for attempt in range(retries):
            try:
                h = {
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                }
                if headers:
                    h.update(headers)
                    
                response = httpx.get(url, headers=h, timeout=timeout, follow_redirects=True)
                if response.status_code == 200:
                    return response.text
                elif response.status_code in (403, 429, 500, 502, 503, 504):
                    print(f"HTTP {response.status_code} received from {url}. Retrying in {backoff}s (attempt {attempt + 1}/{retries})...")
                    time.sleep(backoff)
                    backoff *= 2
                else:
                    print(f"HTTP {response.status_code} received from {url}. Non-retryable code.")
                    return None
            except httpx.RequestError as e:
                print(f"Network request error fetching {url}: {e}. Retrying in {backoff}s (attempt {attempt + 1}/{retries})...")
                time.sleep(backoff)
                backoff *= 2
        return None
