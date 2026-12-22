import re
import hashlib
from datetime import datetime
from bs4 import BeautifulSoup
from backend.app.sources.base import SourceConnector, StandardizedArticle

from backend.app.config import settings

class StartupIndiaConnector(SourceConnector):
    def fetch(self) -> list[StandardizedArticle]:
        url = self.feed_url or self.url
        if not url:
            return []
            
        html = self._fetch_with_retry(url)
        if not html:
            return []
            
        return self.parse_html(html)

    def parse_html(self, html_text: str) -> list[StandardizedArticle]:
        from urllib.parse import urljoin
        soup = BeautifulSoup(html_text, 'html.parser')
        articles = []
        
        items = soup.find_all("div", class_=re.compile(r'(news-feed-item|notification-item|update-item|press-release|views-row)'))
        if not items:
            return []
            
        for item in items:
            title_tag = item.find(re.compile(r'(h4|h3|h2|h1|span|a)'), class_=re.compile(r'(feed-title|title|link)')) or item.find("h4")
            desc_tag = item.find("p", class_=re.compile(r'(feed-description|description|summary)')) or item.find("p")
            date_tag = item.find("span", class_=re.compile(r'(feed-date|date)'))
            link_tag = item.find("span", class_=re.compile(r'(feed-link|link)')) or item.find("a")
            
            if not title_tag or not desc_tag:
                continue
                
            title = title_tag.get_text(strip=True)
            description = desc_tag.get_text(strip=True)
            date_str = date_tag.get_text(strip=True) if date_tag else ""
            
            published_at = None
            for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d"):
                try:
                    published_at = datetime.strptime(date_str, fmt)
                    break
                except ValueError:
                    pass
            if not published_at:
                published_at = datetime.utcnow()
                
            raw_href = ""
            if link_tag:
                if link_tag.name == "a":
                    raw_href = link_tag.get("href", "")
                else:
                    a_tag = link_tag.find("a")
                    if a_tag:
                        raw_href = a_tag.get("href", "")
                        
            url_str = urljoin(self.url, raw_href) if raw_href else self.url
            if not url_str.startswith("http://") and not url_str.startswith("https://"):
                continue
                        
            content_hash_source = f"STARTUP_INDIA_{title}_{date_str}"
            content_hash = hashlib.sha256(content_hash_source.encode('utf-8')).hexdigest()
            
            try:
                article = StandardizedArticle(
                    title=f"[Startup India] {title}",
                    description=description,
                    content=description,
                    url=url_str,
                    canonical_url=url_str,
                    source_id=self.source_id,
                    source_name=self.name,
                    published_at=published_at,
                    region=self.region,
                    country=self.country,
                    source_type=self.source_type,
                    language=self.language,
                    content_hash=content_hash,
                    article_type="news"
                )
                articles.append(article)
            except Exception as e:
                print(f"Validation error standardizing Startup India release: {e}")
                
        return articles
