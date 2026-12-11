"""Role-based access control (RBAC) permission service."""

from typing import Any

from app.core.security import RiskLevel, UserRole
from app.tools.base import BaseTool


class PermissionService:
    """Evaluates whether an actor role may invoke a registered tool or decide approvals."""

    APPROVAL_DECISION_ROLES: frozenset[UserRole] = frozenset(
        {UserRole.APPROVER, UserRole.ADMIN}
    )

    def is_allowed(self, role: UserRole, tool: BaseTool[Any, Any]) -> bool:
        """Return True if role is explicitly authorized for the tool and its risk tier."""
        if role == UserRole.VIEWER and tool.risk_level != RiskLevel.READ:
            return False
        return role in tool.allowed_roles

    def can_decide_approval(self, role: UserRole) -> bool:
        """Return True if role is authorized to approve or reject sensitive actions."""
        return role in self.APPROVAL_DECISION_ROLES
