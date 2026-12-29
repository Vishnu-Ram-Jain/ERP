"""Auth request/response schemas."""
import datetime as dt

from pydantic import BaseModel, Field


class UserPublic(BaseModel):
    id: int
    username: str
    full_name: str
    role: str
    is_superuser: bool
    permissions: list[str]
    setup: str = ""                      # "password" or "second_step": to be done before anything else opens


class TokenResponse(BaseModel):
    """After the password: a login, or (``second_step``) the ticket for the code."""
    access_token: str = ""
    token_type: str = "bearer"
    user: UserPublic | None = None
    second_step: bool = False
    ticket: str = ""


class SecondStepIn(BaseModel):
    ticket: str = Field(max_length=2000)
    code: str = Field(min_length=6, max_length=30)
    recovery: bool = False


class AccessTokenResponse(BaseModel):
    access_token: str
    user_id: int                         # somebody else may have logged in on this computer in the meantime
    token_type: str = "bearer"


class LoginRow(BaseModel):
    id: int
    device: str
    address: str
    since: dt.datetime
    last_used: dt.datetime
    until: dt.datetime
    this_one: bool


class MyLogin(BaseModel):
    second_step: bool
    compulsory: bool
    since: dt.datetime | None
    recovery_left: int
    shortest_password: int
    logins: list[LoginRow]


class ProofIn(BaseModel):
    password: str = Field(max_length=128)
    code: str = Field(default="", max_length=30)


class PasswordIn(ProofIn):
    new_password: str = Field(max_length=128)


class SetupOut(BaseModel):
    secret: str
    address: str
    setup: str


class ConfirmIn(BaseModel):
    setup: str = Field(max_length=4000)
    code: str = Field(min_length=6, max_length=10)


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=30)


class RecoveryCodes(BaseModel):
    codes: list[str]


# ------------------------------------------------------------------ for the person who manages logins
class PersonLogin(BaseModel):
    user_id: int
    username: str
    full_name: str
    second_step: bool
    compulsory: bool
    open_logins: int
    last_used: dt.datetime | None
    wrong_today: int
    waiting: bool
    alert: bool


class UnknownNames(BaseModel):
    address: str
    tries: int
    last: dt.datetime


class LoginOverview(BaseModel):
    people: list[PersonLogin]
    unknown: list[UnknownNames]
    alerts: list[str]


class ResetIn(BaseModel):
    password: str = Field(max_length=128)
    code: str = Field(default="", max_length=30)
