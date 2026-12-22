from typing import List, Dict, Any, Optional
from qdrant_client import QdrantClient
from qdrant_client.http import models as qmodels
from backend.app.config import settings

_client: Optional[QdrantClient] = None

def get_qdrant_client() -> Optional[QdrantClient]:
    """
    Lazy singleton getter for Qdrant client to ensure single process initialization.
    Handles process file locks gracefully if another instance is active.
    """
    global _client
    if _client is None:
        try:
            _client = QdrantClient(path=settings.QDRANT_PATH)
            _init_collection(_client)
        except Exception as e:
            print(f"Warning: Qdrant client initialization lock notice ({e}).")
            return None
    return _client

def __getattr__(name: str):
    if name == "client":
        return get_qdrant_client()
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")

def init_collection(client: Optional[QdrantClient] = None):
    """
    Ensures that the collection exists in Qdrant with the correct dimensions and distance metric.
    """
    c = client or get_qdrant_client()
    collection_name = settings.QDRANT_COLLECTION
    try:
        c.get_collection(collection_name)
    except Exception:
        print(f"Creating Qdrant collection '{collection_name}' with size {settings.GEMINI_EMBEDDING_DIMENSION}...")
        c.create_collection(
            collection_name=collection_name,
            vectors_config=qmodels.VectorParams(
                size=settings.GEMINI_EMBEDDING_DIMENSION,
                distance=qmodels.Distance.COSINE
            )
        )

def _init_collection(client: QdrantClient):
    init_collection(client)

def upsert_article_vector(article_id: int, vector: List[float], payload: Dict[str, Any]):
    """
    Stores an article vector along with its metadata payload in Qdrant.
    """
    client = get_qdrant_client()
    if not client:
        return
    collection_name = settings.QDRANT_COLLECTION
    # Set default object_type
    payload["object_type"] = "article"
    
    try:
        client.upsert(
            collection_name=collection_name,
            points=[
                qmodels.PointStruct(
                    id=article_id,
                    vector=vector,
                    payload=payload
                )
            ]
        )
    except Exception as e:
        print(f"Warning: Failed to upsert vector for article {article_id}: {e}")

def delete_article_vectors(article_ids: List[int]):
    """
    Deletes article vector points from Qdrant by their integer IDs.
    Used during automated data retention cleanup.
    """
    if not article_ids:
        return
    client = get_qdrant_client()
    if not client:
        return
    collection_name = settings.QDRANT_COLLECTION
    try:
        client.delete(
            collection_name=collection_name,
            points_selector=qmodels.PointIdsList(points=article_ids)
        )
        print(f"[Qdrant] Successfully pruned {len(article_ids)} vector points from '{collection_name}'.")
    except Exception as e:
        print(f"Warning: Failed to delete Qdrant vector points: {e}")


def search_similar_articles(
    vector: List[float], 
    limit: int = 5, 
    score_threshold: float = 0.82, 
    region: Optional[str] = None
) -> List[Any]:

    """
    Searches for semantically similar articles in Qdrant.
    Allows filtering by region metadata.
    """
    client = get_qdrant_client()
    if not client:
        return []
    collection_name = settings.QDRANT_COLLECTION
    
    # Construct filters
    must_conditions = [
        qmodels.FieldCondition(
            key="object_type",
            match=qmodels.MatchValue(value="article")
        )
    ]
    
    if region:
        must_conditions.append(
            qmodels.FieldCondition(
                key="region",
                match=qmodels.MatchValue(value=region)
            )
        )
        
    query_filter = qmodels.Filter(must=must_conditions)
    
    try:
        if hasattr(client, "query_points"):
            res = client.query_points(
                collection_name=collection_name,
                query=vector,
                limit=limit,
                score_threshold=score_threshold,
                query_filter=query_filter
            )
            return res.points if hasattr(res, "points") else res
        elif hasattr(client, "search"):
            return client.search(
                collection_name=collection_name,
                query_vector=vector,
                limit=limit,
                score_threshold=score_threshold,
                query_filter=query_filter
            )
        else:
            return []
    except Exception as e:
        print(f"Warning: Qdrant search error: {e}")
        return []


