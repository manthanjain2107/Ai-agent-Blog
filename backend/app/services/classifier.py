import re
from sqlalchemy.orm import Session
from backend.app.db.models import Article, Category, Company, ArticleEntity
from backend.app.services.llm_service import classify_article, ArticleAnalysis

def run_article_classification(db: Session, article: Article) -> bool:
    """
    Orchestrates the classification, category mapping, and entity extraction
    for a collected article, using the Gemini API.
    """
    analysis = classify_article(article.title, article.description)
    if not analysis:
        # Fallback state if LLM API is unavailable
        article.status = "ai_processing_pending"
        db.commit()
        return False
        
    # 1. Map Categories
    # Fetch primary category
    primary_cat = db.query(Category).filter_by(slug=analysis.primary_category).first()
    if primary_cat:
        if primary_cat not in article.categories:
            article.categories.append(primary_cat)
            
    # Fetch secondary categories
    for slug in analysis.secondary_categories:
        cat = db.query(Category).filter_by(slug=slug).first()
        if cat and cat not in article.categories:
            article.categories.append(cat)
            
    # 2. Map Companies (Entities) & Auto-Seed Missing Companies
    matched_company_ids = set()
    
    # Check by ticker first (auto-seed if missing)
    for raw_ticker in analysis.tickers:
        ticker = raw_ticker.strip().upper()
        if not ticker or len(ticker) > 20:
            continue
            
        company = db.query(Company).filter(Company.ticker.ilike(ticker)).first()
        if not company:
            # Auto-seed new company from ticker
            co_name = analysis.companies[0] if analysis.companies else f"{ticker} Corporation"
            exchange = "NSE" if article.country == "IN" else "NASDAQ"
            company = Company(
                name=co_name,
                ticker=ticker,
                exchange=exchange,
                country=article.country or "IN",
                tier="mid_cap"
            )
            db.add(company)
            db.flush()
            print(f"Auto-seeded new company from ticker: {company.name} ({company.ticker})")

        if company and company.id not in matched_company_ids:
            ent = ArticleEntity(
                article_id=article.id,
                company_id=company.id,
                entity_type="primary_subject",
                relevance_score=1.0
            )
            db.add(ent)
            matched_company_ids.add(company.id)
            
            # Attach verified ticker and name directly to article
            if not getattr(article, 'ticker', None):
                article.ticker = company.ticker
            if not getattr(article, 'company_name', None):
                article.company_name = company.name

    # Check by company name next (match existing verified companies only)
    for co_name in analysis.companies:
        co_name_clean = co_name.strip()
        if not co_name_clean or len(co_name_clean) < 3:
            continue
            
        company = db.query(Company).filter(Company.name.ilike(co_name_clean)).first()
        if not company:
            company = db.query(Company).filter(Company.name.ilike(f"%{co_name_clean}%")).first()
            
        if company and company.id not in matched_company_ids:
            ent = ArticleEntity(
                article_id=article.id,
                company_id=company.id,
                entity_type="mentioned",
                relevance_score=0.8
            )
            db.add(ent)
            matched_company_ids.add(company.id)
            if not getattr(article, 'ticker', None):
                article.ticker = company.ticker
            if not getattr(article, 'company_name', None):
                article.company_name = company.name
        else:
            # Unlisted / non-equity entity: store authentic name without fabricating a ticker
            if not getattr(article, 'company_name', None) and len(co_name_clean) >= 4:
                if not any(gw in co_name_clean.lower() for gw in ["reserve bank", "government", "ministry", "central bank", "statist"]):
                    article.company_name = co_name_clean
            
    # 3. Save scores and update status
    article.market_impact_score = analysis.market_impact_score
    article.novelty_score = analysis.novelty_score
    article.significance_score = analysis.significance_score
    article.classification_confidence = analysis.classification_confidence
    article.status = "classified"
    
    db.commit()
    print(f"Article {article.id} successfully classified with confidence {analysis.classification_confidence:.2f}")
    return True
