import re
import hashlib
from datetime import datetime
from backend.app.sources.official_page import GenericOfficialPageConnector
from backend.app.sources.base import StandardizedArticle

class RBIOfficialConnector(GenericOfficialPageConnector):
    def fetch(self) -> list[StandardizedArticle]:
        url = self.feed_url or self.url
        if not url:
            return []
        
        html = self._fetch_html(url)
        if not html:
            print(f"Failed to fetch RBI press releases from {url}")
            return []
            
        soup = self._parse_html(html)
        articles = []
        
        # RBI press releases contain 'prid=' in the href
        pr_links = soup.find_all("a", href=lambda h: h and "prid=" in h)
        
        # Match dates in format: Aug 10, 2026 or August 10, 2026
        date_pattern = re.compile(r'([A-Za-z]+ \d{1,2},\s*\d{4})')
        
        for link in pr_links:
            title = link.get_text(strip=True)
            if not title or len(title) < 10:
                continue
                
            href = link.get("href")
            if href.startswith("/"):
                full_url = f"https://www.rbi.org.in{href}"
            elif href.startswith("scripts/"):
                full_url = f"https://www.rbi.org.in/{href}"
            elif href.startswith("http"):
                full_url = href
            else:
                full_url = f"https://www.rbi.org.in/scripts/{href}"
                
            # Walk up DOM tree to find relevant date text
            published_at = None
            parent = link.parent
            for _ in range(4):
                if not parent:
                    break
                text = parent.get_text()
                match = date_pattern.search(text)
                if match:
                    date_str = match.group(1).replace(",", "").strip()
                    # Clean up multiple spaces
                    date_str = " ".join(date_str.split())
                    try:
                        published_at = datetime.strptime(date_str, "%b %d %Y")
                        break
                    except ValueError:
                        try:
                            published_at = datetime.strptime(date_str, "%B %d %Y")
                            break
                        except ValueError:
                            pass
                parent = parent.parent
                
            if not published_at:
                published_at = datetime.utcnow()
                
            content_hash_source = f"{title}_{full_url}"
            content_hash = hashlib.sha256(content_hash_source.encode('utf-8')).hexdigest()
            
            try:
                article = StandardizedArticle(
                    title=title,
                    description=f"RBI Press Release: {title}.",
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
                print(f"Validation error standardizing RBI release: {ve}")
                
        return articles
