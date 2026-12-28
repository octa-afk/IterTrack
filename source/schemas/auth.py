import re

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


def _check_password_strength(value: str) -> str:
    if not re.search(r"[A-Za-z]", value):
        raise ValueError("La contraseña debe contener al menos una letra")
    if not re.search(r"\d", value):
        raise ValueError("La contraseña debe contener al menos un número")
    return value


class UserCreate(BaseModel):
    # Topes de longitud: el registro es público y sin ellos acepta cuerpos
    # arbitrariamente grandes. 150 coincide con el recorte que hace el login.
    username: str = Field(..., min_length=1, max_length=150)
    email: EmailStr
    full_name: str = Field(..., min_length=1, max_length=200)
    password: str = Field(..., min_length=12, max_length=128, description="Entre 12 y 128 caracteres")
    invitation_code: str | None = Field(default=None, max_length=64)

    @field_validator("password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        return _check_password_strength(v)


class UserResponse(BaseModel):
    id: int
    username: str
    # str y no EmailStr: la validación corresponde a la entrada (UserCreate); el dato guardado puede tener dominios reservados como .local.
    email: str
    full_name: str
    disabled: bool
    role: str
    organization_id: int

    model_config = {"from_attributes": True}


class UserUpdate(BaseModel):
    """Cambios del propio perfil: sólo viaja lo que cambia.

    `username` no se edita porque el JWT lo lleva en `sub`, y `role` tampoco:
    `extra="forbid"` rechaza cualquier otro campo en vez de ignorarlo.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    full_name: str | None = Field(default=None, min_length=1, max_length=200)
    email: EmailStr | None = None

    @field_validator("full_name", "email")
    @classmethod
    def reject_null(cls, v: str | None) -> str:
        # Omitir un campo lo deja como está; mandar `null` es un error.
        if v is None:
            raise ValueError("El campo no puede ser nulo")
        return v


class PasswordChange(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=12, max_length=128)

    @field_validator("new_password")
    @classmethod
    def validate_password_strength(cls, v: str) -> str:
        return _check_password_strength(v)


class Token(BaseModel):
    access_token: str
    token_type: str


class GoogleLinkRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)


class GoogleLinkResponse(BaseModel):
    url: str


class GoogleStatus(BaseModel):
    linked: bool
    email: str | None
