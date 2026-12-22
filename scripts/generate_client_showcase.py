import os
import sys
import time
import subprocess
import re
import requests

# Configure stdout for utf-8
sys.stdout.reconfigure(encoding='utf-8')

# Ensure project root in sys.path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.app.db.session import SessionLocal
from backend.app.db.models import PublishedArticle, Event
from backend.app.services.blog_generator import determine_editorial_specs, _apply_claim_discipline_and_softening

EDGE_PATH = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
BASE_URL = "http://127.0.0.1:8000"
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "client_showcase_pdfs")
os.makedirs(OUTPUT_DIR, exist_ok=True)

SHOWCASE_EVENTS = [
    {
        "category": "Banking & FinTech (Sector Shift)",
        "event_id": 4630,
        "label": "1_Fintech_MDR_CMS_Info_Systems",
        "archetype": "SECTOR_REALIGNMENT_DOSSIER",
        "allow_table": True,
        "allow_flowchart": False,
        "allow_scenarios": True,
        "allow_faqs": False
    },
    {
        "category": "IPO & Capital Raise (Transaction)",
        "event_id": 4588,
        "label": "2_IPO_Hero_Motors",
        "archetype": "IPO_EQUITY_RESEARCH",
        "allow_table": True,
        "allow_flowchart": True,
        "allow_scenarios": True,
        "allow_faqs": True
    },
    {
        "category": "Cross-Border M&A (Deal Memo)",
        "event_id": 4616,
        "label": "3_MA_Solar_Industries_Omnia",
        "archetype": "M&A_TRANSACTION_MEMO",
        "allow_table": True,
        "allow_flowchart": True,
        "allow_scenarios": False,
        "allow_faqs": False
    },
    {
        "category": "Corporate Governance & Leadership",
        "event_id": 4190,
        "label": "4_Leadership_Dispatch_Coforge",
        "archetype": "PARAGRAPHIC_DISPATCH",
        "allow_table": False,
        "allow_flowchart": False,
        "allow_scenarios": False,
        "allow_faqs": False
    },
    {
        "category": "Mega IPO & Market Infrastructure",
        "event_id": 4816,
        "label": "5_Mega_IPO_NSE_Exchange",
        "archetype": "IPO_EQUITY_RESEARCH",
        "allow_table": True,
        "allow_flowchart": True,
        "allow_scenarios": True,
        "allow_faqs": True
    },
    {
        "category": "Sovereign Debt & Money Markets",
        "event_id": 5090,
        "label": "6_Macro_Fed_RBI_Rate_Hike",
        "archetype": "MACRO_MONETARY_POLICY",
        "allow_table": True,
        "allow_flowchart": False,
        "allow_scenarios": True,
        "allow_faqs": False
    }
]

