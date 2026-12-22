import os
import re
import hashlib
import urllib.parse
import httpx
from typing import Optional, List
from backend.app.config import settings
SUBGENRE_VISUAL_PROFILES = {
    "IPO": "stock exchange trading floor bell ringing ceremony, corporate prospectus documents, financial market tickers",
    "MA": "corporate executive boardroom negotiation, signed acquisition agreement documents, modern glass skyscraper",
    "POLICY_TREATY": "central bank neoclassical architectural facade, sovereign treaty documents, treasury bond yield charts",
    "MONEY_MARKET": "central bank monetary vault, sovereign treasury securities, liquidity trading desk monitors",
    "EARNINGS": "corporate earnings financial report monitors, quarterly revenue growth analytics, investor presentation room",
    "APPOINTMENT": "corporate headquarters executive suite, boardroom table, modern architectural office tower",
    "BREAKING_OR_ROUTINE": "modern financial market analytical monitors, stock exchange trading floor, corporate skyscraper",
    "GENERAL_FINANCE": "modern financial market analytical monitors, stock exchange trading floor, corporate skyscraper",
}

CURATED_FALLBACK_POOLS = {
    "IPO": [
        "https://images.unsplash.com/photo-1590283603385-17ffb3a7f29f?w=1200&q=80",
        "https://images.unsplash.com/photo-1611974789855-9c2a0a7236a3?w=1200&q=80",
        "https://images.unsplash.com/photo-1535320903710-d993d3d77d29?w=1200&q=80",
        "https://images.unsplash.com/photo-1559526324-4b87b5e36e44?w=1200&q=80",
        "https://images.unsplash.com/photo-1642543492481-44e81e3914a7?w=1200&q=80"
    ],
    "CERAMIC_TILES": [
        "https://images.unsplash.com/photo-1600585154340-be6161a56a0c?w=1200&q=80",
        "https://images.unsplash.com/photo-1615873968403-89e068629265?w=1200&q=80",
        "https://images.unsplash.com/photo-1584622650111-993a426fbf0a?w=1200&q=80",
        "https://images.unsplash.com/photo-1502005229762-ee1b2da97e06?w=1200&q=80",
        "https://images.unsplash.com/photo-1600565193348-f74bd3c7ccdf?w=1200&q=80"
    ],
    "MANUFACTURING": [
        "https://images.unsplash.com/photo-1581091226825-a6a2a5aee158?w=1200&q=80",
        "https://images.unsplash.com/photo-1504917599217-d4dc5ebe6122?w=1200&q=80",
        "https://images.unsplash.com/photo-1581092160607-ee22621dd758?w=1200&q=80",
        "https://images.unsplash.com/photo-1563986768609-322da13575f3?w=1200&q=80",
        "https://images.unsplash.com/photo-1581092335397-9583fe92d232?w=1200&q=80"
    ],
    "MA": [
        "https://images.unsplash.com/photo-1486406146926-c627a92ad1ab?w=1200&q=80",
        "https://images.unsplash.com/photo-1497366216548-37526070297c?w=1200&q=80",
        "https://images.unsplash.com/photo-1454165804606-c3d57bc86b40?w=1200&q=80",
        "https://images.unsplash.com/photo-1507679799987-c73779587ccf?w=1200&q=80",
        "https://images.unsplash.com/photo-1497366811353-6870744d04b2?w=1200&q=80"
    ],
    "POLICY_TREATY": [
        "https://images.unsplash.com/photo-1526304640581-d334cdbbf45e?w=1200&q=80",
        "https://images.unsplash.com/photo-1501167786227-4cba60f6d58f?w=1200&q=80",
        "https://images.unsplash.com/photo-1541354329998-f4d9a9f9297f?w=1200&q=80",
        "https://images.unsplash.com/photo-1621416894569-0f39ed31d247?w=1200&q=80"
    ],
    "BANKING": [
        "https://images.unsplash.com/photo-1526304640581-d334cdbbf45e?w=1200&q=80",
        "https://images.unsplash.com/photo-1501167786227-4cba60f6d58f?w=1200&q=80",
        "https://images.unsplash.com/photo-1541354329998-f4d9a9f9297f?w=1200&q=80",
        "https://images.unsplash.com/photo-1565514020179-026b92b84bb6?w=1200&q=80",
        "https://images.unsplash.com/photo-1621416894569-0f39ed31d247?w=1200&q=80"
    ],
    "MONEY_MARKET": [
        "https://images.unsplash.com/photo-1526304640581-d334cdbbf45e?w=1200&q=80",
        "https://images.unsplash.com/photo-1565514020179-026b92b84bb6?w=1200&q=80",
        "https://images.unsplash.com/photo-1541354329998-f4d9a9f9297f?w=1200&q=80",
        "https://images.unsplash.com/photo-1611974789855-9c2a0a7236a3?w=1200&q=80"
    ],
    "EARNINGS": [
        "https://images.unsplash.com/photo-1460925895917-afdab827c52f?w=1200&q=80",
        "https://images.unsplash.com/photo-1551288049-bebda4e38f71?w=1200&q=80",
        "https://images.unsplash.com/photo-1551836022-d5d88e9218df?w=1200&q=80",
        "https://images.unsplash.com/photo-1590283603385-17ffb3a7f29f?w=1200&q=80"
    ],
    "APPOINTMENT": [
        "https://images.unsplash.com/photo-1497366216548-37526070297c?w=1200&q=80",
        "https://images.unsplash.com/photo-1497366811353-6870744d04b2?w=1200&q=80",
        "https://images.unsplash.com/photo-1507679799987-c73779587ccf?w=1200&q=80"
    ],
    "BOARDROOM": [
        "https://images.unsplash.com/photo-1497366216548-37526070297c?w=1200&q=80",
        "https://images.unsplash.com/photo-1497366811353-6870744d04b2?w=1200&q=80",
        "https://images.unsplash.com/photo-1454165804606-c3d57bc86b40?w=1200&q=80"
    ],
    "TECH": [
        "https://images.unsplash.com/photo-1518770660439-4636190af475?w=1200&q=80",
        "https://images.unsplash.com/photo-1550751827-4bd374c3f58b?w=1200&q=80",
        "https://images.unsplash.com/photo-1525547719571-a2d4ac8945e2?w=1200&q=80",
        "https://images.unsplash.com/photo-1531297484001-80022131f5a1?w=1200&q=80",
        "https://images.unsplash.com/photo-1526374965328-7f61d4dc18c5?w=1200&q=80"
    ],
    "ENERGY": [
        "https://images.unsplash.com/photo-1513828583688-c52646db42da?w=1200&q=80",
        "https://images.unsplash.com/photo-1473341304170-971dccb5ac1e?w=1200&q=80",
        "https://images.unsplash.com/photo-1509391365360-2e959784a276?w=1200&q=80",
        "https://images.unsplash.com/photo-1518709268805-4e9042af9f23?w=1200&q=80",
        "https://images.unsplash.com/photo-1545208942-e1c9c916524b?w=1200&q=80"
    ],
    "MARKETS": [
        "https://images.unsplash.com/photo-1611974789855-9c2a0a7236a3?w=1200&q=80",
        "https://images.unsplash.com/photo-1590283603385-17ffb3a7f29f?w=1200&q=80",
        "https://images.unsplash.com/photo-1642543492481-44e81e3914a7?w=1200&q=80",
        "https://images.unsplash.com/photo-1535320903710-d993d3d77d29?w=1200&q=80"
    ],
    "CORPORATE": [
        "https://images.unsplash.com/photo-1486406146926-c627a92ad1ab?w=1200&q=80",
        "https://images.unsplash.com/photo-1497215728101-856f4ea42174?w=1200&q=80",
        "https://images.unsplash.com/photo-1577495508048-b635879837f1?w=1200&q=80",
        "https://images.unsplash.com/photo-1497366811353-6870744d04b2?w=1200&q=80",
        "https://images.unsplash.com/photo-1519389950473-47ba0277781c?w=1200&q=80"
    ],
    "DEFAULT": [
        "https://images.unsplash.com/photo-1486406146926-c627a92ad1ab?w=1200&q=80",
        "https://images.unsplash.com/photo-1497215728101-856f4ea42174?w=1200&q=80",
        "https://images.unsplash.com/photo-1577495508048-b635879837f1?w=1200&q=80"
    ]
}

