from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ClerkTokenClaims(BaseModel):
    sub: str = Field(min_length=1, max_length=255)
    iss: str = Field(min_length=1)
    azp: str | None = None
    exp: int
    email: str | None = None
    email_verified: bool | None = None
    first_name: str | None = None
    last_name: str | None = None
    image_url: str | None = None


class AuthenticatedUserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    clerk_user_id: str
    email: str
    first_name: str | None = None
    last_name: str | None = None
    image_url: str | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
