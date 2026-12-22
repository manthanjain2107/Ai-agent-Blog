import sys
import os
from urllib.parse import urlparse
import psycopg2

# Adjust path to import backend modules
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from backend.app.config import settings
from backend.app.db.session import SessionLocal, engine, Base
from backend.app.db.models import Source, Category, Company, CompanySource

def create_database_if_not_exists():
    db_url = settings.DATABASE_URL
    # We parse connection URI to get host, user, password, port
    connection_uri = db_url.replace("postgresql+psycopg2://", "postgresql://")
    parsed_uri = urlparse(connection_uri)
    
    conn = None
    try:
        print("Connecting to PostgreSQL default 'postgres' database to check/create 'fintrade_ai'...")
        conn = psycopg2.connect(
            dbname="postgres",
            user=parsed_uri.username,
            password=parsed_uri.password,
            host=parsed_uri.hostname,
            port=parsed_uri.port or 5432
        )
        conn.autocommit = True
        cursor = conn.cursor()
        
        # Check if database exists
        cursor.execute("SELECT 1 FROM pg_catalog.pg_database WHERE datname = 'fintrade_ai';")
        exists = cursor.fetchone()
        
        if not exists:
            print("Database 'fintrade_ai' does not exist. Creating...")
            cursor.execute("CREATE DATABASE fintrade_ai;")
            print("Database 'fintrade_ai' created successfully.")
        else:
            print("Database 'fintrade_ai' already exists.")
            
        cursor.close()
    except Exception as e:
        print(f"Warning: Could not check/create database using psycopg2. Details: {e}")
        print("This is normal if user lacks CREATE DATABASE privileges. Proceeding with tables creation directly.")
    finally:
        if conn:
            conn.close()

