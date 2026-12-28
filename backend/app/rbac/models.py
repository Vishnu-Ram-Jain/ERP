"""Identity & access: Permission, Role, User.

Model:
  * A Permission is a fine-grained ``resource:action`` code (e.g. ``metal_rate:manage``).
  * A Role bundles permissions. The Admin role is a superuser (implicitly all permissions).
  * A User has exactly one Role, plus optional per-user permission grants
    (``direct_permissions``) so the Admin can tailor exactly what an employee-user
    may access.
"""
from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, Table, false
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.common.models import PKMixin, SoftDeleteMixin, TimestampMixin
from app.core.database import Base

role_permissions = Table(
    "role_permissions",
    Base.metadata,
    Column("role_id", ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "permission_id",
        ForeignKey("permissions.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)

user_permissions = Table(
    "user_permissions",
    Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "permission_id",
        ForeignKey("permissions.id", ondelete="CASCADE"),
        primary_key=True,
    ),
)


class Permission(PKMixin, Base):
    __tablename__ = "permissions"

    code: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    module: Mapped[str] = mapped_column(String(50), nullable=False)
    description: Mapped[str] = mapped_column(String(200), default="")


class Role(PKMixin, TimestampMixin, Base):
    __tablename__ = "roles"

    name: Mapped[str] = mapped_column(String(50), unique=True, nullable=False)
    description: Mapped[str] = mapped_column(String(200), default="")
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    permissions: Mapped[list[Permission]] = relationship(
        secondary=role_permissions, lazy="selectin"
    )


class User(PKMixin, TimestampMixin, SoftDeleteMixin, Base):
    __tablename__ = "users"

    username: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, index=True
    )
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false(), nullable=False)

    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"), nullable=False)
    role: Mapped[Role] = relationship(lazy="selectin")

    # Link to an Employee record (FK constraint added when the Employee module lands).
    employee_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    direct_permissions: Mapped[list[Permission]] = relationship(
        secondary=user_permissions, lazy="selectin"
    )

    @property
    def is_superuser(self) -> bool:
        return bool(self.role and self.role.is_superuser)

    @property
    def effective_permission_codes(self) -> set[str]:
        """All permission codes this user effectively holds.

        Superusers return ``{"*"}`` (wildcard). Everyone else gets the union of
        their role's permissions and their per-user grants.
        """
        if self.is_superuser:
            return {"*"}
        codes: set[str] = set()
        if self.role:
            codes |= {p.code for p in self.role.permissions}
        codes |= {p.code for p in self.direct_permissions}
        return codes
