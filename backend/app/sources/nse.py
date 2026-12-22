import re
import hashlib
from datetime import datetime
from bs4 import BeautifulSoup
from backend.app.config import settings
from backend.app.sources.base import SourceConnector, StandardizedArticle

class NSESourceConnector(SourceConnector):
    def fetch(self) -> list[StandardizedArticle]:
        url = self.feed_url or self.url
        if not url:
            return []
            
        html = self._fetch_with_retry(url)
        if not html:
            return []
            
        return self.parse_html(html)

    def parse_html(self, html_text: str) -> list[StandardizedArticle]:
        soup = BeautifulSoup(html_text, 'html.parser')
        articles = []
        
        # Scrape rows
        rows = soup.find_all("tr", class_=re.compile(r'(announcement-row|action-row|meeting-row)'))
        if not rows:
            # Try generic tr tags if target classes not present
            rows = soup.find_all("tr")
            
        for row in rows:
            cols = row.find_all("td")
            if len(cols) < 5:
                continue
                
            symbol = cols[0].get_text(strip=True)
            company_name = cols[1].get_text(strip=True)
            subject = cols[2].get_text(strip=True)
            details = cols[3].get_text(strip=True)
            
            # Date parsing
            date_str = cols[4].get_text(strip=True)
            published_at = None
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%d-%b-%Y %H:%M", "%d-%b-%Y"):
                try:
                    published_at = datetime.strptime(date_str, fmt)
                    break
                except ValueError:
                    pass
            if not published_at:
                published_at = datetime.utcnow()
                
            # Attachment
            attachment_url = None
            if len(cols) > 5:
                a_tag = cols[5].find("a")
                if a_tag:
                    attachment_url = a_tag.get("href")
                    
            # XBRL
            xbrl_available = False
            if len(cols) > 6:
                xbrl_text = cols[6].get_text(strip=True).lower()
                xbrl_available = xbrl_text in ("yes", "y", "true")
                
            url_str = self.url
            content_hash_source = f"NSE_{symbol}_{subject}_{date_str}"
            content_hash = hashlib.sha256(content_hash_source.encode('utf-8')).hexdigest()
            
            try:
                article = StandardizedArticle(
                    title=f"[{symbol}] {subject}",
                    description=details,
                    content=details,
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
                    ticker=symbol,
                    company_name=company_name,
                    document_type="Announcement",
                    article_type="regulatory_filing",
                    attachment_url=attachment_url
                )
                articles.append(article)
            except Exception as e:
                print(f"Validation error standardizing NSE announcement: {e}")
                
        return articles