# Backward compatibility lookup for single URL callers
CURATED_FALLBACK_IMAGES = {k: v[0] for k, v in CURATED_FALLBACK_POOLS.items()}

def resolve_smart_fallback(
    event_title: str,
    company_name: Optional[str] = None,
    findings_summary: Optional[str] = None,
    event_subgenre: Optional[str] = None,
    seed: Optional[int] = None
) -> str:
    """
    Intelligently maps an article's context and keywords to the most relevant
    editorial photo category, and shuffles within a diverse pool to ensure
    no two consecutive or batch articles share identical banners.
    """
    context = f"{event_title} {findings_summary or ''} {company_name or ''}".lower()

    if re.search(r'\b(?:ipo|gmp|initial public offer|bidding|prospectus|allotment|listing date|anchor investor)\b', context):
        category_key = "IPO"
    elif re.search(r'\b(?:tile|tiles|granito|ceramic|sanitaryware|porcelain|marble|flooring)\b', context):
        category_key = "CERAMIC_TILES"
    elif re.search(r'\b(?:chip|semiconductor|silicon|ai|nvidia|intel|datacenter|gpu|cloud|software|tech|infotech)\b', context):
        category_key = "TECH"
    elif re.search(r'\b(?:pipe|steel|welspun|metallurgy|industrial|tubular|factory|assembly|foundry|manufacturing)\b', context):
        category_key = "MANUFACTURING"
    elif re.search(r'\b(?:bank|rbi|fed|repo|monetary|inflation|interest rate|deposit|loan|treasury|strike|psb|rrb)\b', context):
        category_key = "BANKING"
    elif re.search(r'\b(?:crude|oil|refinery|solar|waaree|power|energy|petroleum|fuel|bbl)\b', context):
        category_key = "ENERGY"
    elif re.search(r'\b(?:acquire|acquisition|merger|m&a|buyout|deal|takeover)\b', context):
        category_key = "MA"
    elif re.search(r'\b(?:ceo|cfo|appoint|director|resigns|steps down|boardroom|counsel|adviser|salve|chandrasekaran)\b', context):
        category_key = "BOARDROOM"
    elif re.search(r'\b(?:earning|quarterly|q1|q2|q3|q4|net profit|revenue|pat|ebitda|financial result)\b', context):
        category_key = "EARNINGS"
    elif event_subgenre and event_subgenre.upper() in CURATED_FALLBACK_POOLS:
        category_key = event_subgenre.upper()
    else:
        category_key = "CORPORATE"

    pool = CURATED_FALLBACK_POOLS.get(category_key, CURATED_FALLBACK_POOLS["CORPORATE"])
    
    # Deterministic hash + optional seed to rotate and shuffle unique images across articles
    hash_val = int(hashlib.md5((event_title + str(company_name or "")).encode("utf-8")).hexdigest(), 16)
    idx = (hash_val + (seed or 0)) % len(pool)
    return pool[idx]


