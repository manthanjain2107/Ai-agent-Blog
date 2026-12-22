import re
import hashlib
from datetime import datetime
from backend.app.sources.official_page import GenericOfficialPageConnector
from backend.app.sources.base import StandardizedArticle

class SEBIOfficialConnector(GenericOfficialPageConnector):
    def fetch(self) -> list[StandardizedArticle]:
        url = self.feed_url or self.url
        if not url:
            return []
            
        html = self._fetch_html(url)
        if not html:
            print(f"Failed to fetch SEBI announcements from {url}")
            return []
            
        soup = self._parse_html(html)
        articles = []
        
        # SEBI listing links typically point to /legal/, /media/, or sebi_data attachments
        links = soup.find_all("a", href=lambda h: h and ("/legal/" in h or "/media/" in h or "sebi_data/" in h))
        
        # Match dates like: 10-Aug-2026, 10/08/2026, or Aug 10, 2026
        date_pattern = re.compile(r'(\d{1,2}[-/][A-Za-z0-9]{2,3}[-/]\d{2,4})|([A-Za-z]+ \d{1,2},\s*\d{4})')
        
        for link in links:
            title = link.get_text(strip=True)
            if not title or len(title) < 10:
                continue
                
            href = link.get("href")
            if href.startswith("/"):
                full_url = f"https://www.sebi.gov.in{href}"
            elif href.startswith("http"):
                full_url = href
            else:
                full_url = f"https://www.sebi.gov.in/{href}"
                
            # Search upwards in DOM for sibling columns with date stamp
            published_at = None
            parent = link.parent
            for _ in range(4):
                if not parent:
                    break
                text = parent.get_text()
                match = date_pattern.search(text)
                if match:
                    date_str = match.group(0).replace(",", "").strip()
                    date_str = " ".join(date_str.split())
                    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%d/%m/%Y", "%b %d %Y", "%B %d %Y"):
                        try:
                            published_at = datetime.strptime(date_str, fmt)
                            break
                        except ValueError:
                            pass
                    if published_at:
                        break
                parent = parent.parent
                
            if not published_at:
                published_at = datetime.utcnow()
                
            content_hash_source = f"{title}_{full_url}"
            content_hash = hashlib.sha256(content_hash_source.encode('utf-8')).hexdigest()
            
            try:
                article = StandardizedArticle(
                    title=title,
                    description=f"SEBI Announcement: {title}.",
                    url=full_url,
                    canonical_url=full_url,
                    source_id=self.source_id,
                    source_name=self.name,
                    published_at=published_at,
                    region=self.region,
                    country=self.country,
                    source_type=self.source_type,
                    language=self.language,
                    content_hash=content_hash
                )
                articles.append(article)
            except Exception as ve:
                print(f"Validation error standardizing SEBI announcement: {ve}")
                
        return articles
