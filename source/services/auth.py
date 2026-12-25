from datetime import UTC, datetime, timedelta
from functools import lru_cache

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from source import models, schemas
from source.database.config import settings
from source.database.database import get_db
from source.models.user import ROLE_ORG_ADMIN, ROLE_PLATFORM_ADMIN
from source.services.rate_limit import client_ip, limiter

router = APIRouter(prefix="/auth", tags=["auth"])

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")

LOGIN_WINDOW_SECONDS = 60
REGISTER_WINDOW_SECONDS = 3600
REVOKE_SESSIONS_MAX_PER_HOUR = 5


def _too_many_attempts(retry_after: int) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Demasiados intentos. Probá de nuevo en unos minutos.",
        headers={"Retry-After": str(retry_after)},
    )


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return pwd_context.verify(plain_password, hashed_password)


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return hash_password("usuario-inexistente")


def authenticate_user(db: Session, username: str, password: str):
    user = db.query(models.User).filter(models.User.username == username).first()
    # Con un usuario inexistente también se gasta bcrypt: si respondiera antes, el
    # tiempo de respuesta diría qué usuarios existen.
    valid = verify_password(password, user.hashed_password if user else _dummy_hash())
    if not user or not valid:
        return None
    return user


def create_access_token(data: dict, expires_in: timedelta | None = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(UTC) + (
        expires_in or timedelta(minutes=settings.access_token_expire_minutes)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.secret_key, algorithm=settings.jwt_algorithm)


def get_current_user(
    request: Request, token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="No se pudieron validar las credenciales",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[settings.jwt_algorithm])
        username: str | None = payload.get("sub")
        if username is None:
            raise credentials_exception
        # Un token anterior a `token_version` no trae `ver` y vale como versión 0.
        token_version = payload.get("ver", 0)
    except jwt.PyJWTError:
        raise credentials_exception from None
    # Token interno de las herramientas MCP: la lectura se impone acá, para toda la API.
    if payload.get("solo_lectura") and request.method != "GET":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Este acceso es de sólo lectura"
        )
    user = db.query(models.User).filter(models.User.username == username).first()
    if user is None or token_version != user.token_version:
        raise credentials_exception
    if user.disabled:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Usuario deshabilitado")
    return user


def require_org_admin(current_user: models.User = Depends(get_current_user)):
    """Require an administrator of a single organization."""
    if current_user.role != ROLE_ORG_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Se requiere rol de administrador de organización",
        )
    return current_user


def require_platform_admin(current_user: models.User = Depends(get_current_user)):
    """Require IterTrack staff with platform-wide scope."""
    if current_user.role != ROLE_PLATFORM_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Se requiere rol de administrador de plataforma",
        )
    return current_user


def require_org_admin_or_platform(current_user: models.User = Depends(get_current_user)):
    """Allow either administrator scope when the endpoint narrows by organization."""
    if current_user.role not in (ROLE_ORG_ADMIN, ROLE_PLATFORM_ADMIN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Se requiere rol de administrador",
        )
    return current_user


@router.post("/register", response_model=schemas.UserResponse, status_code=status.HTTP_201_CREATED)
def register(user: schemas.UserCreate, request: Request, db: Session = Depends(get_db)):
    ip_key = f"register:{client_ip(request)}"
    retry_after = limiter.retry_after(
        ip_key, settings.register_max_per_hour, REGISTER_WINDOW_SECONDS
    )
    if retry_after:
        raise _too_many_attempts(retry_after)
    limiter.record(ip_key)

    # El código se valida primero: sin uno válido no se revela qué usuarios o
    # emails ya existen.
    if not user.invitation_code:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Debe proporcionar un código de invitación",
        )

    organization = (
        db.query(models.Organization)
        .filter(models.Organization.invitation_code == user.invitation_code)
        .first()
    )
    if organization is None or not organization.invitation_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Código de invitación inválido"
        )

    if db.query(models.User).filter(models.User.username == user.username).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="El usuario ya existe")
    if db.query(models.User).filter(models.User.email == user.email).first():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="El email ya está registrado")

    db_user = models.User(
        username=user.username,
        email=user.email,
        full_name=user.full_name,
        hashed_password=hash_password(user.password),
        organization_id=organization.id,
    )
    db.add(db_user)
    db.commit()
    db.refresh(db_user)
    return db_user


