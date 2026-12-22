"""
Fast deduplication migration service to merge duplicate Event records in PostgreSQL.
"""
from collections import defaultdict
from sqlalchemy.orm import Session
from backend.app.db.session import SessionLocal
from backend.app.db.models import Event, Article
from backend.app.services.ranker import recalculate_event_rankings

def deduplicate_events(db: Session) -> dict:
    events = db.query(Event).order_by(Event.id.asc()).all()
    grouped = defaultdict(list)
    
    for ev in events:
        norm_title = ev.title.strip().lower() if ev.title else f"event_{ev.id}"
        grouped[norm_title].append(ev)
        
    merged_count = 0
    deleted_count = 0
    
    for norm_title, ev_list in grouped.items():
        if len(ev_list) <= 1:
            continue
            
        # The first event created is our primary canonical event
        primary = ev_list[0]
        duplicates = ev_list[1:]
        dupe_ids = [d.id for d in duplicates]
        
        # 1. Update all articles pointing to any of the duplicate event IDs in one query
        db.query(Article).filter(Article.event_id.in_(dupe_ids)).update(
            {Article.event_id: primary.id},
            synchronize_session=False
        )
        
        # 2. Delete the duplicate events in one query
        db.query(Event).filter(Event.id.in_(dupe_ids)).delete(synchronize_session=False)
        
        deleted_count += len(dupe_ids)
        merged_count += 1
        
        # 3. Update source count for the primary event
        total_arts = db.query(Article).filter_by(event_id=primary.id).all()
        primary.source_count = len(total_arts)
        primary.unique_source_count = len(set(a.source_id for a in total_arts if a.source_id))
        
    db.commit()
    print(f"Merged {merged_count} event clusters, deleted {deleted_count} duplicate rows.")
    
    # 4. Recalculate rankings across all remaining unique events
    recalculate_event_rankings(db)
    
    return {
        "merged_event_groups": merged_count,
        "deleted_duplicate_events": deleted_count
    }

if __name__ == "__main__":
    db = SessionLocal()
    try:
        res = deduplicate_events(db)
        print(f"Deduplication completed successfully: {res}")
    finally:
        db.close()
