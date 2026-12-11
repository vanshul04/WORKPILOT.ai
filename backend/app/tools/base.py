"""Base tool definition contracts with strict Pydantic validation."""

from abc import ABC, abstractmethod
from typing import Generic, TypeVar

from pydantic import BaseModel, ConfigDict

from app.core.security import RiskLevel, UserRole


class StrictToolInput(BaseModel):
    """Base input schema for all tools; forbids unexpected parameters."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ToolOutput(BaseModel):
    """Base output schema for tool execution results."""

    model_config = ConfigDict(extra="ignore")


InputT = TypeVar("InputT", bound=StrictToolInput)
OutputT = TypeVar("OutputT", bound=ToolOutput)


class BaseTool(ABC, Generic[InputT, OutputT]):
    """Abstract contract for every explicitly registered workspace tool."""

    name: str
    provider: str
    description: str
    risk_level: RiskLevel
    allowed_roles: frozenset[UserRole]
    input_schema: type[InputT]
    output_schema: type[OutputT]

    @property
    def requires_approval(self) -> bool:
        """Whether backend policy mandates human approval prior to execution."""
        return self.risk_level == RiskLevel.WRITE_SENSITIVE

    @abstractmethod
    def execute(self, args: InputT) -> OutputT:
        """Execute the tool using validated input arguments."""
