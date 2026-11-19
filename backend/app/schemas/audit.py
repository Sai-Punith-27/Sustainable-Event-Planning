from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict


class AuditLogResponse(BaseModel):
    id: int
    institution_id: int
    actor_user_id: Optional[int] = None
    target_user_id: Optional[int] = None
    target_email: Optional[str] = None
    action: str
    details_json: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
