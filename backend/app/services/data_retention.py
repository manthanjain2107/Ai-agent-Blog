import logging
from datetime import datetime, timedelta
from typing import Dict, Any
from sqlalchemy.orm import Session

from backend.app.db.models import Article, PublicationSource, SourceFetchLog
from backend.app.services.vector_db import delete_article_vectors

logger = logging.getLogger(__name__)

def run_data_retention_pruning(db: Session) -> Dict[str, Any]:
    """
    Executes automated data retention cleanup:
    1. Prunes duplicate/ignored raw articles older than 7 days.
    2. Prunes raw collected articles older than 30 days that were never published in blog posts.
    3. Permanently protects published articles & primary sources.
    4. Deletes corresponding Qdrant vector points for pruned articles.
    5. Prunes source fetch logs older than 14 days.
    """
    now = datetime.utcnow()
    dup_ignored_cutoff = now - timedelta(days=7)
    unpublished_cutoff = now - timedelta(days=30)
    logs_cutoff = now - timedelta(days=14)

    # 1. Identify duplicate & ignored articles older than 7 days
    dup_ignored_ids = [
        row[0] for row in db.query(Article.id)
        .filter(Article.status.in_(["duplicate", "ignored"]))
        .filter(Article.created_at < dup_ignored_cutoff)
        .all()
    ]

    # 2. Identify protected source article IDs (linked to published articles)
    protected_subquery = (
        db.query(PublicationSource.source_article_id)
        .filter(PublicationSource.source_article_id.isnot(None))
    )

    # 3. Identify raw collected articles older than 30 days that are not protected
    unpublished_ids = [
        row[0] for row in db.query(Article.id)
        .filter(Article.status == "collected")
        .filter(Article.created_at < unpublished_cutoff)
        .filter(Article.id.notin_(protected_subquery))
        .all()
    ]

    # Combine article IDs to prune
    articles_to_delete = list(set(dup_ignored_ids + unpublished_ids))

    deleted_articles_count = 0
    if articles_to_delete:
        # Delete Qdrant vector points
        try:
            delete_article_vectors(articles_to_delete)
        except Exception as qe:
            logger.warning(f"Failed to prune Qdrant vector points: {qe}")

        # Delete database records in chunks of 500 to avoid lock escalation
        chunk_size = 500
        for i in range(0, len(articles_to_delete), chunk_size):
            chunk = articles_to_delete[i:i + chunk_size]
            deleted_articles_count += (
                db.query(Article)
                .filter(Article.id.in_(chunk))
                .delete(synchronize_session=False)
            )

    # 4. Prune source fetch logs older than 14 days
    deleted_logs_count = (
        db.query(SourceFetchLog)
        .filter(SourceFetchLog.started_at < logs_cutoff)
        .delete(synchronize_session=False)
    )


    db.commit()

    stats = {
        "pruned_duplicate_ignored": len(dup_ignored_ids),
        "pruned_unpublished_raw": len(unpublished_ids),
        "total_articles_deleted": deleted_articles_count,
        "fetch_logs_deleted": deleted_logs_count,
        "executed_at": now.isoformat()
    }

    logger.info(
        f"[Retention Engine] Cleanup complete: {deleted_articles_count} articles deleted, "
        f"{deleted_logs_count} fetch logs pruned."
    )
    return stats
