import html
import re

def sanitize_feed_text(text: str) -> str:
    """
    Sanitizes raw feed descriptions, news snippets, and OCR-extracted text:
    - Unescapes HTML entities (&amp;, &nbsp;, etc.)
    - Strips all HTML tags and image tags (<img alt="..." ...>)
    - Removes image captions, photo credits, and wire bylines like (Reuters) -
    - Cleans up floating uppercase OCR noise tokens and normalizes whitespace.
    """
    if not text:
        return ""

    # 1. Unescape HTML entities
    cleaned = html.unescape(text)

    # 2. Strip image alt-text attributes before tag stripping
    cleaned = re.sub(r'alt\s*=\s*["\'][^"\']*["\']', ' ', cleaned, flags=re.IGNORECASE)

    # 3. Strip all HTML tags
    cleaned = re.sub(r'<[^>]+>', ' ', cleaned)

    # 4. Strip photo captions and credits e.g. [Photo: XYZ], (Image Source: ABC)
    cleaned = re.sub(r'\[(?:Photo|Image|Caption|File|Graphic)[^\]]*\]', ' ', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'\((?:Photo|Image|Source|Credit|AFP|AP|Getty|File):[^\)]*\)', ' ', cleaned, flags=re.IGNORECASE)

    # 5. Strip wire agency prefixes and inline bylines
    cleaned = re.sub(r'(?:\((?:Reuters|Bloomberg|PTI|ANI|Livemint|Economic Times|Moneycontrol|CNBC|Business Standard)\)|\[(?:Reuters|Bloomberg|PTI|ANI|Livemint|Economic Times|Moneycontrol|CNBC|Business Standard)\])\s*[-–—:]?\s*', ' ', cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r'^\s*(?:\([A-Za-z\s,\.]+\)\s*[-–—:]?|[A-Z\s]{2,15}\s*[-–—]\s*)', '', cleaned)
    cleaned = re.sub(r'^\s*(?:Reuters|Bloomberg|PTI|ANI|Livemint|Economic Times|Moneycontrol|CNBC|Business Standard)\s*[-–—:]\s*', '', cleaned, flags=re.IGNORECASE)

    # 6. Clean isolated noisy OCR caps fragments (e.g. "LED TONER T", "PRN T", "Soft Raise")
    cleaned = re.sub(r'\b(?:LED\s+TONER(?:\s+[A-Z0-9]+)?|PRN\s+NEWSWIRE(?:\s+[A-Z0-9]+)?|Soft\s+Raise)\b', ' ', cleaned, flags=re.IGNORECASE)

    # 7. Normalize whitespace
    cleaned = re.sub(r'\s+', ' ', cleaned).strip()

    return cleaned