def extract_visual_concepts(
    event_title: str,
    company_name: Optional[str] = None,
    category_name: Optional[str] = None,
    findings_summary: Optional[str] = None,
    event_subgenre: Optional[str] = None
) -> str:
    """
    Uses Gemini LLM or subgenre modality profiles to convert financial events
    into concrete physical visual subjects aligned with the story context.
    """
    # 1. Try Gemini LLM for precise concept extraction
    try:
        from google import genai
        if settings.GEMINI_API_KEY and settings.GEMINI_API_KEY not in ("mock_key", "your_gemini_api_key_here", ""):
            client = genai.Client(api_key=settings.GEMINI_API_KEY)
            prompt = (
                f"Extract 3 to 4 concrete, physical, real-world visual subjects for an AI image generator based on this financial headline.\n"
                f"Headline: {event_title}\n"
                f"Subgenre/Context: {event_subgenre or category_name or 'General Finance'}\n"
                f"Summary: {findings_summary or ''}\n"
                f"Company: {company_name or ''}\n"
                f"Return ONLY a simple comma-separated string of physical objects (e.g., 'stock exchange trading floor, financial charts, corporate boardroom'). "
                f"Do not include abstract terms, jargon, or quotes. Ensure visual subjects directly match the industry or event type."
            )
            for model_name in ["gemini-3.5-flash-lite", "gemini-flash-lite-latest", "gemini-3.6-flash", "gemini-3.7-flash"]:
                try:
                    res = client.models.generate_content(model=model_name, contents=prompt)
                    if res and res.text and len(res.text.strip()) > 3:
                        clean_text = res.text.strip().replace('"', '').replace("'", "")
                        # Guard against anomalous oil extraction on non-oil stories
                        if "oil" in clean_text.lower() and not any(k in (event_title + " " + (findings_summary or "")).lower() for k in ["crude", "petroleum", "bbl", "omc", "refinery"]):
                            break
                        return clean_text
                except Exception:
                    continue
    except Exception as e:
        print(f"Visual Agent: Gemini concept extraction notice ({e})")

    # 2. Rule-based keyword mapping for specific technical sectors
    title_lower = (event_title + " " + (findings_summary or "")).lower()
    
    if re.search(r'\b(?:surveillance|cctv|camera|security tech|infotech|stqc)\b', title_lower):
        return "modern electronic security surveillance camera, optical sensor lenses, advanced electronics circuit board"
    elif re.search(r'\b(?:pipe|welspun|steel|tubular|metallurgy|pipeline)\b', title_lower):
        return "industrial steel manufacturing facility, heavy infrastructure transport pipes, precision engineering"
    elif re.search(r'\b(?:crude oil|bbl|petroleum refinery|fuel pump|diesel|gasoline|opec)\b', title_lower):
        return "crude oil barrels, petroleum refinery facility, oil storage tanks, fuel pumps"
    elif re.search(r'\b(?:bank|rbi|fed|repo rate|inflation|interest rate|central bank|monetary)\b', title_lower):
        return "central bank building facade, currency banknotes, vault door, growth chart"
    elif re.search(r'\b(?:chip|chips|gpu|gpus|nvidia|semiconductor|ai hardware|intel|amd|silicon)\b', title_lower):
        return "silicon microchip, cloud datacenter server racks, circuit board"
    elif re.search(r'\b(?:ev|evs|electric car|electric vehicle|tesla|automotive assembly|vehicle fleet)\b', title_lower):
        return "electric car charging station, modern automobile assembly line"
    elif re.search(r'\b(?:crypto|bitcoin|btc|ethereum|eth|blockchain)\b', title_lower):
        return "golden bitcoin cryptocurrency coin, digital blockchain network"
    elif re.search(r'\b(?:pharma|pharmaceutical|biotech|vaccine)\b', title_lower):
        return "pharmaceutical laboratory, medical research flask, DNA helix"

    # 3. Use Event Subgenre Profile if identified
    if event_subgenre and event_subgenre in SUBGENRE_VISUAL_PROFILES:
        return SUBGENRE_VISUAL_PROFILES[event_subgenre]

    # 4. Fallback to company headquarters or financial market monitors
    if company_name:
        return f"{company_name} corporate headquarters, modern glass skyscraper, executive boardroom"
    
    return SUBGENRE_VISUAL_PROFILES["GENERAL_FINANCE"]


