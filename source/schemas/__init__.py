"""Pydantic request/response schemas."""

from .auth import PasswordChange, Token, UserCreate, UserResponse, UserUpdate
from .destination import (
    ChargerCreate,
    ChargerResponse,
    DepotCreate,
    DepotResponse,
    DestinationSuggestion,
    StopCoordinates,
    StopCreate,
    StopResponse,
    TripCreate,
    TripResponse,
    TripRouteResponse,
)
from .device import (
    DeviceAssignmentInfo,
    DeviceCreate,
    DeviceProvisioned,
    DeviceReassign,
    DeviceResponse,
)
from .ingestion import DeviceIngestBatch, DeviceIngestPoint
from .organization import (
    InvitationRotate,
    MemberResponse,
    MemberUpdate,
    OrganizationCreate,
    OrganizationResponse,
)
from .truck import Truck

__all__ = [
    "ChargerCreate",
    "ChargerResponse",
    "DepotCreate",
    "DepotResponse",
    "DestinationSuggestion",
    "DeviceAssignmentInfo",
    "DeviceCreate",
    "DeviceIngestBatch",
    "DeviceIngestPoint",
    "DeviceProvisioned",
    "DeviceReassign",
    "DeviceResponse",
    "InvitationRotate",
    "MemberResponse",
    "MemberUpdate",
    "OrganizationCreate",
    "OrganizationResponse",
    "PasswordChange",
    "StopCoordinates",
    "StopCreate",
    "StopResponse",
    "Token",
    "TripCreate",
    "TripResponse",
    "TripRouteResponse",
    "Truck",
    "UserCreate",
    "UserResponse",
    "UserUpdate",
]
