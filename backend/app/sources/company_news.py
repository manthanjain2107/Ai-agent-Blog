import re
import hashlib
from datetime import datetime
from bs4 import BeautifulSoup
import feedparser
from backend.app.sources.base import SourceConnector, StandardizedArticle
from backend.app.db.session import SessionLocal
from backend.app.config import settings
from backend.app.db.models import CompanySource

class CompanyNewsConnector(SourceConnector):
    def fetch(self) -> list[StandardizedArticle]:
        db = SessionLocal()
        try:
            active_company_sources = db.query(CompanySource).filter_by(is_active=True).all()
            articles = []
            
            for cs in active_company_sources:
                url = cs.feed_url or cs.url
                if not url:
                    continue
                    
                html = self._fetch_with_retry(url)
                if not html:
                    co_name = cs.company.name if cs.company else "Company"
                    print(f"Notice: Live company news feed returned empty for: {co_name} ({url})")
                    continue
                parsed = self.parse_company_html(html, cs)
                articles.extend(parsed)
            return articles

        finally:
            db.close()

    def parse_company_html(self, text: str, company_source: CompanySource) -> list[StandardizedArticle]:
        from urllib.parse import urljoin
        articles = []
        
        # Check if text is RSS XML
        if "<?xml" in text or "<rss" in text or "<feed" in text:
            feed = feedparser.parse(text)
            for entry in feed.entries:
                title = entry.get('title', '')
                if not title:
                    continue
                raw_url = entry.get('link', '') or company_source.url
                url = urljoin(company_source.url or "", raw_url) if raw_url else company_source.url
                if not str(url).startswith("http://") and not str(url).startswith("https://"):
                    continue
                desc = entry.get('summary', '') or entry.get('description', '')
                
                published_at = None
                for time_field in ('published_parsed', 'updated_parsed'):
                    struct_time = entry.get(time_field)
                    if struct_time:
                        import time
                        try:
                            published_at = datetime.fromtimestamp(time.mktime(struct_time))
                        except Exception:
                            pass
                        break
                if not published_at:
                    published_at = datetime.utcnow()
                    
                content_hash_source = f"COMPANY_{company_source.company_id}_{title}"
                content_hash = hashlib.sha256(content_hash_source.encode('utf-8')).hexdigest()
                
                try:
                    article = StandardizedArticle(
                        title=f"[{company_source.company.name}] {title}",
                        description=desc,
                        content=desc,
                        url=url,
                        canonical_url=url,
                        source_id=self.source_id,
                        source_name=company_source.source_name,
                        published_at=published_at,
                        region=self.region,
                        country=self.country,
                        source_type=self.source_type,
                        language=self.language,
                        content_hash=content_hash,
                        company_name=company_source.company.name,
                        ticker=company_source.company.ticker,
                        document_type="Press Release",
                        article_type="news"
                    )
                    articles.append(article)
                except Exception as e:
                    print(f"Error standardizing RSS item: {e}")
        else:
            # Simple HTML parser
            soup = BeautifulSoup(text, 'html.parser')
            items = soup.find_all("div", class_=re.compile(r'(press-release|announcement|news-item)'))
            if not items:
                items = soup.find_all(["article", "li"])
                
            for item in items:
                a_tag = item.find("a")
                if not a_tag:
                    continue
                title = a_tag.get_text(strip=True)
                if len(title) < 10:
                    continue
                raw_href = a_tag.get("href", "")
                url = urljoin(company_source.url or "", raw_href) if raw_href else company_source.url
                if not str(url).startswith("http://") and not str(url).startswith("https://"):
                    continue
                
                content_hash_source = f"COMPANY_{company_source.company_id}_{title}"
                content_hash = hashlib.sha256(content_hash_source.encode('utf-8')).hexdigest()
                
                try:
                    article = StandardizedArticle(
                        title=f"[{company_source.company.name}] {title}",
                        description=title,
                        content=title,
                        url=url,
                        canonical_url=url,
                        source_id=self.source_id,
                        source_name=company_source.source_name,
                        published_at=datetime.utcnow(),
                        region=self.region,
                        country=self.country,
                        source_type=self.source_type,
                        language=self.language,
                        content_hash=content_hash,
                        company_name=company_source.company.name,
                        ticker=company_source.company.ticker,
                        document_type="Press Release",
                        article_type="news"
                    )
                    articles.append(article)
                except Exception as e:
                    print(f"Error standardizing HTML item: {e}")
        return articles
