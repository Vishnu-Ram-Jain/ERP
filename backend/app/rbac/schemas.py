from pydantic import BaseModel, ConfigDict, Field


class PermissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    module: str
    description: str


class RoleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    is_superuser: bool


class UserOut(BaseModel):
    id: int
    username: str
    full_name: str
    is_active: bool
    role: RoleOut
    employee_id: int | None
    permissions: list[str]


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=6, max_length=128)
    full_name: str = ""
    role_id: int
    employee_id: int | None = None
    permission_codes: list[str] = []


class UserUpdate(BaseModel):
    full_name: str | None = None
    is_active: bool | None = None
    role_id: int | None = None
    employee_id: int | None = None
    permission_codes: list[str] | None = None
    password: str | None = Field(default=None, min_length=6, max_length=128)
