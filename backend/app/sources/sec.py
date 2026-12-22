import hashlib
import os
from datetime import datetime
import httpx
from backend.app.sources.base import SourceConnector, StandardizedArticle

class SECOfficialConnector(SourceConnector):
    def __init__(self, *args, target_companies=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.target_companies = target_companies or []
        # SEC EDGAR requires user agent containing vendor and contact email
        self.user_agent = os.getenv(
            "SEC_USER_AGENT", 
            "FinTradeAI/0.1 (compliance-contact@fintrade.ai)"
        )
        self.headers = {
            "User-Agent": self.user_agent,
            "Accept-Encoding": "gzip, deflate",
        }

    def fetch(self) -> list[StandardizedArticle]:
        articles = []
        if not self.target_companies:
            print("No target companies configured for SEC EDGAR fetch.")
            return []

        for company in self.target_companies:
            cik = company.get("sec_cik") or company.get("cik")
            if not cik:
                continue
            
            # CIK must be 10-digit padded
            cik_padded = str(cik).zfill(10)
            url = f"https://data.sec.gov/submissions/CIK{cik_padded}.json"
            
            try:
                with httpx.Client(headers=self.headers, timeout=10.0) as client:
                    response = client.get(url)
                    response.raise_for_status()
                    data = response.json()
            except Exception as e:
                print(f"Error fetching SEC filings for CIK {cik_padded} ({company.get('ticker')}): {e}")
                continue
            
            filings = data.get("filings", {}).get("recent", {})
            if not filings:
                continue
            
            accession_numbers = filings.get("accessionNumber", [])
            filing_dates = filings.get("filingDate", [])
            forms = filings.get("form", [])
            primary_documents = filings.get("primaryDocument", [])
            primary_doc_descriptions = filings.get("primaryDocDescription", [])
            
            count = min(len(accession_numbers), 5)
            for i in range(count):
                form_type = forms[i]
                
                # Filter 10-K, 10-Q, 8-K
                if form_type not in ("10-K", "10-Q", "8-K"):
                    continue
                
                acc_no = accession_numbers[i]
                acc_no_no_hyphens = acc_no.replace("-", "")
                filing_date_str = filing_dates[i]
                primary_doc = primary_documents[i]
                doc_desc = primary_doc_descriptions[i] or f"SEC Filing Form {form_type}"
                
                # Direct filing viewer URL
                filing_url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc_no_no_hyphens}/{primary_doc}"
                
                try:
                    published_at = datetime.strptime(filing_date_str, "%Y-%m-%d")
                except ValueError:
                    published_at = datetime.utcnow()
                
                title = f"{company.get('name')} ({company.get('ticker')}) - SEC Filing {form_type}"
                description = f"Company filed Form {form_type} on {filing_date_str}. Description: {doc_desc}. Accession Number: {acc_no}."
                
                content_hash_source = f"{title}_{filing_url}"
                content_hash = hashlib.sha256(content_hash_source.encode('utf-8')).hexdigest()
                
                try:
                    article = StandardizedArticle(
                        title=title,
                        description=description,
                        url=filing_url,
                        canonical_url=filing_url,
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
                    print(f"Validation error standardizing SEC filing for {company.get('ticker')}: {ve}")
                    
        return articles
