from typing import Optional, Any, Dict
from pydantic import BaseModel, Field

class CommentAuthor(BaseModel):
    user_id: str
    username: Optional[str] = None

class CommentData(BaseModel):
    comment_id: str
    post_id: Optional[str] = None
    text: Optional[str] = None
    created_at: Optional[str] = None
    author: Optional[CommentAuthor] = Field(default=None, alias="from")

    model_config = {
        "populate_by_name": True
    }

class WebhookEvent(BaseModel):
    event_id: str
    event_type: str
    sent_at: Optional[str] = None
    data: Dict[str, Any] = {}
