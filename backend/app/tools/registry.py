"""Explicit tool registry preventing arbitrary code or unregistered tool execution."""

from typing import Any

from app.tools.base import BaseTool


class ToolNotFoundError(LookupError):
    """Raised when an agent or caller requests an unregistered tool."""


class ToolRegistry:
    """Central catalog of approved workspace tools."""

    def __init__(self) -> None:
        self._tools: dict[str, BaseTool[Any, Any]] = {}

    def register(self, tool: BaseTool[Any, Any]) -> None:
        """Register a tool by its unique dotted name (e.g., 'gmail.send_message')."""
        if tool.name in self._tools:
            raise ValueError(f"Duplicate tool registration: {tool.name}")
        self._tools[tool.name] = tool

    def get(self, tool_name: str) -> BaseTool[Any, Any]:
        """Look up a registered tool or raise ToolNotFoundError."""
        if tool_name not in self._tools:
            raise ToolNotFoundError(f"Tool '{tool_name}' is not registered.")
        return self._tools[tool_name]

    def list_metadata(self) -> list[dict[str, Any]]:
        """Return serializable metadata and JSON schemas for API discovery."""
        return [
            {
                "name": tool.name,
                "provider": tool.provider,
                "description": tool.description,
                "risk_level": tool.risk_level.value,
                "requires_approval": tool.requires_approval,
                "allowed_roles": sorted(role.value for role in tool.allowed_roles),
                "input_schema": tool.input_schema.model_json_schema(),
            }
            for tool in self._tools.values()
        ]

    def list_tools(self) -> list[BaseTool[Any, Any]]:
        """Return registered BaseTool instances."""
        return list(self._tools.values())