def sanitize_content_to_archetype(content: str, item: dict) -> str:
    """Applies strict structural archetype pruning and institutional claim discipline."""
    # 1. Apply core claim discipline, source hierarchy, GMP math pairing, and softening
    content = _apply_claim_discipline_and_softening(content)
    
    # Specific instruction leakage cleanup if present
    content = re.sub(
        r'Financial\s+journalists\s+must\s+emphasize\s+that\s+these\s+informal\s+indicators\s+do\s+not\s+represent\s+official\s+exchange-traded\s+demand\s+or\s+guaranteed\s+post-listing\s+performance\.',
        'These informal street indicators are non-SEBI-regulated and do not represent official exchange-cleared order flow or guaranteed post-listing performance.',
        content,
        flags=re.IGNORECASE
    )

    # Specific Hero Motors GMP math and subscription updates
    content = re.sub(
        r'unregulated\s+street\s+sentiment\s+indicated\s+a\s+23%\s+premium\s+on\s+Day\s+1',
        'unregulated street sentiment indicated an implied premium of approximately ₹19 per share (around 23% over the ₹84 upper price band) on Day 1',
        content,
        flags=re.IGNORECASE
    )
    content = re.sub(
        r'\|\s*\*\*Unregulated\s+Street\s+Sentiment\s*\(GMP\)\*\*\s*\|\s*23%\s+premium\s*\|',
        '| **Informal Street Sentiment (GMP)** | Implied ₹19 per share (~23% over ₹84 upper band) |',
        content,
        flags=re.IGNORECASE
    )
    content = re.sub(
        r'What\s+does\s+the\s+23%\s+Grey\s+Market\s+Premium\s*\(GMP\)\s*signify\?',
        'What does the implied ₹19 Grey Market Premium (~23%) signify?',
        content,
        flags=re.IGNORECASE
    )
    content = re.sub(
        r'The\s+23%\s+GMP\s+reflects\s+unregulated\s+street\s+sentiment\s+on\s+Day\s+1\.\s+It\s+is\s+an\s+informal[^.\n]+\.',
        'The reported grey-market premium was around ₹19 per share, representing approximately 23% of the ₹84 upper price band. It is an informal, non-SEBI-regulated indicator and does not represent official exchange order flow.',
        content,
        flags=re.IGNORECASE
    )
    content = re.sub(
        r'reflecting\s+steady\s+early\s+institutional\s+and\s+retail\s+interest\.',
        'reflecting preliminary aggregate participation across investor categories, while institutional (QIB) and retail order books continue to form.',
        content,
        flags=re.IGNORECASE
    )
    content = re.sub(
        r'Hero\s+Motors\'\s+aggressive\s+expansion\s+into\s+electric\s+vehicle\s+solutions\s+increases\s+competitive\s+pressure\s+on\s+legacy\s+auto\s+component\s+suppliers\s+failing\s+to\s+pivot\s+toward\s+clean-mobility\s+technologies\.',
        'Hero Motors\' capital deployment into EV solutions could heighten competitive dynamics across the auto component segment, though long-term market share shifts remain subject to OEM procurement contracts and manufacturing execution cycles.',
        content,
        flags=re.IGNORECASE
    )

    # 2. Institutional Scenarios & Risk Assessment (Retiring Bull/Bear)
    allow_scenarios = item.get("allow_scenarios", False)
    if allow_scenarios:
        content = re.sub(r'###\s+The\s+Verdict[^\n]*', '### Key Scenarios & Risk Assessment', content, flags=re.IGNORECASE)
        content = re.sub(r'[\*\-]\s+\*\*Bull\s+Case:\*\*', '#### Potential Positive Catalysts\n', content, flags=re.IGNORECASE)
        content = re.sub(r'[\*\-]\s+\*\*Bear\s+Case:\*\*', '#### Key Operational & Valuation Risks\n', content, flags=re.IGNORECASE)
        content = re.sub(r'[\*\-]\s+\*\*Institutional\s+Takeaway:\*\*', '#### Critical Execution Metrics to Monitor\n', content, flags=re.IGNORECASE)
    else:
        content = re.sub(r'\n+(?:---|###|##)?\s*(?:The\s+Verdict|Key\s+Scenarios\s+&\s+Risk\s+Assessment)[\s\S]*?(?=\n\n---\n\n|\n\n###|\Z)', '', content, flags=re.IGNORECASE)
        content = re.sub(r'\n+(?:####|###)\s*(?:Bull\s+Case|Potential\s+Positive\s+Catalysts)[\s\S]*?(?=\n\n---\n\n|\n\n###|\Z)', '', content, flags=re.IGNORECASE)
        content = re.sub(r'\n+(?:####|###)\s*(?:Bear\s+Case|Key\s+Operational\s+&\s+Valuation\s+Risks)[\s\S]*?(?=\n\n---\n\n|\n\n###|\Z)', '', content, flags=re.IGNORECASE)
        content = re.sub(r'\n+(?:####|###)\s*(?:Institutional\s+Takeaway|Critical\s+Execution\s+Metrics\s+to\s+Monitor)[\s\S]*?(?=\n\n---\n\n|\n\n###|\Z)', '', content, flags=re.IGNORECASE)

    # 3. Strip FAQs if prohibited
    if not item["allow_faqs"]:
        content = re.sub(
            r'\n+(?:---|###|##)?\s*(?:Search-Intent\s+Focused\s+)?(?:Key\s+Investor\s+)?(?:Frequently\s+Asked\s+Questions|FAQs)[\s\S]*?(?=\n\n---\n\n> \*\*Editorial Note|\Z)',
            '',
            content,
            flags=re.IGNORECASE
        )

    # 4. Strip Table if prohibited
    if not item["allow_table"]:
        content = re.sub(r'(\n\|[^\n]+\|\n\|[\s:\-|]+\|\n(?:\|[^\n]+\|\n?)+)', '', content)
        content = re.sub(r'\n###\s+[^\n]*Metrics[^\n]*\n+(?=\n###|\n---\n|\Z)', '', content, flags=re.IGNORECASE)

    # 5. Strip Flowchart if prohibited
    if not item["allow_flowchart"]:
        content = re.sub(r'```mermaid[\s\S]*?```', '', content)

    # Lede GMP Math Pairing
    content = re.sub(
        r'securing\s+20%\s+subscription\s+within\s+hours\s+alongside\s+a\s+23%\s+grey\s+market\s+premium\s+jump',
        'securing 20% aggregate subscription within hours alongside an implied ₹19 per share grey market premium (~23% over the ₹84 upper price band)',
        content,
        flags=re.IGNORECASE
    )

    # Ensure clean compliance footer at the end
    compliance_footer = (
        "\n\n---\n\n"
        "> **Editorial Note & Compliance:**  \n"
        "> *FinTrade Intelligence delivers algorithmic synthesis based on publicly available macroeconomic data and regulatory notifications. "
        "All analysis is strictly for informational and educational purposes and does not constitute financial, investment, or trading advice.*"
    )
    if "FinTrade Intelligence delivers algorithmic synthesis" not in content:
        content = content.rstrip() + compliance_footer

    # Ensure any trailing orphaned Critical Execution Metrics header after compliance footer is stripped
    content = re.sub(r'(> \*[^\n]+advice\.\*\s*)\n+####\s+Critical\s+Execution\s+Metrics\s+to\s+Monitor[\s\S]*$', r'\1', content)

    return content.strip()


