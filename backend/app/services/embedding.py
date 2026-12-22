import os
import time
from functools import lru_cache
from typing import Optional
from google import genai
from backend.app.config import settings

# Initialize GenAI client
client = None
if settings.GEMINI_API_KEY and settings.GEMINI_API_KEY not in ("mock_key", "your_gemini_api_key_here", ""):
    try:
        client = genai.Client(api_key=settings.GEMINI_API_KEY)
    except Exception as e:
        print(f"Error initializing google-genai client: {e}")

def generate_embedding_text(title: str, description: Optional[str], source_name: str) -> str:
    """
    Constructs a clean, structured string representing the article's core semantic context.
    """
    desc = description or ""
    return f"TITLE: {title.strip()}\nDESCRIPTION: {desc.strip()}\nSOURCE: {source_name.strip()}"

@lru_cache(maxsize=1000)
def get_embedding(text: str) -> Optional[list[float]]:
    """
    Generates a text embedding vector using the Google GenAI SDK and text-embedding-004.
    Includes LRU caching and exponential backoff on 429 rate limit errors.
    Falls back to a deterministic mock vector if all retries fail.
    """
    if not client:
        if settings.ENVIRONMENT != "test":
            print("Notice: Gemini client unavailable; skipping embedding.")
            return None
        return _local_deterministic_mock_vector(text)
        
    retries = 3
    for attempt in range(retries):
        try:
            response = client.models.embed_content(
                model=settings.GEMINI_EMBEDDING_MODEL,
                contents=text,
                config=dict(output_dimensionality=settings.GEMINI_EMBEDDING_DIMENSION)
            )
            if response and hasattr(response, "embedding") and response.embedding:
                return list(response.embedding.values)
            elif response and hasattr(response, "embeddings") and response.embeddings:
                return list(response.embeddings[0].values)
        except Exception as e:
            err_str = str(e)
            if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                sleep_time = (2 ** attempt)  # 1s, 2s, 4s backoff
                print(f"Gemini embedding API rate limited (429). Retrying in {sleep_time}s (attempt {attempt+1}/{retries})...")
                time.sleep(sleep_time)
            else:
                print(f"Error calling Gemini Embedding API: {e}.")
                break

    if settings.ENVIRONMENT != "test":
        return None
    return _local_deterministic_mock_vector(text)



def _local_deterministic_mock_vector(text: str) -> list[float]:
    """Generates a deterministic float vector based on text SHA256 hash."""
    import hashlib
    h = hashlib.sha256(text.encode('utf-8')).digest()
    dim = getattr(settings, "GEMINI_EMBEDDING_DIMENSION", 768)
    values = []
    for i in range(dim):
        byte_val = h[i % len(h)]
        val = (byte_val / 127.5) - 1.0
        values.append(val)
    return values
