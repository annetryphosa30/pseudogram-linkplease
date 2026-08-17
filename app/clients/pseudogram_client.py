import logging
from typing import Dict, Any, Optional
import httpx
from app.config import settings
from app.utils.logger import logger

class PseudoGramAPIError(Exception):
    def __init__(self, status_code: int, detail: str, retry_after: Optional[int] = None):
        self.status_code = status_code
        self.detail = detail
        self.retry_after = retry_after
        super().__init__(f"PseudoGram API Error HTTP {status_code}: {detail}")

class PseudoGramClient:
    def __init__(self, base_url: str = settings.PSEUDOGRAM_BASE_URL, api_key: str = settings.PSEUDOGRAM_API_KEY):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def _get_headers(self, idempotency_key: Optional[str] = None) -> Dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "X-API-Key": self.api_key
        }
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return headers

    async def send_dm(
        self,
        recipient_user_id: str,
        message: str,
        comment_id: str,
        idempotency_key: str
    ) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/dm/send"
        headers = self._get_headers(idempotency_key=idempotency_key)
        payload = {
            "recipient_user_id": recipient_user_id,
            "message": message,
            "comment_id": comment_id
        }

        async with httpx.AsyncClient(timeout=10.0) as client:
            try:
                response = await client.post(url, json=payload, headers=headers)
            except httpx.RequestError as exc:
                logger.log("error", f"Network error sending DM: {str(exc)}", comment_id=comment_id)
                raise PseudoGramAPIError(500, f"Network error: {str(exc)}")

            if response.status_code == 202:
                data = response.json()
                logger.log("info", "DM request accepted by mock API", comment_id=comment_id, dm_id=data.get("dm_id"))
                return data
            elif response.status_code == 429:
                retry_after_str = response.headers.get("Retry-After")
                retry_after = int(retry_after_str) if retry_after_str and retry_after_str.isdigit() else 60
                logger.log("warning", f"Rate limited by external DM API (429). Retry after {retry_after}s", comment_id=comment_id)
                raise PseudoGramAPIError(429, "Rate limited by external API", retry_after=retry_after)
            elif response.status_code == 500:
                logger.log("warning", "External DM API returned 500 Internal Error", comment_id=comment_id)
                raise PseudoGramAPIError(500, "Internal API error")
            elif response.status_code == 400:
                error_detail = response.text
                logger.log("error", f"External DM API returned 400 Unrecoverable Error: {error_detail}", comment_id=comment_id)
                raise PseudoGramAPIError(400, f"Invalid request: {error_detail}")
            else:
                logger.log("error", f"Unexpected HTTP status {response.status_code} from DM API", comment_id=comment_id)
                raise PseudoGramAPIError(response.status_code, f"Unexpected error: {response.text}")

    async def get_dm_status(self, dm_id: str) -> Dict[str, Any]:
        url = f"{self.base_url}/v1/dm/{dm_id}"
        headers = self._get_headers()

        async with httpx.AsyncClient(timeout=10.0) as client:
            try:
                response = await client.get(url, headers=headers)
                response.raise_for_status()
                return response.json()
            except Exception as exc:
                logger.log("error", f"Failed to get DM status for {dm_id}: {str(exc)}", dm_id=dm_id)
                raise PseudoGramAPIError(500, f"Failed to get status: {str(exc)}")
