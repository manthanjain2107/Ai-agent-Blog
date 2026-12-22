import httpx
from datetime import datetime
from typing import List, Optional
from backend.app.services.research.base import Fact

def fetch_sec_xbrl_facts(cik: str, company_name: str) -> List[Fact]:
    """
    Fetches structured XBRL financial facts (Revenue, Net Income, EPS) from SEC EDGAR.
    Enforces compliant User-Agent headers per SEC EDGAR policy.
    Returns a list of structured Fact objects.
    """
    # Pad CIK to 10 digits
    cik_padded = cik.strip().zfill(10)
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik_padded}.json"
    
    headers = {
        "User-Agent": "FinTrade AI admin@fintrade.ai",
        "Accept-Encoding": "gzip, deflate"
    }
    
    facts = []
    retrieved_time = datetime.utcnow().isoformat()
    
    try:
        response = httpx.get(url, headers=headers, timeout=5.0)
        if response.status_code != 200:
            print(f"SEC API returned status code {response.status_code} for CIK {cik_padded}")
            return []
            
        data = response.json()
        us_gaap = data.get("facts", {}).get("us-gaap", {})
        
        # 1. Extract Revenue
        rev_keys = ["Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"]
        rev_data = None
        for k in rev_keys:
            if k in us_gaap:
                rev_data = us_gaap[k]
                break
                
        if rev_data:
            units = rev_data.get("units", {})
            for unit_name, filings in units.items():
                # Filter by 10-K annual records
                annuals = [f for f in filings if f.get("form") == "10-K"]
                # Sort by end date descending to get the newest years
                annuals.sort(key=lambda x: x.get("end", ""), reverse=True)
                
                # Keep track of fiscal years added to avoid duplicates
                years_added = set()
                for f in annuals:
                    fy = f.get("fy")
                    if fy and fy not in years_added:
                        facts.append(Fact(
                            metric="revenue",
                            value=f.get("val"),
                            currency=unit_name,
                            period=f"FY{fy}",
                            source="SEC 10-K",
                            source_url="https://www.sec.gov/edgar/searchedgar/companysearch.html",
                            retrieved_at=retrieved_time
                        ))
                        years_added.add(fy)
                        if len(years_added) >= 3:
                            break
                            
        # 2. Extract Net Income
        net_inc_data = us_gaap.get("NetIncomeLoss")
        if net_inc_data:
            units = net_inc_data.get("units", {})
            for unit_name, filings in units.items():
                annuals = [f for f in filings if f.get("form") == "10-K"]
                annuals.sort(key=lambda x: x.get("end", ""), reverse=True)
                
                years_added = set()
                for f in annuals:
                    fy = f.get("fy")
                    if fy and fy not in years_added:
                        facts.append(Fact(
                            metric="net_income",
                            value=f.get("val"),
                            currency=unit_name,
                            period=f"FY{fy}",
                            source="SEC 10-K",
                            source_url="https://www.sec.gov/edgar/searchedgar/companysearch.html",
                            retrieved_at=retrieved_time
                        ))
                        years_added.add(fy)
                        if len(years_added) >= 3:
                            break
                            
        # 3. Extract EPS Basic
        eps_data = us_gaap.get("EarningsPerShareBasicAndDiluted") or us_gaap.get("EarningsPerShareBasic")
        if eps_data:
            units = eps_data.get("units", {})
            for unit_name, filings in units.items():
                annuals = [f for f in filings if f.get("form") == "10-K"]
                annuals.sort(key=lambda x: x.get("end", ""), reverse=True)
                
                years_added = set()
                for f in annuals:
                    fy = f.get("fy")
                    if fy and fy not in years_added:
                        facts.append(Fact(
                            metric="eps",
                            value=f.get("val"),
                            currency=unit_name,
                            period=f"FY{fy}",
                            source="SEC 10-K",
                            source_url="https://www.sec.gov/edgar/searchedgar/companysearch.html",
                            retrieved_at=retrieved_time
                        ))
                        years_added.add(fy)
                        if len(years_added) >= 3:
                            break
                            
    except Exception as e:
        print(f"Error fetching SEC disclosures for CIK {cik_padded}: {e}")
        
    return facts
