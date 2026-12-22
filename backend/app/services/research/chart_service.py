from typing import List, Dict, Any

def format_market_chart_series(prices: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Formatically structures raw price data into a clean JSON charting series:
    - x: Date string
    - y: Closing price rounded to 2 decimal places
    - open: Opening price
    - high: High price
    - low: Low price
    - volume: Trading volume
    """
    series = []
    for p in prices:
        series.append({
            "x": p["date"],
            "y": round(float(p["close"]), 2),
            "open": round(float(p["open"]), 2),
            "high": round(float(p.get("high", p["close"])), 2),
            "low": round(float(p.get("low", p["close"])), 2),
            "volume": int(p["volume"])
        })
    return series
