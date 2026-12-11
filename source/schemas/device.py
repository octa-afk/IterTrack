import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, model_validator

# ASCII y fullmatch: \d acepta dígitos Unicode y $ tolera un \n final.
IMEI_RE = re.compile(r"[0-9]{15}")


class DeviceCreate(BaseModel):
    identifier: str = Field(..., min_length=1, max_length=64)
    truck_id: int
    protocol: Literal["http", "teltonika"] = "http"

    model_config = {"str_strip_whitespace": True}

    @model_validator(mode="after")
    def _teltonika_needs_imei(self) -> "DeviceCreate":
        if self.protocol == "teltonika" and not IMEI_RE.fullmatch(self.identifier):
            raise ValueError("El identificador de un equipo Teltonika es un IMEI de 15 dígitos")
        return self


class DeviceReassign(BaseModel):
    truck_id: int


class DeviceAssignmentInfo(BaseModel):
    truck_id: int
    valid_from: datetime


class DeviceResponse(BaseModel):
    id: int
    identifier: str
    active: bool
    protocol: str = "http"
    organization_id: int | None = None
    assignment: DeviceAssignmentInfo | None


class DeviceProvisioned(DeviceResponse):
    """A device plus its plaintext token, returned only on creation and rotation."""

    token: str
