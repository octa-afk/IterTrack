from datetime import datetime

from pydantic import BaseModel, ConfigDict, StrictBool


class ConsentInfo(BaseModel):
    """Lo que la pantalla de permiso muestra antes de aceptar."""

    client_name: str
    redirect_host: str
    username: str
    full_name: str
    organization: str


class ConsentDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    solicitud: str
    aprobar: StrictBool


class ConsentRedirect(BaseModel):
    redirect_to: str


class ConnectedApplication(BaseModel):
    id: int
    client_name: str
    connected_at: datetime
    last_used_at: datetime | None