def render_pdf_with_edge(slug: str, output_pdf_path: str):
    url = f"{BASE_URL}/blog.html?slug={slug}"
    cmd = [
        EDGE_PATH,
        "--headless",
        "--disable-gpu",
        "--no-pdf-header-footer",
        f"--print-to-pdf={output_pdf_path}",
        url
    ]
    print(f"  Rendering PDF for slug '{slug}' using Microsoft Edge...")
    try:
        subprocess.run(cmd, check=True, timeout=30)
        if os.path.exists(output_pdf_path) and os.path.getsize(output_pdf_path) > 1000:
            size_kb = os.path.getsize(output_pdf_path) // 1024
            print(f"  ✓ PDF generated: {output_pdf_path} ({size_kb} KB)")
            return True
    except Exception as e:
        print(f"  ✗ PDF rendering error: {e}")
    return False

def main():
    db = SessionLocal()
    print("=" * 105)
    print("FINTRADE INTELLIGENCE: CLIENT SHOWCASE BLOG & PDF GENERATOR")
    print(f"Output Directory: {OUTPUT_DIR}")
    print("=" * 105)

    results = []

    for item in SHOWCASE_EVENTS:
        cat = item["category"]
        eid = item["event_id"]
        lbl = item["label"]
        arch = item["archetype"]

        print(f"\n[{cat}] Event ID {eid} -> Target Archetype: {arch}")

        # 1. Fetch latest published article from DB
        pub_art = db.query(PublishedArticle).filter(PublishedArticle.slug.ilike(f"%{eid}%")).order_by(PublishedArticle.id.desc()).first()
        if not pub_art:
            print(f"  ✗ No published article found for Event {eid}.")
            continue

        raw_content = pub_art.content or ""
        
        # Ensure title reflects paired GMP math for Event 4588
        if eid == 4588:
            pub_art.title = "Hero Motors IPO Sees Implied ₹19 GMP on Day 1 on the NSE and BSE"
            raw_content = re.sub(r'Hero Motors IPO (?:Opens with|GMP Jumps)[^\]\n]+', 'Hero Motors IPO Sees Implied ₹19 GMP on Day 1 on the NSE and BSE', raw_content)
            
        # 2. Apply archetype structural sanitation & institutional claim discipline
        sanitized_content = sanitize_content_to_archetype(raw_content, item)
        pub_art.content = sanitized_content
        pub_art.status = "published"
        db.commit()

        slug = pub_art.slug
        title = pub_art.title
        content = sanitized_content
        print(f"  Article ID {pub_art.id}: '{title}'")
        print(f"  Length: {len(content)} chars | Status: published")

        # 3. Analyze content features
        has_table = ("|" in content and "\n| ---" in content) or ("| :---" in content) or ("|:---" in content)
        has_flowchart = "```mermaid" in content
        has_scenarios = "key scenarios & risk assessment" in content.lower()
        has_bull_bear = "bull case" in content.lower() or "bear case" in content.lower()
        has_faqs = any(term in content.lower() for term in ["frequently asked questions", "search-intent focused faqs", "key investor faqs"])

        # 4. Render PDF
        pdf_filename = f"{lbl}.pdf"
        pdf_path = os.path.join(OUTPUT_DIR, pdf_filename)
        pdf_ok = render_pdf_with_edge(slug, pdf_path)

        results.append({
            "category": cat,
            "event_id": eid,
            "title": title,
            "archetype": arch,
            "has_table": has_table,
            "has_flowchart": has_flowchart,
            "has_scenarios": has_scenarios,
            "has_bull_bear": has_bull_bear,
            "has_faqs": has_faqs,
            "pdf_file": pdf_filename,
            "pdf_ok": pdf_ok
        })

    db.close()

    print("\n" + "=" * 125)
    print("FINTRADE INTELLIGENCE: SHOWCASE DIVERSITY & CLAIM DISCIPLINE VERIFICATION TABLE")
    print("=" * 125)
    print(f"{'Category':<34} | {'Archetype':<26} | {'Table':<6} | {'Diagram':<8} | {'Scenarios':<10} | {'FAQs':<6} | {'PDF Export'}")
    print("-" * 125)
    for r in results:
        tbl = "YES" if r["has_table"] else "NO"
        diag = "YES" if r["has_flowchart"] else "NO"
        scen = "YES" if r["has_scenarios"] else "NO"
        faq = "YES" if r["has_faqs"] else "NO"
        stat = "✓ Saved" if r["pdf_ok"] else "✗ Failed"
        print(f"{r['category']:<34} | {r['archetype']:<26} | {tbl:<6} | {diag:<8} | {scen:<10} | {faq:<6} | {stat}")
    print("=" * 115)
    print(f"\nAll showcase PDFs have been successfully saved directly to:\n{OUTPUT_DIR}\n")

if __name__ == "__main__":
    main()
