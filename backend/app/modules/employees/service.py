"""Employee business logic."""
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.audit.service import record_audit
from app.common.list_query import ListParams, apply_list_query, paginate
from app.core.config import settings
from app.core.exceptions import NotFoundError, ValidationError
from app.core.uploads import has_file
from app.modules.branches.models import Branch
from app.modules.employees.code_gen import build_employee_code, next_employee_sequence
from app.modules.employees.models import (
    Employee,
    EmployeeBank,
    EmployeeDocument,
    EmployeeSalary,
)
from app.modules.employees.schemas import (
    BankOut,
    DocumentOut,
    EmployeeCreate,
    EmployeeDetail,
    EmployeeUpdate,
)
from app.modules.lookups.models import LookupItem

# Personal/company/residential fields copied straight from the payload.
_SCALAR_FIELDS = [
    "name", "father_husband_name", "gender", "dob", "contact_number",
    "alt_mobile", "email", "secondary_email", "blood_group_id",
    "emergency_contact", "is_department_head", "reports_to_id", "branch_id",
    "default_branch_id", "department_id", "designation_id", "work_shift_id",
    "pf_uan_no", "esi_ref_no", "doj", "address1", "address2", "pincode",
    "country", "state", "district", "latitude", "longitude", "digipin",
    "is_travel_trackable",
]


async def _ensure_branch(session: AsyncSession, branch_id: int) -> None:
    exists = (
        await session.execute(select(Branch.id).where(Branch.id == branch_id))
    ).scalar_one_or_none()
    if exists is None:
        raise ValidationError(f"Branch {branch_id} does not exist")


async def list_employees(
    session: AsyncSession,
    params: ListParams,
    *,
    active_only: bool = True,
    filters: dict[str, str] | None = None,
):
    branch_alias = aliased(Branch)
    desig_alias = aliased(LookupItem)

    stmt = (
        select(Employee)
        .outerjoin(branch_alias, Employee.branch_id == branch_alias.id)
        .outerjoin(desig_alias, Employee.designation_id == desig_alias.id)
        .where(Employee.is_deleted.is_(False))
    )
    if active_only:
        stmt = stmt.where(Employee.is_active.is_(True))

    columns = {
        "name": Employee.name,
        "code": Employee.code,
        "mobile": Employee.contact_number,
        "contact_number": Employee.contact_number,
        "address": Employee.address1,
        "branch": branch_alias.name,
        "designation": desig_alias.label,
        "doj": Employee.doj,
    }
    stmt = apply_list_query(
        stmt,
        columns,
        params,
        search_fields=["name", "code", "contact_number", "address"],
        filters=filters,
        model=Employee,
        default_sort=Employee.name.asc(),
    )
    return await paginate(session, stmt, params.page, params.page_size)


def photo_url(emp: Employee) -> str:
    """Authenticated API URL of the photo ('' if none). The storage key itself is
    never exposed; the ?v= part changes with each upload so browsers refetch."""
    if not has_file(emp.photo_path):
        return ""
    version = emp.photo_path.rsplit("/", 1)[-1].split(".", 1)[0][:12]
    return f"{settings.api_prefix}/employees/{emp.id}/photo?v={version}"


def document_out(doc: EmployeeDocument) -> DocumentOut:
    """``file_path`` carries the authenticated download URL, not a storage path."""
    return DocumentOut(
        id=doc.id, title=doc.title, created_at=doc.created_at,
        file_path=f"{settings.api_prefix}/employees/{doc.employee_id}/documents/{doc.id}/file",
    )


async def get_employee(session: AsyncSession, employee_id: int) -> Employee:
    emp = (
        await session.execute(
            select(Employee).where(
                Employee.id == employee_id, Employee.is_deleted.is_(False)
            )
        )
    ).scalar_one_or_none()
    if emp is None:
        raise NotFoundError("Employee not found")
    return emp


