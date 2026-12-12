from pydantic import BaseModel, ConfigDict, Field


class LookupItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    category: str
    label: str
    value: str
    is_active: bool


class LookupItemCreate(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    value: str = Field(default="", max_length=120)