def seed_database():
    db = SessionLocal()
    try:
        print("Seeding hierarchical categories...")
        # Dictionary of categories to seed: slug -> (name, parent_slug, description)
        categories_data = {
            "markets": ("Markets", None, "Stock markets and exchanges coverage"),
            "indian-markets": ("Indian Markets", "markets", "NSE and BSE market coverage"),
            "global-markets": ("Global Markets", "markets", "Global indices and updates"),
            "us-markets": ("US Markets", "markets", "Wall street equity and fixed income market updates"),
            "uk-markets": ("UK Markets", "markets", "London Stock Exchange and UK equity updates"),
            "ipo": ("IPO", None, "Initial Public Offerings details"),
            "ipo-news": ("IPO News", "ipo", "News and filings for upcoming IPOs"),
            "ipo-subscription": ("IPO Subscription", "ipo", "IPO bidding, subscription status, and responses"),
            "ipo-listing": ("IPO Listing", "ipo", "Listing day reviews and market performance post listing"),
            "companies": ("Companies", None, "Corporate updates and filings"),
            "earnings": ("Earnings", "companies", "Quarterly corporate results and disclosures"),
            "m-and-a": ("M&A", "companies", "Mergers, acquisitions, and joint ventures"),
            "corporate-actions": ("Corporate Actions", "companies", "Dividends, stock splits, buybacks, and board updates"),
            "economy": ("Economy", None, "Macroeconomic indicators, monetary policy, and growth forecasts"),
            "banking": ("Banking", None, "Banking industry updates and central bank directives"),
            "startups": ("Startups", None, "Venture capital, startup funding, and entrepreneurship"),
            "technology": ("Technology", None, "Tech industry innovations, earnings, and tech policy"),
            "mutual-funds": ("Mutual Funds", None, "Personal mutual fund investments and AMC updates"),
            "commodities": ("Commodities", None, "Gold, silver, oil, and agricultural commodities"),
            "currency": ("Currency", None, "Forex markets, rupee, dollar, and foreign exchange rates"),
            "crypto": ("Crypto", None, "Cryptocurrencies and digital assets regulations and prices"),
            "personal-finance": ("Personal Finance", None, "Taxation, insurance, and personal investments planning"),
            "government-policy": ("Government Policy", None, "Union budget, GST, import/export custom duty changes, and policies"),
            "corporate-governance": ("Corporate Governance", "companies", "Promoter pledge, auditor resignations, SEBI show-cause notices, and compliance")
        }

        # Seed categories phase by phase (parents first, then children)
        # 1. Parents (parent_slug is None)
        parents = {}
        for slug, (name, parent_slug, desc) in categories_data.items():
            if parent_slug is None:
                category = db.query(Category).filter_by(slug=slug).first()
                if not category:
                    category = Category(name=name, slug=slug, description=desc)
                    db.add(category)
                    print(f"Created category: {name}")
                parents[slug] = category
        db.commit()

        # 2. Children (parent_slug is not None)
        for slug, (name, parent_slug, desc) in categories_data.items():
            if parent_slug is not None:
                category = db.query(Category).filter_by(slug=slug).first()
                if not category:
                    parent = db.query(Category).filter_by(slug=parent_slug).first()
                    category = Category(name=name, slug=slug, description=desc, parent_id=parent.id if parent else None)
                    db.add(category)
                    print(f"Created sub-category: {name} (under {parent_slug})")
        db.commit()

        print("Seeding initial sources...")
        sources_data = [
            {
                "name": "RBI Press Releases",
                "base_url": "https://www.rbi.org.in",
                "feed_url": "https://www.rbi.org.in/scripts/BS_PressReleaseDisplay.aspx",
                "source_type": "official",
                "connector_type": "rbi_official",
                "country": "IN",
                "region": "IN",
                "trust_score": 1.0,
                "collection_interval": "15m",
            },
            {
                "name": "SEBI Announcements",
                "base_url": "https://www.sebi.gov.in",
                "feed_url": "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=1",
                "source_type": "official",
                "connector_type": "sebi_official",
                "country": "IN",
                "region": "IN",
                "trust_score": 1.0,
                "collection_interval": "15m",
            },
            {
                "name": "PIB Finance Ministry Releases",
                "base_url": "https://www.pib.gov.in",
                "feed_url": "https://www.pib.gov.in/ViewRss.aspx?lang=1&reg=5",
                "source_type": "official",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 1.0,
                "collection_interval": "30m",
            },
            {
                "name": "SEC EDGAR API",
                "base_url": "https://www.sec.gov",
                "feed_url": "https://data.sec.gov/submissions",
                "source_type": "official",
                "connector_type": "sec_edgar",
                "country": "US",
                "region": "US",
                "trust_score": 1.0,
                "collection_interval": "1h",
                "is_active": False,
            },
            {
                "name": "Federal Reserve Press Releases",
                "base_url": "https://www.federalreserve.gov",
                "feed_url": "https://www.federalreserve.gov/feeds/press_all.xml",
                "source_type": "official",
                "connector_type": "rss",
                "country": "US",
                "region": "US",
                "trust_score": 1.0,
                "collection_interval": "30m",
                "is_active": False,
            },
            {
                "name": "Bank of England Press Releases",
                "base_url": "https://www.bankofengland.co.uk",
                "feed_url": "https://www.bankofengland.co.uk/rss/publications",
                "source_type": "official",
                "connector_type": "rss",
                "country": "GB",
                "region": "UK",
                "trust_score": 1.0,
                "collection_interval": "30m",
                "is_active": False,
            },
            {
                "name": "Business Standard RSS Markets",
                "base_url": "https://www.business-standard.com",
                "feed_url": "https://www.business-standard.com/rss/markets-101.rss",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.85,
                "collection_interval": "15m",
            },
            {
                "name": "NSE Corporate Filings",
                "base_url": "https://www.nseindia.com",
                "feed_url": "https://www.nseindia.com/companies-listing/corporate-filings-application?id=allAnnouncements",
                "source_type": "exchange",
                "connector_type": "nse",
                "country": "IN",
                "region": "IN",
                "trust_score": 1.0,
                "collection_interval": "5m",
            },
            {
                "name": "BSE Corporate Announcements",
                "base_url": "https://www.bseindia.com",
                "feed_url": "https://www.bseindia.com/corporates/ann.html",
                "source_type": "exchange",
                "connector_type": "bse",
                "country": "IN",
                "region": "IN",
                "trust_score": 1.0,
                "collection_interval": "5m",
            },
            {
                "name": "SEBI Public Issues",
                "base_url": "https://www.sebi.gov.in",
                "feed_url": "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&smid=10&ssid=15",
                "source_type": "regulatory_filing",
                "connector_type": "sebi_ipo",
                "country": "IN",
                "region": "IN",
                "trust_score": 1.0,
                "collection_interval": "15m",
            },
            {
                "name": "Startup India Portal",
                "base_url": "https://www.startupindia.gov.in",
                "feed_url": "https://www.startupindia.gov.in/content/sih/en/newsfeed.html",
                "source_type": "government",
                "connector_type": "startup_india",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.95,
                "collection_interval": "30m",
            },
            {
                "name": "CCI Merger Approvals",
                "base_url": "https://www.cci.gov.in",
                "feed_url": "https://www.cci.gov.in/combination/press-release/details/665/0",
                "source_type": "regulatory_filing",
                "connector_type": "cci",
                "country": "IN",
                "region": "IN",
                "trust_score": 1.0,
                "collection_interval": "1h",
            },
            {
                "name": "Company Official News",
                "base_url": "https://www.fintrade.ai/company-news",
                "feed_url": "https://www.fintrade.ai/company-news/feed",
                "source_type": "corporate_announcement",
                "connector_type": "company_news",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.98,
                "collection_interval": "15m",
            },
            {
                "name": "Marketaux Financial News",
                "base_url": "https://www.marketaux.com",
                "feed_url": "https://api.marketaux.com/v1/news/all",
                "source_type": "official",
                "connector_type": "marketaux",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.95,
                "collection_interval": "15m",
            },
            {
                "name": "Economic Times Markets RSS",
                "base_url": "https://economictimes.indiatimes.com",
                "feed_url": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.90,
                "collection_interval": "15m",
            },
            {
                "name": "Economic Times Stocks RSS",
                "base_url": "https://economictimes.indiatimes.com",
                "feed_url": "https://economictimes.indiatimes.com/markets/stocks/rssfeeds/2146842.cms",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.90,
                "collection_interval": "15m",
            },
            {
                "name": "Economic Times Economy RSS",
                "base_url": "https://economictimes.indiatimes.com",
                "feed_url": "https://economictimes.indiatimes.com/news/economy/rssfeeds/1373380680.cms",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.90,
                "collection_interval": "30m",
            },
            {
                "name": "Moneycontrol Markets RSS",
                "base_url": "https://www.moneycontrol.com",
                "feed_url": "https://www.moneycontrol.com/rss/MCtopnews.xml",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.90,
                "collection_interval": "15m",
            },
            {
                "name": "Moneycontrol Latest News RSS",
                "base_url": "https://www.moneycontrol.com",
                "feed_url": "https://www.moneycontrol.com/rss/latestnews.xml",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.88,
                "collection_interval": "15m",
            },
            {
                "name": "Livemint Markets RSS",
                "base_url": "https://www.livemint.com",
                "feed_url": "https://www.livemint.com/rss/markets",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.90,
                "collection_interval": "15m",
            },
            {
                "name": "Livemint Companies RSS",
                "base_url": "https://www.livemint.com",
                "feed_url": "https://www.livemint.com/rss/companies",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.90,
                "collection_interval": "15m",
            },
            {
                "name": "Financial Express Markets RSS",
                "base_url": "https://www.financialexpress.com",
                "feed_url": "https://www.financialexpress.com/market/feed/",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.88,
                "collection_interval": "15m",
            },
            {
                "name": "Google News Indian Stock Market",
                "base_url": "https://news.google.com",
                "feed_url": "https://news.google.com/rss/search?q=Indian+Stock+Market+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.85,
                "collection_interval": "15m",
            },
            {
                "name": "Google News RBI & Banking",
                "base_url": "https://news.google.com",
                "feed_url": "https://news.google.com/rss/search?q=RBI+Reserve+Bank+of+India+when:1d&hl=en-IN&gl=IN&ceid=IN:en",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.85,
                "collection_interval": "30m",
            },
            {
                "name": "NewsAPI Business News",
                "base_url": "https://newsapi.org",
                "feed_url": "https://newsapi.org/v2/top-headlines?country=in&category=business",
                "source_type": "api",
                "connector_type": "newsapi",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.90,
                "collection_interval": "30m",
            },
            {
                "name": "GNews Business Headlines",
                "base_url": "https://gnews.io",
                "feed_url": "https://gnews.io/api/v4/top-headlines?category=business&country=in&lang=en",
                "source_type": "api",
                "connector_type": "gnews",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.90,
                "collection_interval": "30m",
            },
            {
                "name": "Currents Financial News",
                "base_url": "https://api.currentsapi.services",
                "feed_url": "https://api.currentsapi.services/v1/search?country=IN&category=finance&language=en",
                "source_type": "api",
                "connector_type": "currents",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.88,
                "collection_interval": "30m",
            },
            {
                "name": "MediaStack Business News",
                "base_url": "http://api.mediastack.com",
                "feed_url": "http://api.mediastack.com/v1/news?countries=in&categories=business&languages=en",
                "source_type": "api",
                "connector_type": "mediastack",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.88,
                "collection_interval": "30m",
            },
            {
                "name": "CNBC TV18 RSS",
                "base_url": "https://www.cnbctv18.com",
                "feed_url": "https://www.cnbctv18.com/commonrss/allnews.xml",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.90,
                "collection_interval": "15m",
            },
            {
                "name": "The Hindu Business Line RSS",
                "base_url": "https://www.thehindubusinessline.com",
                "feed_url": "https://www.thehindubusinessline.com/news/national/feeder/default.rss",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.92,
                "collection_interval": "15m",
            },
            {
                "name": "NDTV Profit RSS",
                "base_url": "https://www.ndtvprofit.com",
                "feed_url": "https://www.ndtvprofit.com/feeds/all.xml",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.90,
                "collection_interval": "15m",
            },
            {
                "name": "Times of India Business RSS",
                "base_url": "https://timesofindia.indiatimes.com",
                "feed_url": "https://timesofindia.indiatimes.com/rssfeeds/1898055.cms",
                "source_type": "rss",
                "connector_type": "rss",
                "country": "IN",
                "region": "IN",
                "trust_score": 0.88,
                "collection_interval": "15m",
            }
        ]


        for s_info in sources_data:
            source = db.query(Source).filter_by(feed_url=s_info["feed_url"]).first()
            if not source:
                source = Source(**s_info)
                db.add(source)
                print(f"Seeded source: {s_info['name']}")
            else:
                for k, v in s_info.items():
                    setattr(source, k, v)
                print(f"Updated source: {s_info['name']}")
        db.commit()

        print("Seeding initial companies...")
        companies_data = [
            {
                "name": "Apple Inc.",
                "ticker": "AAPL",
                "exchange": "NASDAQ",
                "sec_cik": "0000320193",
                "sector": "Technology",
                "industry": "Consumer Electronics",
                "country": "US"
            },
            {
                "name": "Microsoft Corporation",
                "ticker": "MSFT",
                "exchange": "NASDAQ",
                "sec_cik": "0000789019",
                "sector": "Technology",
                "industry": "Software—Infrastructure",
                "country": "US"
            },
            {
                "name": "Alphabet Inc.",
                "ticker": "GOOGL",
                "exchange": "NASDAQ",
                "sec_cik": "0001652044",
                "sector": "Technology",
                "industry": "Internet Content & Information",
                "country": "US"
            },
            {
                "name": "Tesla Inc.",
                "ticker": "TSLA",
                "exchange": "NASDAQ",
                "sec_cik": "0001318605",
                "sector": "Automotive",
                "industry": "Auto Manufacturers",
                "country": "US"
            },
            {
                "name": "Reliance Industries Limited",
                "ticker": "RELIANCE",
                "exchange": "NSE",
                "sec_cik": None,
                "sector": "Energy",
                "industry": "Oil & Gas",
                "country": "IN"
            },
            {
                "name": "HDFC Bank Limited",
                "ticker": "HDFCBANK",
                "exchange": "NSE",
                "sec_cik": None,
                "sector": "Financial Services",
                "industry": "Private Sector Bank",
                "country": "IN"
            }
        ]

        for c_info in companies_data:
            company = db.query(Company).filter_by(ticker=c_info["ticker"]).first()
            if not company:
                company = Company(**c_info)
                db.add(company)
                print(f"Seeded company: {c_info['name']}")
        db.commit()

        # Seed company official sources
        print("Seeding initial company official sources...")
        reliance = db.query(Company).filter_by(ticker="RELIANCE").first()
        hdfc = db.query(Company).filter_by(ticker="HDFCBANK").first()
        
        company_sources_data = []
        if reliance:
            company_sources_data.append({
                "company_id": reliance.id,
                "source_name": "Reliance Corporate Press Releases",
                "source_type": "company_official",
                "url": "https://www.relianceindustries.com/press-releases",
                "feed_url": "https://www.relianceindustries.com/press-releases/feed",
                "is_active": True
            })
        if hdfc:
            company_sources_data.append({
                "company_id": hdfc.id,
                "source_name": "HDFC Bank Investor Announcements",
                "source_type": "company_official",
                "url": "https://www.hdfcbank.com/personal/about-us/newsroom",
                "feed_url": "https://www.hdfcbank.com/personal/about-us/newsroom/feed",
                "is_active": True
            })
            
        for cs_info in company_sources_data:
            existing_cs = db.query(CompanySource).filter_by(
                company_id=cs_info["company_id"],
                url=cs_info["url"]
            ).first()
            if not existing_cs:
                db.add(CompanySource(**cs_info))
                print(f"Seeded company source for company ID {cs_info['company_id']}")
        db.commit()
        print("Database successfully seeded.")
    except Exception as e:
        print(f"Error seeding database: {e}")
        db.rollback()
    finally:
        db.close()

if __name__ == "__main__":
    create_database_if_not_exists()
    print("Creating all tables if not exist...")
    Base.metadata.create_all(bind=engine)
    seed_database()
