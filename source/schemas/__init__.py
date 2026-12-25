"""Pydantic request/response schemas."""

from .auth import PasswordChange, Token, UserCreate, UserResponse, UserUpdate
from .destination import (
    ChargerCreate,
    ChargerResponse,
    DepotCreate,
    DepotResponse,
    DepotUpdate,
    DestinationSuggestion,
    StopCoordinates,
    StopCreate,
    StopOrder,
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
from .oauth import ConnectedApplication, ConsentDecision, ConsentInfo, ConsentRedirect
from .organization import (
    InvitationRotate,
    MemberResponse,
    MemberUpdate,
    OrganizationCreate,
    OrganizationResponse,
    OrganizationSettings,
    OrganizationSettingsUpdate,
)
from .truck import Truck, TruckCreate

__all__ = [
    "ChargerCreate",
    "ChargerResponse",
    "ConnectedApplication",
    "ConsentDecision",
    "ConsentInfo",
    "ConsentRedirect",
    "DepotCreate",
    "DepotResponse",
    "DepotUpdate",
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
    "OrganizationSettings",
    "OrganizationSettingsUpdate",
    "PasswordChange",
    "StopCoordinates",
    "StopCreate",
    "StopOrder",
    "StopResponse",
    "Token",
    "TripCreate",
    "TripResponse",
    "TripRouteResponse",
    "Truck",
    "TruckCreate",
    "UserCreate",
    "UserResponse",
    "UserUpdate",
]
