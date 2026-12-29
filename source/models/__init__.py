"""ORM models.

Importing this package registers every table on `Base.metadata`, which is what
Alembic autogeneration and `Base.metadata.create_all` rely on.
"""

from .alert import Alert, AlertOccurrence
from .destination import AddressCache, Charger, Depot, Trip, TripStop
from .device import Device, DeviceAssignment
from .geofence import Geofence, GeofenceEvent, GeofenceState, GeofenceTruck
from .ingestion import IngestedPoint, RejectedIngestPoint
from .oauth import OAuthClient, OAuthCode, OAuthGrant, OAuthToken
from .organization import Organization
from .truck import TrackingPoint, Truck
from .user import User

__all__ = [
    "AddressCache",
    "Alert",
    "AlertOccurrence",
    "Charger",
    "Depot",
    "Device",
    "DeviceAssignment",
    "Geofence",
    "GeofenceEvent",
    "GeofenceState",
    "GeofenceTruck",
    "IngestedPoint",
    "OAuthClient",
    "OAuthCode",
    "OAuthGrant",
    "OAuthToken",
    "Organization",
    "RejectedIngestPoint",
    "TrackingPoint",
    "Trip",
    "TripStop",
    "Truck",
    "User",
]
