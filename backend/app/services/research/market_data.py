from abc import ABC, abstractmethod
from typing import Optional, Dict, Any
from datetime import datetime, timedelta

class MarketDataProvider(ABC):
    @abstractmethod
    def get_stock_history(self, ticker: str, days: int = 30) -> Optional[Dict[str, Any]]:
        pass

class YFinanceProvider(MarketDataProvider):
    """
    Retrieves stock history using yfinance. 
    Automatically resolves Indian tickers with .NS / .BO suffixes and handles Yahoo API rate blocks gracefully.
    """
    def get_stock_history(self, ticker: str, days: int = 30) -> Optional[Dict[str, Any]]:
        try:
            import yfinance as yf
            import logging
            
            # Suppress yfinance internal logger noise
            logging.getLogger('yfinance').setLevel(logging.CRITICAL)
            
            clean_ticker = ticker.strip().upper()
            
            # Non-stock keyword filter: Do not attempt stock searches for policy/rating keywords
            NON_STOCK_KEYWORDS = ["JAPANC", "NITIAA", "GOVT", "INDIA", "GENERAL", "POLICY", "RATING", "UNKNOWN"]
            if any(kw in clean_ticker for kw in NON_STOCK_KEYWORDS):
                return None

            candidates = [clean_ticker]
            
            # If plain Indian ticker symbol without suffix, try .NS (NSE India) and .BO (BSE India) candidates first
            if not clean_ticker.startswith("^") and not clean_ticker.endswith(".NS") and not clean_ticker.endswith(".BO"):
                candidates = [f"{clean_ticker}.NS", f"{clean_ticker}.BO", clean_ticker]
            elif clean_ticker == "^NSEI":
                candidates = ["^NSEI", "^BSESN"]

            end_date = datetime.utcnow()
            start_date = end_date - timedelta(days=days)
            
            hist = None
            used_ticker = clean_ticker
            
            for cand in candidates:
                try:
                    t = yf.Ticker(cand)
                    h = t.history(start=start_date.strftime("%Y-%m-%d"), end=end_date.strftime("%Y-%m-%d"))
                    if h is not None and not h.empty:
                        hist = h
                        used_ticker = cand
                        break
                except Exception:
                    continue

                    
            if hist is None or hist.empty:
                print(f"Market Data Notice: YFinance ticker '{ticker}' unavailable or rate-restricted.")
                return None
                
            prices = []
            for date_val, row in hist.iterrows():
                prices.append({
                    "date": date_val.strftime("%Y-%m-%d"),
                    "open": round(float(row["Open"]), 2),
                    "high": round(float(row["High"]), 2),
                    "low": round(float(row["Low"]), 2),
                    "close": round(float(row["Close"]), 2),
                    "volume": int(row["Volume"])
                })
                
            first_close = float(hist.iloc[0]["Close"])
            last_close = float(hist.iloc[-1]["Close"])
            pct_change = round(((last_close - first_close) / first_close) * 100.0, 2) if first_close != 0 else 0.0
            
            return {
                "ticker": clean_ticker,
                "resolved_ticker": used_ticker,
                "provider": "yfinance",
                "days": days,
                "percentage_change": pct_change,
                "prices": prices
            }
        except ImportError:
            print("yfinance is not installed or available. Skipping market lookup.")
            return None
        except Exception as e:
            print(f"Notice: Market lookup for {ticker} unavailable ({e}).")
            return None
