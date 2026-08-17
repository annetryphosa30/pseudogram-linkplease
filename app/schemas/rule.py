from pydantic import BaseModel, Field

class RuleCreate(BaseModel):
    keyword: str = Field(..., min_length=1, description="Keyword to match in comments")
    dm_message: str = Field(..., min_length=1, description="DM message to send when keyword is matched")

class RuleResponse(BaseModel):
    rule_id: str
    keyword: str
    dm_message: str

    model_config = {
        "from_attributes": True
    }
