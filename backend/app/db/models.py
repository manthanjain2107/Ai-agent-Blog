from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Text, Float, Boolean, DateTime, Date, ForeignKey, Table, JSON, UniqueConstraint
)
from sqlalchemy.orm import relationship
from backend.app.db.session import Base

# Association table for Article <-> Category (Many-to-Many)
article_categories = Table(
    'article_categories',
    Base.metadata,
    Column('article_id', Integer, ForeignKey('articles.id', ondelete='CASCADE'), primary_key=True),
    Column('category_id', Integer, ForeignKey('categories.id', ondelete='CASCADE'), primary_key=True)
)

class Source(Base):
    __tablename__ = 'sources'

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    base_url = Column(String(255), nullable=False)
    feed_url = Column(String(255), nullable=True)
    source_type = Column(String(50), nullable=False)  # 'official', 'rss', 'government', 'exchanges'
    connector_type = Column(String(50), nullable=False, default='rss')
    country = Column(String(10), nullable=False, default='IN')
    region = Column(String(20), nullable=False, default='IN')
    language = Column(String(10), nullable=False, default='en')
    trust_score = Column(Float, nullable=False, default=1.0)
    is_active = Column(Boolean, nullable=False, default=True)
    collection_interval = Column(String(50), nullable=False, default='15m')
    last_checked_at = Column(DateTime, nullable=True)
    last_success_at = Column(DateTime, nullable=True)
    last_failure_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    articles = relationship("Article", back_populates="source", cascade="all, delete-orphan")
    fetch_logs = relationship("SourceFetchLog", back_populates="source", cascade="all, delete-orphan")


class Article(Base):
    __tablename__ = 'articles'

    id = Column(Integer, primary_key=True)
    source_id = Column(Integer, ForeignKey('sources.id', ondelete='CASCADE'), nullable=False)
    title = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)
    content = Column(Text, nullable=True)
    url = Column(String(2048), nullable=False)
    content_hash = Column(String(64), nullable=False, unique=True, index=True)
    published_at = Column(DateTime, nullable=False)
    collected_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    country = Column(String(10), nullable=False, default='IN')
    region = Column(String(20), nullable=False, default='IN')
    language = Column(String(10), nullable=False, default='en')
    external_id = Column(String(100), nullable=True)
    company_name = Column(String(255), nullable=True)
    ticker = Column(String(50), nullable=True)
    document_type = Column(String(50), nullable=True)
    article_type = Column(String(50), nullable=False, default='news')
    attachment_url = Column(String(2048), nullable=True)
    status = Column(String(50), nullable=False, default='collected')  # 'collected', 'processed', 'duplicate', 'ignored', 'selected', 'analyzed'
    event_id = Column(Integer, ForeignKey('events.id', ondelete='SET NULL'), nullable=True)
    canonical_article_id = Column(Integer, ForeignKey('articles.id', ondelete='SET NULL'), nullable=True)
    
    # Ranking metrics
    market_impact_score = Column(Float, nullable=True)
    novelty_score = Column(Float, nullable=True)
    significance_score = Column(Float, nullable=True)
    classification_confidence = Column(Float, nullable=True)
    
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    # Relationships
    source = relationship("Source", back_populates="articles")
    event = relationship("Event", back_populates="articles")
    categories = relationship("Category", secondary=article_categories, back_populates="articles")
    entities = relationship("ArticleEntity", back_populates="article", cascade="all, delete-orphan")
    canonical_article = relationship("Article", remote_side=[id], backref="duplicates")


class Company(Base):
    __tablename__ = 'companies'

    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False)
    ticker = Column(String(50), nullable=False, index=True)
    exchange = Column(String(50), nullable=False)  # 'NSE', 'BSE', 'NASDAQ', 'NYSE'
    sector = Column(String(100), nullable=True)
    industry = Column(String(100), nullable=True)
    country = Column(String(10), nullable=False, default='IN')
    sec_cik = Column(String(50), nullable=True, index=True)
    tier = Column(String(50), nullable=False, default='mid_cap')  # 'large_cap', 'mid_cap', 'small_cap'
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    # Relationships
    events = relationship("Event", back_populates="company")
    entities = relationship("ArticleEntity", back_populates="company", cascade="all, delete-orphan")
    published_articles = relationship("PublishedArticle", back_populates="company")


class Event(Base):
    __tablename__ = 'events'

    id = Column(Integer, primary_key=True)
    event_type = Column(String(100), nullable=False)  # 'IPO', 'Earnings', 'M&A', 'Regulatory'
    title = Column(String(255), nullable=False)
    company_id = Column(Integer, ForeignKey('companies.id', ondelete='SET NULL'), nullable=True)
    event_date = Column(Date, nullable=False)
    region = Column(String(20), nullable=False, default='IN')
    country = Column(String(10), nullable=False, default='IN')
    status = Column(String(50), nullable=False, default='active')
    event_time = Column(DateTime, nullable=True)
    importance_score = Column(Float, nullable=True)
    latest_update_at = Column(DateTime, nullable=True)
    unique_source_count = Column(Integer, nullable=False, default=1)
    source_count = Column(Integer, nullable=False, default=1)
    primary_source_available = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    # Relationships
    company = relationship("Company", back_populates="events")
    articles = relationship("Article", back_populates="event")


class Category(Base):
    __tablename__ = 'categories'

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    slug = Column(String(100), nullable=False, unique=True, index=True)
    parent_id = Column(Integer, ForeignKey('categories.id', ondelete='CASCADE'), nullable=True)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)

    # Hierarchical Relationships
    parent = relationship("Category", remote_side=[id], back_populates="children")
    children = relationship("Category", back_populates="parent", cascade="all, delete-orphan")

    # Article Association
    articles = relationship("Article", secondary=article_categories, back_populates="categories")
    published_articles = relationship("PublishedArticle", back_populates="category")


