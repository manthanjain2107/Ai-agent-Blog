import hashlib
from datetime import datetime
from bs4 import BeautifulSoup
from backend.app.config import settings
from backend.app.sources.base import SourceConnector, StandardizedArticle

class CCIConnector(SourceConnector):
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
        
        items = soup.find_all("div", class_="combination-item")
        if not items:
            return []
            
        for item in items:
            title_tag = item.find("span", class_="decision-title")
            date_tag = item.find("span", class_="decision-date")
            link_tag = item.find("span", class_="decision-link")
            acquirer_tag = item.find("span", class_="acquirer")
            target_tag = item.find("span", class_="target")
            type_tag = item.find("span", class_="type")
            
            if not title_tag or not acquirer_tag or not target_tag:
                continue
                
            title = title_tag.get_text(strip=True)
            acquirer = acquirer_tag.get_text(strip=True)
            target = target_tag.get_text(strip=True)
            tx_type = type_tag.get_text(strip=True) if type_tag else "M&A"
            date_str = date_tag.get_text(strip=True) if date_tag else ""
            
            published_at = None
            for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d-%b-%Y"):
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
            content_hash_source = f"CCI_{acquirer}_{target}_{date_str}"
            content_hash = hashlib.sha256(content_hash_source.encode('utf-8')).hexdigest()
            
            desc = f"CCI Merger/Combination Decision: {title}. Acquirer: {acquirer}. Target: {target}. Transaction Type: {tx_type}."
            
            try:
                article = StandardizedArticle(
                    title=f"[CCI M&A] {title}",
                    description=desc,
                    content=desc,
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
                    company_name=target,
                    document_type="Combination Order",
                    article_type="regulatory_filing",
                    attachment_url=attachment_url
                )
                articles.append(article)
            except Exception as e:
                print(f"Validation error standardizing CCI order: {e}")
                
        return articles
