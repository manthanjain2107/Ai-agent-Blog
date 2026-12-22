import json
import os
from datetime import datetime
from unittest import mock
import pytest

from backend.app.sources.rss import RSSSourceConnector
from backend.app.sources.sec import SECOfficialConnector
from backend.app.sources.rbi import RBIOfficialConnector
from backend.app.sources.sebi import SEBIOfficialConnector

# Helper to read fixtures
def get_fixture_path(filename):
    return os.path.join(os.path.dirname(__file__), "fixtures", filename)

def read_fixture(filename, mode="r", encoding=None):
    with open(get_fixture_path(filename), mode, encoding=encoding) as f:
        return f.read()

def test_rss_connector():
    connector = RSSSourceConnector(
        source_id=1,
        name="Test RSS",
        url="http://example.com",
        feed_url=get_fixture_path("bs_markets.xml"),  # feedparser can parse local file paths
        source_type="rss",
        country="IN",
        region="IN"
    )
    
    articles = connector.fetch()
    assert len(articles) == 1
    art = articles[0]
    assert art.title == "Sensex rises 500 points on RBI policy"
    assert "Indian equity benchmarks surged" in art.description
    assert str(art.url) == "https://www.business-standard.com/article/markets/sensex-rises-500-points-on-rbi-policy-1260810001.html"
    assert art.source_id == 1
    assert art.source_name == "Test RSS"
    assert art.region == "IN"
    assert art.country == "IN"
    assert art.content_hash is not None

def test_sec_connector():
    connector = SECOfficialConnector(
        source_id=2,
        name="Test SEC",
        url="https://www.sec.gov",
        feed_url="https://data.sec.gov/submissions",
        source_type="official",
        country="US",
        region="US",
        target_companies=[
            {"name": "Apple Inc.", "ticker": "AAPL", "sec_cik": "0000320193"}
        ]
    )
    
    # Mock the HTTP call
    mock_response = mock.Mock()
    mock_response.json.return_value = json.loads(read_fixture("sec_submissions.json"))
    mock_response.raise_for_status = mock.Mock()
    
    with mock.patch("httpx.Client.get", return_value=mock_response):
        articles = connector.fetch()
        
    assert len(articles) == 2
    
    # Verifying filing 10-K
    art_10k = next(a for a in articles if "10-K" in a.title)
    assert art_10k.title == "Apple Inc. (AAPL) - SEC Filing 10-K"
    assert "Annual Report" in art_10k.description
    assert str(art_10k.url) == "https://www.sec.gov/Archives/edgar/data/320193/000032019323000106/aapl-20230930.htm"
    assert art_10k.country == "US"
    assert art_10k.region == "US"

def test_rbi_connector():
    connector = RBIOfficialConnector(
        source_id=3,
        name="Test RBI",
        url="https://www.rbi.org.in",
        feed_url="https://www.rbi.org.in/scripts/BS_PressReleaseDisplay.aspx",
        source_type="official",
        country="IN",
        region="IN"
    )
    
    html_content = read_fixture("rbi_releases.html")
    
    with mock.patch.object(RBIOfficialConnector, "_fetch_html", return_value=html_content):
        articles = connector.fetch()
        
    assert len(articles) == 2
    art = next(a for a in articles if "Repo Rate" in a.title)
    assert art.title == "RBI Announces Repo Rate Decision"
    assert str(art.url) == "https://www.rbi.org.in/scripts/BS_PressReleaseDisplay.aspx?prid=60774"
    assert art.published_at.year == 2026
    assert art.published_at.month == 8
    assert art.published_at.day == 10

def test_sebi_connector():
    connector = SEBIOfficialConnector(
        source_id=4,
        name="Test SEBI",
        url="https://www.sebi.gov.in",
        feed_url="https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=1",
        source_type="official",
        country="IN",
        region="IN"
    )
    
    html_content = read_fixture("sebi_announcements.html")
    
    with mock.patch.object(SEBIOfficialConnector, "_fetch_html", return_value=html_content):
        articles = connector.fetch()
        
    assert len(articles) == 1
    art = articles[0]
    assert art.title == "SEBI Order concerning Mutual Fund regulations"
    assert str(art.url) == "https://www.sebi.gov.in/legal/orders/2026/sebi-order-xyz.html"
    assert art.published_at.year == 2026
    assert art.published_at.month == 8
    assert art.published_at.day == 10