async def create_employee(
    session: AsyncSession, data: EmployeeCreate, actor_user_id: int
) -> Employee:
    await _ensure_branch(session, data.branch_id)
    await _ensure_branch(session, data.default_branch_id)
    if data.doj is None:
        raise ValidationError("Date of joining is required")

    seq = await next_employee_sequence(session)
    code = build_employee_code(data.doj, seq)

    emp = Employee(
        code=code,
        emp_seq=seq,
        created_by=actor_user_id,
        updated_by=actor_user_id,
        **{f: getattr(data, f) for f in _SCALAR_FIELDS},
    )
    session.add(emp)
    await session.flush()

    if data.bank:
        session.add(
            EmployeeBank(
                employee_id=emp.id,
                bank_id=data.bank.bank_id,
                account_number=data.bank.account_number,
                ifsc_code=data.bank.ifsc_code,
            )
        )
    if data.salary and data.salary.salary is not None:
        session.add(
            EmployeeSalary(
                employee_id=emp.id,
                salary=data.salary.salary,
                created_by=actor_user_id,
                updated_by=actor_user_id,
            )
        )

    await record_audit(
        session, actor_user_id=actor_user_id, action="create",
        entity_type="employee", entity_id=emp.id,
        after={"code": code, "name": emp.name},
    )
    await session.commit()
    return await get_employee(session, emp.id)


async def update_employee(
    session: AsyncSession, employee_id: int, data: EmployeeUpdate, actor_user_id: int
) -> Employee:
    emp = await get_employee(session, employee_id)
    await _ensure_branch(session, data.branch_id)
    await _ensure_branch(session, data.default_branch_id)
    if data.reports_to_id == emp.id:
        raise ValidationError("An employee cannot report to themselves")

    for f in _SCALAR_FIELDS:
        setattr(emp, f, getattr(data, f))
    emp.updated_by = actor_user_id

    # Bank (1:1 upsert)
    if data.bank is not None:
        bank = (
            await session.execute(
                select(EmployeeBank).where(EmployeeBank.employee_id == emp.id)
            )
        ).scalar_one_or_none()
        if bank is None:
            bank = EmployeeBank(employee_id=emp.id)
            session.add(bank)
        bank.bank_id = data.bank.bank_id
        bank.account_number = data.bank.account_number
        bank.ifsc_code = data.bank.ifsc_code

    # Salary (1:1 upsert)
    if data.salary is not None and data.salary.salary is not None:
        sal = (
            await session.execute(
                select(EmployeeSalary).where(EmployeeSalary.employee_id == emp.id)
            )
        ).scalar_one_or_none()
        if sal is None:
            sal = EmployeeSalary(employee_id=emp.id, created_by=actor_user_id)
            session.add(sal)
        sal.salary = data.salary.salary
        sal.updated_by = actor_user_id

    await record_audit(
        session, actor_user_id=actor_user_id, action="update",
        entity_type="employee", entity_id=emp.id,
    )
    await session.commit()
    return await get_employee(session, emp.id)


async def set_active(
    session: AsyncSession, employee_id: int, is_active: bool, actor_user_id: int
) -> Employee:
    emp = await get_employee(session, employee_id)
    emp.is_active = is_active
    emp.updated_by = actor_user_id
    await record_audit(
        session, actor_user_id=actor_user_id,
        action="activate" if is_active else "deactivate",
        entity_type="employee", entity_id=emp.id,
    )
    await session.commit()
    return await get_employee(session, emp.id)


def to_detail(
    emp: Employee, *, include_bank: bool, include_salary: bool
) -> EmployeeDetail:
    detail = EmployeeDetail(
        id=emp.id,
        code=emp.code,
        name=emp.name,
        father_husband_name=emp.father_husband_name,
        gender=emp.gender,
        dob=emp.dob,
        contact_number=emp.contact_number,
        alt_mobile=emp.alt_mobile,
        email=emp.email,
        secondary_email=emp.secondary_email,
        blood_group=emp.blood_group,
        emergency_contact=emp.emergency_contact,
        is_department_head=emp.is_department_head,
        reports_to=emp.reports_to,
        branch=emp.branch,
        default_branch=emp.default_branch,
        department=emp.department,
        designation=emp.designation,
        work_shift=emp.work_shift,
        pf_uan_no=emp.pf_uan_no,
        esi_ref_no=emp.esi_ref_no,
        doj=emp.doj,
        address1=emp.address1,
        address2=emp.address2,
        pincode=emp.pincode,
        country=emp.country,
        state=emp.state,
        district=emp.district,
        latitude=emp.latitude,
        longitude=emp.longitude,
        digipin=emp.digipin,
        is_travel_trackable=emp.is_travel_trackable,
        is_active=emp.is_active,
        photo_path=photo_url(emp),
    )
    if include_bank and emp.bank:
        detail.bank = BankOut(
            bank=emp.bank.bank,
            account_number=emp.bank.account_number,
            ifsc_code=emp.bank.ifsc_code,
        )
    if include_salary and emp.salary:
        detail.salary = emp.salary.salary if emp.salary.salary is not None else Decimal("0.00")
    return detail
