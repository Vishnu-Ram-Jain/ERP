import datetime as dt
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


# ---------- nested ----------
class BankIn(BaseModel):
    bank_id: int | None = None
    account_number: str = ""
    ifsc_code: str = ""


class SalaryIn(BaseModel):
    salary: Decimal | None = None


class LookupRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    label: str


class BranchRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class ReportsToRef(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    code: str


# ---------- create / update ----------
class EmployeeBase(BaseModel):
    # Trim input so a value of only spaces never satisfies a mandatory field.
    model_config = ConfigDict(str_strip_whitespace=True)
    # Personal
    name: str = Field(min_length=1, max_length=120)
    father_husband_name: str = ""
    gender: str = ""
    dob: dt.date  # mandatory (employee.md §20)
    contact_number: str = Field(min_length=1, max_length=20)
    alt_mobile: str = ""
    email: str = ""
    secondary_email: str = ""
    blood_group_id: int | None = None
    emergency_contact: str = ""
    is_department_head: bool = False

    # Company
    reports_to_id: int | None = None
    branch_id: int
    default_branch_id: int
    branch_ids: list[int] | None = Field(default=None, max_length=99)   # every branch to work in; None = unchanged
    department_id: int
    designation_id: int
    work_shift_id: int
    pf_uan_no: str = ""
    esi_ref_no: str = ""
    doj: dt.date

    # Residential
    address1: str = Field(min_length=1)
    address2: str = ""
    pincode: str = Field(min_length=1, max_length=10)
    country: str = Field(default="India", min_length=1)
    state: str = Field(min_length=1)
    district: str = Field(min_length=1)
    latitude: str = ""
    longitude: str = ""
    digipin: str = ""
    is_travel_trackable: bool = False


class EmployeeCreate(EmployeeBase):
    bank: BankIn | None = None
    salary: SalaryIn | None = None


class EmployeeUpdate(EmployeeBase):
    bank: BankIn | None = None
    salary: SalaryIn | None = None


# ---------- output ----------
class EmployeeListRow(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    contact_number: str
    branch: BranchRef | None = None
    address1: str
    designation: LookupRef | None = None
    doj: dt.date
    is_active: bool


class BankOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    bank: LookupRef | None = None
    account_number: str
    ifsc_code: str


class EmployeeDetail(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    father_husband_name: str
    gender: str
    dob: dt.date | None
    contact_number: str
    alt_mobile: str
    email: str
    secondary_email: str
    blood_group: LookupRef | None
    emergency_contact: str
    is_department_head: bool

    reports_to: ReportsToRef | None
    branch: BranchRef | None
    default_branch: BranchRef | None
    branch_ids: list[int] = []
    department: LookupRef | None
    designation: LookupRef | None
    work_shift: LookupRef | None
    pf_uan_no: str
    esi_ref_no: str
    doj: dt.date | None

    address1: str
    address2: str
    pincode: str
    country: str
    state: str
    district: str
    latitude: str
    longitude: str
    digipin: str
    is_travel_trackable: bool

    is_active: bool
    photo_path: str

    # Sensitive sections — populated only when the caller has permission.
    bank: BankOut | None = None
    salary: Decimal | None = None


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    file_path: str
    created_at: dt.datetime


class PhotoOut(BaseModel):
    photo_path: str


class PagedEmployees(BaseModel):
    items: list[EmployeeListRow]
    total: int
    page: int
    page_size: int


class SetActiveIn(BaseModel):
    is_active: bool
