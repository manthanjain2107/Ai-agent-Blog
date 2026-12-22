from typing import Dict, Any, List
import yfinance as yf
from datetime import datetime

def get_company_historical_financials(ticker_symbol: str) -> Dict[str, Any]:
    """
    Retrieves historical financial reports (last 8 quarters of balance sheet & income statements)
    directly from yfinance and calculates YoY/QoQ growth metrics and financial leverage ratios.
    """
    try:
        t = yf.Ticker(ticker_symbol)
        
        # 1. Fetch Income Statement & Balance Sheet
        financials = t.quarterly_financials
        balance_sheet = t.quarterly_balance_sheet
        
        if financials.empty and balance_sheet.empty:
            return {
                "status": "unavailable",
                "ticker": ticker_symbol,
                "reason": "No quarterly financials or balance sheet data found in yfinance",
                "financials_quarters": []
            }
            
        quarters = []
        columns = list(financials.columns)
        
        for col in columns:
            q_date = col.strftime("%Y-%m-%d") if hasattr(col, "strftime") else str(col)
            
            # Extract Revenue
            rev_val = None
            for key in ['Total Revenue', 'Revenue', 'Operating Revenue']:
                if key in financials.index:
                    val = financials.loc[key][col]
                    if val is not None and str(val) not in ("nan", "None", "<NA>"):
                        rev_val = float(val)
                        break
            
            # Extract Net Income
            ni_val = None
            for key in ['Net Income', 'Net Income Common Stockholders', 'Net Income From Continuing Ops']:
                if key in financials.index:
                    val = financials.loc[key][col]
                    if val is not None and str(val) not in ("nan", "None", "<NA>"):
                        ni_val = float(val)
                        break
                        
            # Extract Balance Sheet metrics
            assets = None
            liabilities = None
            equity = None
            if not balance_sheet.empty and col in balance_sheet.columns:
                for key in ['Total Assets', 'TotalAssets']:
                    if key in balance_sheet.index:
                        val = balance_sheet.loc[key][col]
                        if val is not None and str(val) not in ("nan", "None", "<NA>"):
                            assets = float(val)
                            break
                for key in ['Total Liabilities Net Minority Interest', 'Total Liabilities', 'TotalLiabilities']:
                    if key in balance_sheet.index:
                        val = balance_sheet.loc[key][col]
                        if val is not None and str(val) not in ("nan", "None", "<NA>"):
                            liabilities = float(val)
                            break
                for key in ['Stockholders Equity', 'Common Stock Equity', 'Total Stockholder Equity']:
                    if key in balance_sheet.index:
                        val = balance_sheet.loc[key][col]
                        if val is not None and str(val) not in ("nan", "None", "<NA>"):
                            equity = float(val)
                            break
                            
            quarters.append({
                "date": q_date,
                "revenue": rev_val,
                "net_income": ni_val,
                "total_assets": assets,
                "total_liabilities": liabilities,
                "stockholders_equity": equity
            })
            
        # Reverse to chronological order (oldest to newest) to compute QoQ / YoY growth
        quarters = quarters[::-1]
        
        # Compute QoQ growth rates
        for i in range(len(quarters)):
            if i > 0:
                prev_rev = quarters[i-1]["revenue"]
                curr_rev = quarters[i]["revenue"]
                if prev_rev and curr_rev:
                    quarters[i]["revenue_qoq_growth_pct"] = round(((curr_rev - prev_rev) / prev_rev) * 100.0, 2)
                else:
                    quarters[i]["revenue_qoq_growth_pct"] = None
                    
                prev_ni = quarters[i-1]["net_income"]
                curr_ni = quarters[i]["net_income"]
                if prev_ni and curr_ni:
                    quarters[i]["net_income_qoq_growth_pct"] = round(((curr_ni - prev_ni) / prev_ni) * 100.0, 2)
                else:
                    quarters[i]["net_income_qoq_growth_pct"] = None
            else:
                quarters[i]["revenue_qoq_growth_pct"] = None
                quarters[i]["net_income_qoq_growth_pct"] = None
                
            # Leverage Ratio: Debt/Equity
            equity_val = quarters[i]["stockholders_equity"]
            liab_val = quarters[i]["total_liabilities"]
            if equity_val and liab_val:
                quarters[i]["debt_to_equity_ratio"] = round(liab_val / equity_val, 2)
            else:
                quarters[i]["debt_to_equity_ratio"] = None
                
        # Return in reverse chronological order (newest first)
        return {
            "status": "success",
            "ticker": ticker_symbol,
            "financials_quarters": quarters[::-1]
        }
    except Exception as e:
        return {
            "status": "error",
            "ticker": ticker_symbol,
            "reason": str(e),
            "financials_quarters": []
        }