class ArticleEntity(Base):
    __tablename__ = 'article_entities'

    id = Column(Integer, primary_key=True)
    article_id = Column(Integer, ForeignKey('articles.id', ondelete='CASCADE'), nullable=False)
    company_id = Column(Integer, ForeignKey('companies.id', ondelete='CASCADE'), nullable=False)
    entity_type = Column(String(50), nullable=False)  # 'primary_subject', 'mentioned'
    relevance_score = Column(Float, nullable=False, default=1.0)

    # Relationships
    article = relationship("Article", back_populates="entities")
    company = relationship("Company", back_populates="entities")


class PublishedArticle(Base):
    __tablename__ = 'published_articles'

    id = Column(Integer, primary_key=True)
    title = Column(String(255), nullable=False)
    slug = Column(String(255), nullable=False, unique=True, index=True)
    editorial_angle = Column(String(255), nullable=True)
    summary = Column(Text, nullable=True)
    content = Column(Text, nullable=False)
    category_id = Column(Integer, ForeignKey('categories.id', ondelete='RESTRICT'), nullable=False)
    company_id = Column(Integer, ForeignKey('companies.id', ondelete='SET NULL'), nullable=True)
    status = Column(String(50), nullable=False, default='draft')  # 'draft', 'approved', 'published', 'archived'
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)
    approved_at = Column(DateTime, nullable=True)
    published_at = Column(DateTime, nullable=True)
    published_url = Column(String(255), nullable=True)

    # Relationships
    category = relationship("Category", back_populates="published_articles")
    company = relationship("Company", back_populates="published_articles")
    sources = relationship("PublicationSource", back_populates="publication", cascade="all, delete-orphan")
    versions = relationship("ArticleVersion", back_populates="published_article", cascade="all, delete-orphan")


class ArticleVersion(Base):
    __tablename__ = 'article_versions'

    id = Column(Integer, primary_key=True)
    published_article_id = Column(Integer, ForeignKey('published_articles.id', ondelete='CASCADE'), nullable=False)
    version = Column(Integer, nullable=False, default=1)
    content = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    status_snapshot = Column(String(50), nullable=False, default='draft')

    # Relationships
    published_article = relationship("PublishedArticle", back_populates="versions")


class PublicationSource(Base):
    __tablename__ = 'publication_sources'

    id = Column(Integer, primary_key=True)
    publication_id = Column(Integer, ForeignKey('published_articles.id', ondelete='CASCADE'), nullable=False)
    source_article_id = Column(Integer, ForeignKey('articles.id', ondelete='SET NULL'), nullable=True)
    source_url = Column(String(2048), nullable=False)
    source_name = Column(String(100), nullable=False)
    source_type = Column(String(50), nullable=False)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    # Relationships
    publication = relationship("PublishedArticle", back_populates="sources")



class SourceFetchLog(Base):
    __tablename__ = 'source_fetch_logs'

    id = Column(Integer, primary_key=True)
    source_id = Column(Integer, ForeignKey('sources.id', ondelete='CASCADE'), nullable=False)
    started_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    status = Column(String(50), nullable=False)  # 'success', 'failed'
    articles_found = Column(Integer, nullable=False, default=0)
    error_message = Column(Text, nullable=True)

    # Relationships
    source = relationship("Source", back_populates="fetch_logs")


class AdminUser(Base):
    __tablename__ = 'admin_users'

    id = Column(Integer, primary_key=True)
    email = Column(String(100), nullable=False, unique=True, index=True)
    password_hash = Column(String(255), nullable=False)
    name = Column(String(100), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class CompanySource(Base):
    __tablename__ = 'company_sources'

    id = Column(Integer, primary_key=True)
    company_id = Column(Integer, ForeignKey('companies.id', ondelete='CASCADE'), nullable=False)
    source_name = Column(String(100), nullable=False)
    source_type = Column(String(50), nullable=False, default='company_official')
    url = Column(String(2048), nullable=False)
    feed_url = Column(String(2048), nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)
    last_checked_at = Column(DateTime, nullable=True)
    last_success_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)

    # Relationships
    company = relationship("Company", backref="sources")


class MarketPrice(Base):
    __tablename__ = 'market_prices'

    id = Column(Integer, primary_key=True)
    ticker = Column(String(50), nullable=False, index=True)
    date = Column(DateTime, nullable=False, index=True)
    open_price = Column(Float, nullable=False)
    high_price = Column(Float, nullable=False)
    low_price = Column(Float, nullable=False)
    close_price = Column(Float, nullable=False)
    volume = Column(Integer, nullable=False)
    interval = Column(String(20), nullable=False, default='1d')
    currency = Column(String(20), nullable=False, default='INR')
    source = Column(String(100), nullable=False)
    retrieved_at = Column(DateTime, nullable=False, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint('ticker', 'date', 'interval', name='uq_ticker_date_interval'),
    )


class MacroIndicator(Base):
    __tablename__ = 'macro_indicators'

    id = Column(Integer, primary_key=True)
    indicator = Column(String(100), nullable=False, index=True)
    country = Column(String(10), nullable=False, default='IN')
    date = Column(DateTime, nullable=False, index=True)
    period = Column(String(50), nullable=False)
    release_date = Column(Date, nullable=False)
    value = Column(Float, nullable=False)
    unit = Column(String(20), nullable=False)
    frequency = Column(String(50), nullable=False)
    source = Column(String(100), nullable=False)
    retrieved_at = Column(DateTime, nullable=False, default=datetime.utcnow)


