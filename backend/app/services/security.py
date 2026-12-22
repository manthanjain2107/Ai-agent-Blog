import os
import hmac
import json
import base64
import hashlib
from datetime import datetime, timedelta
from typing import Optional, Dict, Any

from backend.app.config import settings

# JWT Secret Configuration fallback
JWT_SECRET_KEY = getattr(settings, "JWT_SECRET_KEY", "fintrade_secret_key_1234567890_super_secure")

def hash_password(password: str) -> str:
    """Hashes a password using PBKDF2-HMAC-SHA256 with a random salt."""
    salt = os.urandom(16)
    pwdhash = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 100000)
    return salt.hex() + ":" + pwdhash.hex()

def verify_password(password: str, hashed_password: str) -> bool:
    """Verifies a password against its PBKDF2 hash."""
    try:
        salt_hex, hash_hex = hashed_password.split(":")
        salt = bytes.fromhex(salt_hex)
        pwdhash = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 100000)
        return pwdhash.hex() == hash_hex
    except Exception:
        return False

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Generates a signed HMAC access token (simulating JWT behavior)."""
    to_encode = data.copy()
    if expires_delta:
        expire = (datetime.utcnow() + expires_delta).timestamp()
    else:
        expire = (datetime.utcnow() + timedelta(minutes=60)).timestamp()
    
    payload = {
        "sub": to_encode.get("sub"),
        "exp": expire
    }
    payload_bytes = json.dumps(payload).encode('utf-8')
    payload_b64 = base64.urlsafe_b64encode(payload_bytes).decode('utf-8')
    
    sig = hmac.new(JWT_SECRET_KEY.encode('utf-8'), payload_bytes, hashlib.sha256).digest()
    sig_b64 = base64.urlsafe_b64encode(sig).decode('utf-8')
    return f"{payload_b64}.{sig_b64}"

def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    """Decodes and verifies the signed HMAC access token."""
    try:
        parts = token.split(".")
        if len(parts) != 2:
            return None
        payload_b64, sig_b64 = parts
        payload_bytes = base64.urlsafe_b64decode(payload_b64.encode('utf-8'))
        
        # Verify signature
        expected_sig = hmac.new(JWT_SECRET_KEY.encode('utf-8'), payload_bytes, hashlib.sha256).digest()
        expected_sig_b64 = base64.urlsafe_b64encode(expected_sig).decode('utf-8')
        
        if not hmac.compare_digest(sig_b64, expected_sig_b64):
            return None
            
        payload = json.loads(payload_bytes.decode('utf-8'))
        # Check expiration
        if datetime.utcnow().timestamp() > payload.get("exp", 0):
            return None
            
        return payload
    except Exception:
        return None
