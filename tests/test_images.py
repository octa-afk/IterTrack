"""El producto no puede llevar ni arrancar nada de la demo."""

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")
COMPOSE = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")

DEMO_FILES = (
    "simulate_trucks",
    "simulation_scenarios",
    "seed_demo",
    "demo_history",
    "demo_addresses",
    "cordoba_route",
)


def _stage(name: str) -> str:
    """Instrucciones de una etapa del Dockerfile, sin comentarios."""
    lines = [line for line in DOCKERFILE.splitlines() if not line.startswith("#")]
    stages = "\n".join(lines).split("\nFROM ")
    return next(s for s in stages if s.split("\n")[0].endswith(f"AS {name}"))


def test_demo_files_only_reach_the_demo_image() -> None:
    common = _stage("base") + _stage("product")
    for name in DEMO_FILES:
        assert name not in common
        assert name in _stage("demo")
    assert "COPY scripts/ " not in DOCKERFILE


def test_a_plain_build_produces_the_product() -> None:
    last_from = [line for line in DOCKERFILE.splitlines() if line.startswith("FROM ")][-1]
    assert last_from == "FROM base AS product"


def test_compose_does_not_start_the_demo_by_default() -> None:
    worker = COMPOSE.split("\n  worker:\n")[1].split("\n  gateway:\n")[0]
    assert 'profiles: ["demo"]' in worker
    assert "SEED_DEMO_ON_BOOT: ${SEED_DEMO_ON_BOOT:-false}" in COMPOSE
