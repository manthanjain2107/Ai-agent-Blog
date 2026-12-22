import sys
import os

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from backend.app.db.session import SessionLocal
from backend.app.db.models import Article, SourceFetchLog
from backend.app.sources.orchestrator import run_collector_pipeline

def run_smoke_test():
    print("--- Running Ingestion Smoke Test ---")
    db = SessionLocal()
    try:
        # Count articles before
        articles_before = db.query(Article).count()
        print(f"Articles in DB before run: {articles_before}")
        
        # Run orchestrator
        results = run_collector_pipeline(db)
        
        # Print results
        print("\nPipeline Execution Results:")
        for source_name, details in results.items():
            print(f"- {source_name}: {details['status'].upper()} (New Articles Added: {details['added']})")
            if details['error']:
                print(f"  Error: {details['error']}")
                
        # Count articles after
        articles_after = db.query(Article).count()
        fetch_logs_count = db.query(SourceFetchLog).count()
        
        print(f"\nArticles in DB after run: {articles_after} (Diff: +{articles_after - articles_before})")
        print(f"Total Source Fetch Logs: {fetch_logs_count}")
        
    except Exception as e:
        print(f"Error during smoke test: {e}")
        sys.exit(1)
    finally:
        db.close()

if __name__ == "__main__":
    run_smoke_test()