@router.post("/login", response_model=schemas.Token)
def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    # Se chequea antes de bcrypt, así un intento bloqueado no gasta CPU. Sólo
    # cuentan los fallos: la cuenta demo es compartida y no debe trabarse con
    # visitantes normales. No hay límite por usuario solo porque un tercero
    # podría dejar afuera a la víctima.
    ip = client_ip(request)
    ip_key = f"login:ip:{ip}"
    user_key = f"login:user:{ip}:{form_data.username[:150]}"
    retry_after = max(
        limiter.retry_after(ip_key, settings.login_max_failures_per_ip, LOGIN_WINDOW_SECONDS),
        limiter.retry_after(user_key, settings.login_max_failures_per_user, LOGIN_WINDOW_SECONDS),
    )
    if retry_after:
        raise _too_many_attempts(retry_after)

    user = authenticate_user(db, form_data.username, form_data.password)
    if not user:
        limiter.record(ip_key)
        limiter.record(user_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña incorrectos",
            headers={"WWW-Authenticate": "Bearer"},
        )
    limiter.clear(user_key)
    # Recién después de verificar la contraseña: a quien no la sabe no se le
    # revela que la cuenta existe y está deshabilitada.
    if user.disabled:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Usuario deshabilitado")
    access_token = create_access_token(data={"sub": user.username, "ver": user.token_version})
    return {"access_token": access_token, "token_type": "bearer"}


@router.get("/me", response_model=schemas.UserResponse)
def read_users_me(current_user: models.User = Depends(get_current_user)):
    return current_user


def is_demo_account(user: models.User) -> bool:
    return settings.demo_enabled and user.username == settings.demo_username


def forbid_demo_account(user: models.User) -> None:
    """La cuenta demo es compartida y su contraseña es pública: no se edita."""
    if is_demo_account(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="La cuenta demo no se puede modificar",
        )


@router.patch("/me", response_model=schemas.UserResponse)
def update_users_me(
    changes: schemas.UserUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    forbid_demo_account(current_user)
    data = changes.model_dump(exclude_unset=True)
    email = data.get("email")
    if email and (
        db.query(models.User)
        .filter(models.User.email == email, models.User.id != current_user.id)
        .first()
    ):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="El email ya está registrado")
    for field, value in data.items():
        setattr(current_user, field, value)
    db.commit()
    db.refresh(current_user)
    return current_user


def _renew_session(db: Session, user: models.User) -> dict[str, str]:
    """Invalida todos los tokens del usuario y emite uno nuevo."""
    user.token_version += 1
    db.commit()
    token = create_access_token(data={"sub": user.username, "ver": user.token_version})
    return {"access_token": token, "token_type": "bearer"}


def check_current_password(user: models.User, password: str) -> None:
    """Vuelve a pedir la contraseña antes de tocar las llaves de la cuenta.

    Mismo tope que el login: con un token robado no se puede adivinar la clave.
    El contador es uno solo para todo lo que la pida.
    """
    key = f"password:{user.id}"
    retry_after = limiter.retry_after(
        key, settings.login_max_failures_per_user, LOGIN_WINDOW_SECONDS
    )
    if retry_after:
        raise _too_many_attempts(retry_after)
    # 400 y no 401: el cliente toma el 401 como sesión vencida y cierra sesión.
    if not verify_password(password, user.hashed_password):
        limiter.record(key)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="La contraseña actual no es correcta"
        )
    limiter.clear(key)


@router.post("/me/password", response_model=schemas.Token)
def change_password(
    payload: schemas.PasswordChange,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    """Cambia la contraseña y cierra las demás sesiones.

    Quien la cambia suele sospechar que alguien más la tiene: los tokens ya
    emitidos dejan de servir y la respuesta trae uno nuevo para este dispositivo.
    """
    forbid_demo_account(current_user)
    check_current_password(current_user, payload.current_password)
    current_user.hashed_password = hash_password(payload.new_password)
    return _renew_session(db, current_user)


@router.post("/me/sessions/revoke", response_model=schemas.Token)
def revoke_sessions(
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
):
    """Cierra la sesión en todos los dispositivos menos en el que lo pide.

    Sube la versión de tokens del usuario: todo JWT emitido antes deja de servir
    y la respuesta trae uno nuevo para que este dispositivo siga con sesión.
    """
    forbid_demo_account(current_user)
    key = f"revoke-sessions:{current_user.id}"
    retry_after = limiter.retry_after(
        key, REVOKE_SESSIONS_MAX_PER_HOUR, REGISTER_WINDOW_SECONDS
    )
    if retry_after:
        raise _too_many_attempts(retry_after)
    limiter.record(key)
    return _renew_session(db, current_user)
