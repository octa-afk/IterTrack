import re

from pydantic import BaseModel, EmailStr, Field, field_validator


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
        if not re.search(r"[A-Za-z]", v):
            raise ValueError("La contraseña debe contener al menos una letra")
        if not re.search(r"\d", v):
            raise ValueError("La contraseña debe contener al menos un número")
        return v



class UserResponse(BaseModel):
    id: int
    username: str
    email: EmailStr
    full_name: str
    disabled: bool
    role: str

    model_config = {"from_attributes": True}


class Token(BaseModel):
    access_token: str
    token_type: str
