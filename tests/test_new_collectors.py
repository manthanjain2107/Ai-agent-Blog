import os
import pytest
from datetime import datetime
from backend.app.sources.nse import NSESourceConnector
from backend.app.sources.bse import BSESourceConnector
from backend.app.sources.sebi_ipo import SEBIIpoConnector
from backend.app.sources.cci import CCIConnector
from backend.app.sources.startup_india import StartupIndiaConnector
from backend.app.sources.company_news import CompanyNewsConnector

FIXTURE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "fixtures"))

def read_fixture(filename: str) -> str:
    path = os.path.join(FIXTURE_DIR, filename)
    with open(path, "r", encoding="utf-8") as f:
        return f.read()

def test_nse_parser():
    connector = NSESourceConnector(
        source_id=1,
        name="NSE",
        url="https://www.nseindia.com",
        source_type="exchange"
    )
    html = read_fixture("nse.html")
    articles = connector.parse_html(html)
    
    assert len(articles) == 2
    assert articles[0].ticker == "RELIANCE"
    assert articles[0].company_name == "RELIANCE INDUSTRIES LTD"
    assert "Dividends" in articles[0].title
    assert articles[0].article_type == "regulatory_filing"
    assert articles[0].attachment_url == "https://www.nseindia.com/attachments/rel_div_2026.pdf"
    
    assert articles[1].ticker == "HDFCBANK"
    assert articles[1].document_type == "Announcement"

def test_bse_parser():
    connector = BSESourceConnector(
        source_id=2,
        name="BSE",
        url="https://www.bseindia.com",
        source_type="exchange"
    )
    html = read_fixture("bse.html")
    articles = connector.parse_html(html)
    
    assert len(articles) == 1
    assert articles[0].ticker == "RELIANCE"
    assert "Shareholding Pattern Update" in articles[0].title
    assert articles[0].attachment_url == "https://www.bseindia.com/xml-data/corpfiling/AttachLive/bse_shareholding.pdf"

def test_sebi_ipo_parser():
    connector = SEBIIpoConnector(
        source_id=3,
        name="SEBI IPO",
        url="https://www.sebi.gov.in",
        source_type="regulatory_filing"
    )
    html = read_fixture("sebi_ipo.html")
    articles = connector.parse_html(html)
    
    assert len(articles) == 1
    assert articles[0].company_name == "Indo-MIM Limited"
    assert articles[0].document_type == "DRHP"
    assert articles[0].article_type == "regulatory_filing"
    assert articles[0].attachment_url == "https://www.sebi.gov.in/filings/public-issues/indo_mim_drhp.pdf"

def test_cci_parser():
    connector = CCIConnector(
        source_id=4,
        name="CCI",
        url="https://www.cci.gov.in",
        source_type="regulatory_filing"
    )
    html = read_fixture("cci.html")
    articles = connector.parse_html(html)
    
    assert len(articles) == 1
    assert "Tata Power by Reliance" in articles[0].title
    assert articles[0].company_name == "Tata Power Company Limited"
    assert articles[0].document_type == "Combination Order"

def test_startup_india_parser():
    connector = StartupIndiaConnector(
        source_id=5,
        name="Startup India",
        url="https://www.startupindia.gov.in",
        source_type="government"
    )
    html = read_fixture("startup_india.html")
    articles = connector.parse_html(html)
    
    assert len(articles) == 1
    assert "Startup Funding Scheme" in articles[0].title
    assert articles[0].article_type == "news"

def test_company_news_parser_rss():
    class MockCompany:
        name = "Tesla Inc."
        ticker = "TSLA"

    class MockCompanySource:
        company_id = 99
        source_name = "Tesla PR"
        url = "https://www.tesla.com"
        feed_url = "https://www.tesla.com/feed"
        company = MockCompany()

    connector = CompanyNewsConnector(
        source_id=6,
        name="Company PR",
        url="https://www.fintrade.ai",
        source_type="corporate_announcement"
    )
    
    rss_text = """<?xml version="1.0" encoding="UTF-8" ?>
    <rss version="2.0">
    <channel>
        <title>Tesla Investor News</title>
        <link>https://www.tesla.com</link>
        <item>
            <title>Q3 2026 Financial Results Announcement</title>
            <link>https://www.tesla.com/news/q3-2026</link>
            <description>Tesla releases third quarter 2026 financial results.</description>
        </item>
    </channel>
    </rss>
    """
    
    articles = connector.parse_company_html(rss_text, MockCompanySource())
    assert len(articles) == 1
    assert articles[0].company_name == "Tesla Inc."
    assert articles[0].ticker == "TSLA"
    assert "Tesla Inc." in articles[0].title
    assert articles[0].document_type == "Press Release"
