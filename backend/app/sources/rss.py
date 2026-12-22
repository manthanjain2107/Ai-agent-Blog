import hashlib
import time
from datetime import datetime
import feedparser
from backend.app.sources.base import SourceConnector, StandardizedArticle
from backend.app.services.research.text_sanitizer import sanitize_feed_text

class RSSSourceConnector(SourceConnector):
    def fetch(self) -> list[StandardizedArticle]:
        if not self.feed_url:
            return []
        
        import os
        if os.path.exists(self.feed_url):
            with open(self.feed_url, "r", encoding="utf-8") as f:
                xml_content = f.read()
        else:
            xml_content = self._fetch_with_retry(self.feed_url)
            
        if not xml_content:
            return []
            
        try:
            feed = feedparser.parse(xml_content)
        except Exception as e:
            print(f"Error parsing RSS feed {self.name} ({self.feed_url}): {e}")
            return []
        
        articles = []
        for entry in feed.entries:
            raw_title = entry.get('title', '')
            title = sanitize_feed_text(raw_title)
            if not title:
                continue
            
            url = entry.get('link', '')
            if not url or not str(url).startswith(('http://', 'https://')):
                continue
            
            raw_desc = entry.get('summary', '') or entry.get('description', '')
            description = sanitize_feed_text(raw_desc)
            
            # Parse publication time
            published_at = None
            for time_field in ('published_parsed', 'updated_parsed', 'created_parsed'):
                struct_time = entry.get(time_field)
                if struct_time:
                    try:
                        published_at = datetime.fromtimestamp(time.mktime(struct_time))
                    except Exception:
                        pass
                    break
            
            if not published_at:
                published_at = datetime.utcnow()
                
            # Content Hash
            content_hash_source = f"{title}_{url}"
            content_hash = hashlib.sha256(content_hash_source.encode('utf-8')).hexdigest()
            
            try:
                article = StandardizedArticle(
                    title=title,
                    description=description,
                    url=url,
                    canonical_url=url,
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
            except Exception as e:
                print(f"Validation error standardizing RSS article from {self.name}: {e}")
                
        return articles
