import hmac
import hashlib

def verify_signature(raw_body: bytes, signature_header: str | None, api_key: str) -> bool:
    if not signature_header or not api_key:
        return False
    
    parts = signature_header.split("=", 1)
    if len(parts) != 2 or parts[0] != "sha256":
        return False
    
    provided_signature = parts[1].strip()
    expected_signature = hmac.new(
        api_key.encode("utf-8"),
        raw_body,
        hashlib.sha256
    ).hexdigest()

    return hmac.compare_digest(provided_signature, expected_signature)
