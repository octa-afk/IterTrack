"""El `.env` de ejemplo no publica claves utilizables y sigue siendo coherente.

Las claves privadas van vacías a propósito: así la app, el compose, el bootstrap
y el seed fallan al arrancar hasta que quien despliega genere las suyas. La
cuenta de solo lectura es pública por diseño y tiene que cumplir la política del
seed (12 caracteres), que corre en el primer arranque del contenedor.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
ENV_EXAMPLE = ROOT / "deploy" / ".env.example"

MIN_PASSWORD_LENGTH = 12

PUBLIC_DEMO_PASSWORDS = ("DEMO_MEMBER_PASSWORD",)

PRIVATE_KEYS = (
    ("deploy/.env.example", "SECRET_KEY"),
    ("deploy/.env.example", "POSTGRES_PASSWORD"),
    ("deploy/.env.example", "PLATFORM_ADMIN_PASSWORD"),
    ("deploy/.env.example", "DEMO_ADMIN_PASSWORD"),
    ("deploy/.env.example", "ADMIN_API_PASSWORD"),
    (".env.example", "SECRET_KEY"),
    (".env.example", "PLATFORM_ADMIN_PASSWORD"),
    (".env.example", "DEMO_ADMIN_PASSWORD"),
)


def _read_env(path: Path = ENV_EXAMPLE) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip()
    return values


@pytest.mark.parametrize("name", PUBLIC_DEMO_PASSWORDS)
def test_demo_passwords_satisfy_the_seed_policy(name: str) -> None:
    value = _read_env().get(name)

    assert value is not None, f"falta {name} en deploy/.env.example"
    assert len(value) >= MIN_PASSWORD_LENGTH, (
        f"{name} tiene {len(value)} caracteres y el seed exige "
        f"{MIN_PASSWORD_LENGTH}: el primer arranque fallaría"
    )
    assert re.search(r"[A-Za-z]", value), f"{name} necesita al menos una letra"
    assert re.search(r"\d", value), f"{name} necesita al menos un número"


@pytest.mark.parametrize(("filename", "name"), PRIVATE_KEYS)
def test_private_keys_are_published_empty(filename: str, name: str) -> None:
    value = _read_env(ROOT / filename).get(name)

    assert value is not None, f"falta {name} en {filename}"
    assert value == "", f"{name} no puede tener un valor utilizable en {filename}"


def test_demo_credentials_match_the_worker_credentials() -> None:
    env = _read_env()

    assert env["ADMIN_API_USER"] == env["DEMO_ADMIN_USERNAME"], (
        "el worker del simulador aprovisiona dispositivos con ADMIN_API_USER; "
        "si no coincide con el admin del seed no puede autenticarse"
    )
    assert env["ADMIN_API_PASSWORD"] == env["DEMO_ADMIN_PASSWORD"], (
        "el worker del simulador usa ADMIN_API_PASSWORD para loguearse"
    )


def test_the_published_demo_account_is_the_read_only_member() -> None:
    """`/config` publica la cuenta de solo lectura, nunca la de administración."""
    env = _read_env()

    assert env["DEMO_USERNAME"] == env["DEMO_MEMBER_USERNAME"], (
        "el visitante debe entrar como miembro; el admin de la demo no se publica"
    )
    assert env["DEMO_PASSWORD"] == env["DEMO_MEMBER_PASSWORD"]
