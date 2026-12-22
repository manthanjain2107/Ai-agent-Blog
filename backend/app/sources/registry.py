from backend.app.sources.base import SourceConnector
from backend.app.sources.rss import RSSSourceConnector
from backend.app.sources.sec import SECOfficialConnector
from backend.app.sources.rbi import RBIOfficialConnector
from backend.app.sources.sebi import SEBIOfficialConnector
from backend.app.sources.nse import NSESourceConnector
from backend.app.sources.bse import BSESourceConnector
from backend.app.sources.sebi_ipo import SEBIIpoConnector
from backend.app.sources.startup_india import StartupIndiaConnector
from backend.app.sources.cci import CCIConnector
from backend.app.sources.company_news import CompanyNewsConnector
from backend.app.sources.marketaux import MarketauxConnector
from backend.app.sources.newsapi import NewsAPIConnector
from backend.app.sources.gnews import GNewsConnector
from backend.app.sources.currents_api import CurrentsAPIConnector
from backend.app.sources.mediastack import MediaStackConnector

# Map database connector_type values to the connector Python classes
CONNECTOR_MAP = {
    "rss": RSSSourceConnector,
    "sec_edgar": SECOfficialConnector,
    "rbi_official": RBIOfficialConnector,
    "sebi_official": SEBIOfficialConnector,
    "nse": NSESourceConnector,
    "bse": BSESourceConnector,
    "sebi_ipo": SEBIIpoConnector,
    "startup_india": StartupIndiaConnector,
    "cci": CCIConnector,
    "company_news": CompanyNewsConnector,
    "marketaux": MarketauxConnector,
    "newsapi": NewsAPIConnector,
    "gnews": GNewsConnector,
    "currents": CurrentsAPIConnector,
    "mediastack": MediaStackConnector,
}


def get_connector(source_id: int, name: str, url: str, feed_url: str, 
                  connector_type: str, source_type: str, country: str, region: str, language: str,
                  target_companies: list = None) -> SourceConnector:
    """
    Factory function to instantiate the correct SourceConnector class based on connector_type.
    """
    connector_class = CONNECTOR_MAP.get(connector_type, SourceConnector)
    
    # For SEC EDGAR, pass dynamic company details
    if connector_type == "sec_edgar":
        return connector_class(
            source_id=source_id,
            name=name,
            url=url,
            feed_url=feed_url,
            source_type=source_type,
            country=country,
            region=region,
            language=language,
            target_companies=target_companies
        )
    else:
        return connector_class(
            source_id=source_id,
            name=name,
            url=url,
            feed_url=feed_url,
            source_type=source_type,
            country=country,
            region=region,
            language=language
        )
