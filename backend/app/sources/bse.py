import hashlib
from datetime import datetime
from bs4 import BeautifulSoup
from backend.app.config import settings
from backend.app.sources.base import SourceConnector, StandardizedArticle

class BSESourceConnector(SourceConnector):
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
        
        items = soup.find_all("div", class_="announcement-item")
        if not items:
            return []
            
        for item in items:
            code_tag = item.find("span", class_="scrip-code")
            name_tag = item.find("span", class_="scrip-name")
            sub_tag = item.find("span", class_="announcement-subject")
            det_tag = item.find("span", class_="announcement-details")
            date_tag = item.find("span", class_="announcement-date")
            link_tag = item.find("span", class_="announcement-link")
            
            if not code_tag or not sub_tag or not det_tag:
                continue
                
            ticker = name_tag.get_text(strip=True) if name_tag else code_tag.get_text(strip=True)
            subject = sub_tag.get_text(strip=True)
            details = det_tag.get_text(strip=True)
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
                
            attachment_url = None
            if link_tag:
                a_tag = link_tag.find("a")
                if a_tag:
                    attachment_url = a_tag.get("href")
                    
            url_str = self.url
            content_hash_source = f"BSE_{ticker}_{subject}_{date_str}"
            content_hash = hashlib.sha256(content_hash_source.encode('utf-8')).hexdigest()
            
            try:
                article = StandardizedArticle(
                    title=f"[BSE: {ticker}] {subject}",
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
                    ticker=ticker,
                    company_name=f"BSE Code: {code_tag.get_text(strip=True)}",
                    document_type="Announcement",
                    article_type="regulatory_filing",
                    attachment_url=attachment_url
                )
                articles.append(article)
            except Exception as e:
                print(f"Validation error standardizing BSE announcement: {e}")
                
        return articles
