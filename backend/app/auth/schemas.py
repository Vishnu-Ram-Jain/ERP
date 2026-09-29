"""Auth request/response schemas."""
from pydantic import BaseModel


class UserPublic(BaseModel):
    id: int
    username: str
    full_name: str
    role: str
    is_superuser: bool
    permissions: list[str]


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserPublic


class RefreshRequest(BaseModel):
    refresh_token: str


class AccessTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
