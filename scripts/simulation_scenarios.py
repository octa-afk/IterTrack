"""Escenarios del simulador: qué hace distinto un camión, y cuándo.

`scripts/simulate_trucks.py` sigue siendo quien conduce. Acá vive sólo lo que
cambia con `--scenario`: el ritmo de un tramo, si el camión tiene que quedarse
quieto y qué pasa con cada punto que emite (guardarlo sin señal, intercalar uno
inválido). No hace E/S propia y el reloj se inyecta, así los tests no esperan.

Un `Escenario` envuelve el sender del camión y se usa en su lugar. Sin escenario
(`normal`) no se crea ninguno y el simulador hace lo de siempre.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import monotonic
from typing import Protocol
from uuid import uuid4

# Orden en que `mixto` reparte (o rota) los escenarios.
ROTACION = ("exceso", "detencion", "sin-senal", "datos-invalidos")
ESCENARIOS = ("normal", *ROTACION, "mixto", "alertas")

# Duraciones en segundos con `--scenario-scale 1`.
PRIMER_TRAMO_NORMAL_S = 30.0  # se ve andar bien antes de que pase algo
TRAMO_NORMAL_S = 120.0
# Un corte dura más de 10 min: después hay que verlo andar un buen rato.
TRAMO_TRAS_CORTE_S = 300.0
EXCESO_S = 90.0
# Un alto más corto que `reports.MIN_STOP` no figura como detención.
MINIMO_DETENCION_S = 120.0
DETENCION_S = 180.0
# Silencio por encima de `stale_after_min`: lo que dura el «sin señal» en el mapa.
MARGEN_SIN_SENAL_S = 120.0
DATOS_INVALIDOS_S = 60.0
CADA_INVALIDO_S = 15.0

# `alertas`: excesos cortos y seguidos, corridos entre camiones para que el contador
# suba y baje en vez de saltar todo junto.
ALERTAS_PRIMER_TRAMO_S = 5.0
ALERTAS_DESFASE_S = 15.0
ALERTAS_EXCESO_S = 40.0
ALERTAS_NORMAL_S = 25.0
# La zona de prueba se vuelve a centrar en el camión para que salga otra vez.
CADA_ZONA_S = 45.0
RADIO_ZONA_M = 150  # el mínimo que acepta una geocerca

FACTOR_EXCESO = 1.25
# En exceso la cadencia mínima de `--interval` dejaría los tramos cortos muy por
# debajo del límite: se permite emitir más seguido.
INTERVALO_MINIMO_EXCESO_S = 0.2
# Cada cuánto reporta un camión quieto, y el tope para que no parezca sin señal.
PASO_QUIETO_S = 10.0
PASO_QUIETO_MAXIMO_S = 30.0

LATITUD_INVALIDA = 95.0
MAX_LOTE = 100  # tope de puntos por pedido de la ingesta
MAX_PENDIENTES = 5000  # como un equipo real, descarta lo más viejo

Punto = tuple[float, float, float, float, datetime]
"""`(lat, lon, velocidad, rumbo, medido_en)`, igual que los argumentos del sender."""


class Sender(Protocol):
    def __call__(
        self, lat: float, lon: float, velocidad: float, rumbo: float, medido_en: datetime
    ) -> bool: ...

    def enviar_lote(self, puntos: Sequence[Punto], batch_id: str) -> bool:
        """`True` si el servidor recibió el lote; `False` para reintentarlo."""
        ...


@dataclass(frozen=True)
class Ajustes:
    """Lo que la organización define y un escenario necesita conocer."""

    speed_limit_kmh: int = 90
    stale_after_min: int = 10


def tipos_por_camion(escenario: str, indice: int, total: int) -> tuple[str, ...]:
    """Escenarios que le tocan a un camión, en el orden en que los va a hacer.

    `mixto` reparte la rotación entre los camiones; si son menos que los
    escenarios, cada uno alterna varios en el tiempo y no queda ninguno afuera.
    """
    if escenario == "normal":
        return ()
    if escenario == "alertas":
        return ("exceso",)
    if escenario != "mixto":
        return (escenario,)
    if total >= len(ROTACION):
        return (ROTACION[indice % len(ROTACION)],)
    return ROTACION[indice::total]


def fases_de_alertas(indice: int) -> list[tuple[str | None, float]]:
    """Las fases de un camión con `alertas`: un tramo inicial y excesos seguidos."""
    return [
        (None, ALERTAS_PRIMER_TRAMO_S + ALERTAS_DESFASE_S * indice),
        ("exceso", ALERTAS_EXCESO_S),
        (None, ALERTAS_NORMAL_S),
    ]


def _duracion(tipo: str, ajustes: Ajustes) -> float:
    return {
        "exceso": EXCESO_S,
        "detencion": DETENCION_S,
        "sin-senal": ajustes.stale_after_min * 60 + MARGEN_SIN_SENAL_S,
        "datos-invalidos": DATOS_INVALIDOS_S,
    }[tipo]


def avisos_de_escala(tipos: Sequence[str], ajustes: Ajustes, escala: float) -> list[str]:
    """Qué efectos no se van a ver en la app con esta escala."""
    avisos = []
    if "detencion" in tipos and DETENCION_S * escala <= MINIMO_DETENCION_S + PASO_QUIETO_S:
        avisos.append("las detenciones duran menos de 2 min: no van a figurar en Detenciones")
    umbral = ajustes.stale_after_min * 60
    if "sin-senal" in tipos and _duracion("sin-senal", ajustes) * escala <= umbral:
        avisos.append(
            f"el corte dura menos de {ajustes.stale_after_min} min: el mapa no lo va a "
            "marcar como sin señal"
        )
    return avisos


class Escenario:
    """Sender de un camión con escenario.

    Las fases alternan tramos normales y eventos. Cada fase dura su tiempo desde
    la primera vez que alguien la observa, así una espera larga no acorta una
    detención ni un corte.
    """

    def __init__(
        self,
        sender: Sender,
        tipos: Sequence[str],
        ajustes: Ajustes | None = None,
        escala: float = 1.0,
        reloj: Callable[[], float] = monotonic,
        fases: Sequence[tuple[str | None, float]] | None = None,
    ) -> None:
        if not tipos:
            raise ValueError("un escenario necesita al menos un tipo")
        if escala <= 0:
            raise ValueError("la escala debe ser mayor que cero")
        self.tipos = tuple(tipos)
        self.ajustes = ajustes or Ajustes()
        self._sender = sender
        self._escala = escala
        self._reloj = reloj
        self._fases: list[tuple[str | None, float]] = [(None, PRIMER_TRAMO_NORMAL_S)]
        for tipo in self.tipos:
            normal = TRAMO_TRAS_CORTE_S if tipo == "sin-senal" else TRAMO_NORMAL_S
            self._fases += [(tipo, _duracion(tipo, self.ajustes)), (None, normal)]
        if fases is not None:
            self._fases = list(fases)
        self._fase = 0
        self._inicio: float | None = None
        self._pendientes: list[Punto] = []
        self._lote_id: str | None = None
        self._ultimo_invalido: float | None = None

    def actual(self) -> str | None:
        """El evento en curso, o `None` mientras anda normal."""
        ahora = self._reloj()
        if self._inicio is None:
            self._inicio = ahora
        elif ahora - self._inicio >= self._fases[self._fase][1] * self._escala:
            # El tramo inicial no se repite.
            self._fase = self._fase + 1 if self._fase + 1 < len(self._fases) else 1
            self._inicio = ahora
        return self._fases[self._fase][0]

    def ritmo(self, intervalo: float, objetivo_kmh: float) -> tuple[float, float]:
        """`(intervalo mínimo, velocidad objetivo)` del próximo tramo."""
        if self.actual() != "exceso":
            return intervalo, objetivo_kmh
        return (
            min(intervalo, INTERVALO_MINIMO_EXCESO_S),
            max(objetivo_kmh, self.ajustes.speed_limit_kmh * FACTOR_EXCESO),
        )

    def detenido(self) -> bool:
        return self.actual() == "detencion"

    def sin_senal(self) -> bool:
        return self.actual() == "sin-senal"

    def sin_entregar(self) -> bool:
        """El servidor todavía no sabe dónde está el camión."""
        return self.sin_senal() or bool(self._pendientes)

    @property
    def pendientes(self) -> int:
        return len(self._pendientes)

    def paso(self, intervalo: float) -> float:
        """Cada cuánto reporta un camión que está quieto."""
        return min(max(intervalo, PASO_QUIETO_S * self._escala), PASO_QUIETO_MAXIMO_S)

    def __call__(
        self, lat: float, lon: float, velocidad: float, rumbo: float, medido_en: datetime
    ) -> bool:
        tipo = self.actual()
        punto = (lat, lon, velocidad, rumbo, medido_en)
        if tipo == "sin-senal":
            self._guardar(punto)
            return True
        if self._pendientes:
            # Volvió la señal: primero lo guardado, con este punto al final.
            self._guardar(punto)
            return self.vaciar()
        if tipo == "datos-invalidos" and self._toca_invalido():
            print("🧪 Se intercala un punto inválido (latitud fuera de rango).")
            self._sender(
                LATITUD_INVALIDA, lon, velocidad, rumbo, medido_en - timedelta(milliseconds=1)
            )
        return self._sender(*punto)

    def vaciar(self) -> bool:
        """Manda lo guardado en lotes y en orden. `False` si quedó algo sin entregar.

        El `batch_id` se conserva hasta que el lote llega: si el servidor lo
        procesó y se perdió la respuesta, el reintento no duplica los puntos.
        """
        while self._pendientes:
            self._lote_id = self._lote_id or str(uuid4())
            lote = self._pendientes[:MAX_LOTE]
            if not self._sender.enviar_lote(lote, self._lote_id):
                return False
            print(f"📶 Enviados {len(lote)} puntos guardados sin señal.")
            del self._pendientes[: len(lote)]
            self._lote_id = None
        return True

    def _guardar(self, punto: Punto) -> None:
        self._pendientes.append(punto)
        if len(self._pendientes) > MAX_PENDIENTES:
            del self._pendientes[0]
            self._lote_id = None

    def _toca_invalido(self) -> bool:
        ahora = self._reloj()
        if (
            self._ultimo_invalido is not None
            and ahora - self._ultimo_invalido < CADA_INVALIDO_S * self._escala
        ):
            return False
        self._ultimo_invalido = ahora
        return True
