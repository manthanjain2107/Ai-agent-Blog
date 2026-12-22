import httpx
import time
import random
from bs4 import BeautifulSoup
from backend.app.sources.base import SourceConnector

class GenericOfficialPageConnector(SourceConnector):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.headers = {
            "User-Agent": "FinTradeAI/0.1 (compliance-contact@fintrade.ai; research-agent)",
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }
        self.timeout = 10.0
        
    def _fetch_html(self, url: str) -> str:
        """
        Fetches HTML from a url with politeness delay and retry logic.
        """
        # Politeness delay: 0.5 to 2.0 seconds
        delay = random.uniform(0.5, 2.0)
        time.sleep(delay)
        
        retries = 3
        for attempt in range(retries):
            try:
                with httpx.Client(headers=self.headers, timeout=self.timeout, follow_redirects=True) as client:
                    response = client.get(url)
                    response.raise_for_status()
                    return response.text
            except httpx.HTTPStatusError as e:
                print(f"HTTP error fetching {url} (attempt {attempt+1}/{retries}): {e}")
                if e.response.status_code == 429:
                    time.sleep(5.0 * (attempt + 1))
            except Exception as e:
                print(f"Error fetching {url} (attempt {attempt+1}/{retries}): {e}")
                time.sleep(2.0)
        return ""
        
    def _parse_html(self, html_content: str) -> BeautifulSoup:
        return BeautifulSoup(html_content, "html.parser")
