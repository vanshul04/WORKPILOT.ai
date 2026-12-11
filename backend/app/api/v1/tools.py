"""Registered workspace tools discovery endpoint."""

from fastapi import APIRouter, Depends

from app.api.deps import AuthenticatedUser, get_current_user, get_tool_registry
from app.api.schemas import ToolMetadataSchema, ToolsListResponse
from app.tools.registry import ToolRegistry

router = APIRouter(prefix="/tools", tags=["tools"])


@router.get("", response_model=ToolsListResponse)
def list_tools(
    _user: AuthenticatedUser = Depends(get_current_user),
    registry: ToolRegistry = Depends(get_tool_registry),
) -> ToolsListResponse:
    """List all explicitly registered tools, risk tiers, RBAC roles, and JSON schemas."""
    return ToolsListResponse(
        items=[ToolMetadataSchema(**meta) for meta in registry.list_metadata()]
    )