def generate_blog_banner(
    event_title: str,
    company_name: Optional[str] = None,
    category_name: Optional[str] = None,
    findings_summary: Optional[str] = None,
    event_subgenre: Optional[str] = None,
    custom_subject: Optional[str] = None,
    seed: Optional[int] = None
) -> str:
    """
    Generates a context-specific header banner image for a blog post using physical visual concepts:
    Tier 1: Pollinations AI dynamic generation via encoded physical visual prompt.
    Tier 2: Curated context-specific stock photo fallback matching the event subgenre.
    """
    import time
    static_images_dir = os.path.join(os.path.dirname(__file__), "..", "static", "images")
    os.makedirs(static_images_dir, exist_ok=True)

    hash_num = int(hashlib.md5(event_title.encode("utf-8")).hexdigest(), 16)
    
    if custom_subject and custom_subject.strip():
        visual_concepts = custom_subject.strip()
    else:
        # Extract concrete physical visual objects aligned to event subgenre
        visual_concepts = extract_visual_concepts(
            event_title=event_title,
            company_name=company_name,
            category_name=category_name,
            findings_summary=findings_summary,
            event_subgenre=event_subgenre
        )
    
    # Build sharp photorealistic visual prompt
    prompt = (
        f"High quality editorial photo of {visual_concepts}. "
        f"Professional news headline header graphic, clean composition, cinematic lighting, 8k resolution"
    )

    image_seed = seed if seed is not None else ((hash_num + int(time.time())) % 10000)

    # --- Dynamic Pollinations AI Generation ---
    try:
        encoded_prompt = urllib.parse.quote(prompt)
        # Attempt generation with flux model first for enhanced photorealism, then standard
        for model_param in ["&model=flux", ""]:
            try:
                pollinations_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?width=1200&height=630&seed={image_seed}&nologo=true{model_param}"
                res = httpx.get(pollinations_url, timeout=12.0, follow_redirects=True)
                if res.status_code == 200 and len(res.content) > 2000:
                    filename = f"banner_ai_{hash_num % 100000}_{image_seed}.jpg"
                    filepath = os.path.join(static_images_dir, filename)
                    with open(filepath, "wb") as f:
                        f.write(res.content)
                    return f"/static/images/{filename}"
            except Exception:
                continue
    except Exception as pe:
        print(f"Visual Agent: Pollinations fetch notice ({pe}). Falling back to curated image...")

    # --- Intelligent Sector-Matched Stock Photo Fallback ---
    # Guarantees no random candlestick crypto charts for non-market stories
    return resolve_smart_fallback(
        event_title=event_title,
        company_name=company_name,
        findings_summary=findings_summary,
        event_subgenre=event_subgenre,
        seed=image_seed
    )


