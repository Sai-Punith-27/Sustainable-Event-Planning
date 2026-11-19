from datetime import datetime
from typing import Optional
import re
from pydantic import BaseModel, ConfigDict, field_validator


class InstitutionBase(BaseModel):
    name: str
    slug: Optional[str] = None
    domain: Optional[str] = None


class InstitutionCreate(InstitutionBase):
    name: str

    @field_validator("slug", mode="before")
    @classmethod
    def generate_slug_if_missing(cls, v: Optional[str], info) -> Optional[str]:
        if v:
            cleaned = re.sub(r"[^a-z0-9\-]", "", v.lower().strip().replace(" ", "-"))
            return cleaned
        return v


class InstitutionResponse(InstitutionBase):
    id: int
    name: str
    slug: str
    domain: Optional[str]
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
