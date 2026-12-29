"""Employee / HR endpoints."""
from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import require_permission
from app.common.crud import soft_delete_row
from app.common.list_query import ListParams
from app.core.database import get_session
from app.core.exceptions import NotFoundError
from app.core.uploads import discard, file_response, store_document, store_image
from app.modules.branches import service as branches
from app.modules.employees import service
from app.modules.employees.models import Employee, EmployeeDocument
from app.modules.employees.schemas import (
    DocumentOut,
    EmployeeCreate,
    EmployeeDetail,
    EmployeeListRow,
    EmployeeUpdate,
    PagedEmployees,
    PhotoOut,
    SetActiveIn,
)
from app.rbac.models import User

router = APIRouter(prefix="/employees", tags=["employees"])

CAN_READ = require_permission("employee:read")
CAN_CREATE = require_permission("employee:create")
CAN_UPDATE = require_permission("employee:update")
CAN_DELETE = require_permission("employee:delete")


@router.get("", response_model=PagedEmployees)
async def list_employees(
    search: str | None = None,
    sort_by: str | None = None,
    sort_dir: str = Query("asc", pattern="^(asc|desc)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    active: bool = Query(True, description="Active Employees toggle"),
    f_name: str | None = None,
    f_code: str | None = None,
    f_mobile: str | None = None,
    f_branch: str | None = None,
    f_designation: str | None = None,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    params = ListParams(
        search=search, sort_by=sort_by, sort_dir=sort_dir, page=page, page_size=page_size
    )
    filters = {
        "name": f_name,
        "code": f_code,
        "mobile": f_mobile,
        "branch": f_branch,
        "designation": f_designation,
    }
    filters = {k: v for k, v in filters.items() if v}
    result = await service.list_employees(
        session, params, active_only=active, filters=filters
    )
    return PagedEmployees(
        items=[EmployeeListRow.model_validate(e) for e in result.items],
        total=result.total,
        page=result.page,
        page_size=result.page_size,
    )


@router.get("/options")
async def employee_options(
    here: bool = Query(False, description="Only those who work in the branch of this request"),
    session: AsyncSession = Depends(get_session), _: User = Depends(CAN_READ)
):
    """Lightweight list: everybody ('Reports To', the filter of a report), or who can be named on a new record (``here``)."""
    if here:
        return [{"id": e.id, "name": e.name, "code": e.code} for e in await service.options(session, await branches.seen(session))]
    rows = (
        await session.execute(
            select(Employee.id, Employee.name, Employee.code)
            .where(Employee.is_deleted.is_(False), Employee.is_active.is_(True))
            .order_by(Employee.name, Employee.id)
        )
    ).all()
    return [{"id": r.id, "name": r.name, "code": r.code} for r in rows]


@router.get("/{employee_id}", response_model=EmployeeDetail)
async def get_employee(
    employee_id: int,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_READ),
):
    emp = await service.get_employee(session, employee_id)
    perms = user.effective_permission_codes
    superuser = "*" in perms
    return service.to_detail(
        emp,
        await service.branch_ids(session, emp.id),
        include_bank=superuser or "employee.bank:read" in perms,
        include_salary=superuser or "employee.salary:read" in perms,
    )


@router.post("", response_model=EmployeeDetail, status_code=201)
async def create_employee(
    body: EmployeeCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_CREATE),
):
    emp = await service.create_employee(session, body, user)
    return service.to_detail(emp, await service.branch_ids(session, emp.id), include_bank=True, include_salary=True)


@router.put("/{employee_id}", response_model=EmployeeDetail)
async def update_employee(
    employee_id: int,
    body: EmployeeUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_UPDATE),
):
    emp = await service.update_employee(session, employee_id, body, user)
    perms = user.effective_permission_codes
    superuser = "*" in perms
    return service.to_detail(
        emp,
        await service.branch_ids(session, emp.id),
        include_bank=superuser or "employee.bank:read" in perms,
        include_salary=superuser or "employee.salary:read" in perms,
    )


