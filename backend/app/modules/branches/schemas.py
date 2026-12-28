import datetime as dt
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class BranchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    is_active: bool
    status: str
    is_default: bool = False


class BranchName(BaseModel):
    id: int
    name: str
    status: str


class BranchIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    name: str = Field(min_length=1, max_length=80)
    address_line1: str = Field(default="", max_length=200)
    address_line2: str = Field(default="", max_length=200)
    city: str = Field(default="", max_length=80)
    state_code: str = Field(min_length=2, max_length=2)
    pincode: str = Field(default="", pattern=r"^(\d{6})?$")
    phone: str = Field(default="", max_length=20)
    email: str = Field(default="", max_length=120)
    transit_alert_days: int = Field(default=2, ge=1, le=60)


class StatusIn(BaseModel):
    status: Literal["open", "paused", "closed"]


class BranchEmployee(BaseModel):
    id: int
    name: str
    is_default: bool


class BranchDetail(BranchName):
    code: str
    number_code: str
    address_line1: str
    address_line2: str
    city: str
    state: str
    state_code: str
    pincode: str
    phone: str
    email: str
    transit_alert_days: int
    opened_on: dt.date | None
    closed_on: dt.date | None
    employees: list[BranchEmployee]


class LoginWithoutBranch(BaseModel):
    username: str
    full_name: str
    reason: str


class BranchList(BaseModel):
    items: list[BranchDetail]
    logins_without_branch: list[LoginWithoutBranch]
    tags_left: int
    tags_warning: bool
