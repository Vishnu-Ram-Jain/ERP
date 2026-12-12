from pydantic import BaseModel, ConfigDict, Field


class ProductTypeRef(BaseModel):
    """Shared {id,label} reference (label = name)."""
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str


class ProductTypeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    description: str
    order_no: int
    is_active: bool
    is_editable: bool


class ProductTypeCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = ""
    order_no: int = 0
    is_active: bool = True
    is_editable: bool = True


class ProductTypeUpdate(ProductTypeCreate):
    pass