@router.patch("/{employee_id}/active", response_model=EmployeeListRow)
async def set_active(
    employee_id: int,
    body: SetActiveIn,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_UPDATE),
):
    emp = await service.set_active(session, employee_id, body.is_active, user.id)
    return EmployeeListRow.model_validate(emp)


@router.delete("/{employee_id}", status_code=204)
async def delete_employee(
    employee_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_DELETE),
):
    await service.get_employee(session, employee_id)
    await soft_delete_row(session, Employee, employee_id)


@router.post("/{employee_id}/photo", response_model=PhotoOut)
async def upload_photo(
    employee_id: int,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_UPDATE),
):
    """Image only (JPEG/PNG/WebP), validated and re-encoded; stored privately."""
    emp = await service.get_employee(session, employee_id)
    key = await store_image(file, "employee_photos", emp.id)
    emp.photo_path = key
    emp.updated_by = user.id
    try:
        await session.commit()
    except Exception:
        discard(key)
        raise
    return PhotoOut(photo_path=service.photo_url(emp))


@router.get("/{employee_id}/photo")
async def get_photo(
    employee_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    """The employee's photo (authenticated; never a public URL)."""
    emp = await service.get_employee(session, employee_id)
    return file_response(emp.photo_path, download_name=f"{emp.code}-photo", attachment=False)


async def _document(session: AsyncSession, employee_id: int, doc_id: int) -> EmployeeDocument:
    doc = (
        await session.execute(
            select(EmployeeDocument).where(
                EmployeeDocument.id == doc_id,
                EmployeeDocument.employee_id == employee_id,
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        raise NotFoundError("Document not found")
    return doc


@router.get("/{employee_id}/documents", response_model=list[DocumentOut])
async def list_documents(
    employee_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    await service.get_employee(session, employee_id)
    rows = (
        await session.execute(
            select(EmployeeDocument)
            .where(EmployeeDocument.employee_id == employee_id)
            .order_by(EmployeeDocument.created_at.desc())
        )
    ).scalars().all()
    return [service.document_out(d) for d in rows]


@router.get("/{employee_id}/documents/{doc_id}/file")
async def get_document_file(
    employee_id: int,
    doc_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_READ),
):
    """Download a document (authenticated; always served as an attachment)."""
    await service.get_employee(session, employee_id)
    doc = await _document(session, employee_id, doc_id)
    return file_response(doc.file_path, download_name=doc.title or "document", attachment=True)


@router.post("/{employee_id}/documents", response_model=DocumentOut, status_code=201)
async def upload_document(
    employee_id: int,
    title: str = Form(""),
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(CAN_UPDATE),
):
    """PDF or image (JPEG/PNG/WebP), validated by content; stored privately."""
    emp = await service.get_employee(session, employee_id)
    key = await store_document(file, "employee_documents", emp.id)
    # The client's filename is only a display fallback — never used for storage.
    fallback = (file.filename or "Document").replace("\\", "/").rsplit("/", 1)[-1]
    doc = EmployeeDocument(
        employee_id=emp.id, title=(title.strip() or fallback)[:120], file_path=key
    )
    session.add(doc)
    try:
        await session.commit()
    except Exception:
        discard(key)
        raise
    await session.refresh(doc)
    return service.document_out(doc)


@router.delete("/{employee_id}/documents/{doc_id}", status_code=204)
async def delete_document(
    employee_id: int,
    doc_id: int,
    session: AsyncSession = Depends(get_session),
    _: User = Depends(CAN_UPDATE),
):
    doc = (
        await session.execute(
            select(EmployeeDocument).where(
                EmployeeDocument.id == doc_id,
                EmployeeDocument.employee_id == employee_id,
            )
        )
    ).scalar_one_or_none()
    if doc is not None:
        await session.delete(doc)
        await session.commit()
