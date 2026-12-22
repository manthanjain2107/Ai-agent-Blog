import sys
import os

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

from backend.app.db.session import SessionLocal
from backend.app.db.models import Source, Category

def test_db_connection():
    db = SessionLocal()
    try:
        sources_count = db.query(Source).count()
        categories_count = db.query(Category).count()
        print("--- DB Connection Test ---")
        print(f"Connection Successful!")
        print(f"Sources in Database: {sources_count}")
        print(f"Categories in Database: {categories_count}")
        assert sources_count > 0, "No sources seeded!"
        assert categories_count > 0, "No categories seeded!"
        print("Success: All sanity checks passed!")
    except Exception as e:
        print(f"Error connecting/testing database: {e}")
        sys.exit(1)
    finally:
        db.close()

if __name__ == "__main__":
    test_db_connection()
