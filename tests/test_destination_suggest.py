"""Sugerencias de destino (OpenStreetMap) y borrado de viajes.

Los proveedores se prueban con `httpx` simulado y el endpoint con un doble del
geocoder: nada sale a la red.
"""

from datetime import UTC, datetime

import httpx
import pytest

import source.services.destinations as destinations
from source.main import app
from source.models.destination import Charger, Trip, TripStop
from source.services.auth import get_current_user
from source.services.geocoding import (
    GeoSuggestion,
    NullGeocoder,
    PhotonGeocoder,
    get_geocoder,
)


class FakeGeocoder:
    name = "fake"

    def __init__(self, resultados=()):
        self.resultados = list(resultados)
        self.consultas: list[tuple[str, int]] = []

    def geocode(self, address):
        return None

    def search(self, query, limit=5):
        self.consultas.append((query, limit))
        return self.resultados


@pytest.fixture(autouse=True)
def _cache_limpia():
    destinations._suggest_cache.clear()
    yield
    destinations._suggest_cache.clear()
    app.dependency_overrides.pop(get_geocoder, None)


def _usar(fake):
    app.dependency_overrides[get_geocoder] = lambda: fake
    return fake


# ---- endpoint ----


def test_sugiere_lugares_reales_con_su_coordenada(admin_client):
    _usar(
        FakeGeocoder(
            [GeoSuggestion("Av. Colón 1234, Córdoba", -31.4086, -64.1874, "Av. Colón 1234", "Córdoba")]
        )
    )

    response = admin_client.get("/destinations/suggest", params={"q": "Colón 1234"})

    assert response.status_code == 200
    assert response.json() == [
        {
            "label": "Av. Colón 1234, Córdoba",
            "lat": -31.4086,
            "lng": -64.1874,
            "primary": "Av. Colón 1234",
            "secondary": "Córdoba",
        }
    ]


def test_repetir_la_consulta_usa_la_cache_y_no_vuelve_al_proveedor(admin_client):
    fake = _usar(FakeGeocoder([GeoSuggestion("Plaza San Martín, Córdoba", -31.4135, -64.1811)]))

    for texto in ("Plaza San Martín", "plaza san martin", "PLAZA SAN MARTÍN"):
        assert admin_client.get("/destinations/suggest", params={"q": texto}).status_code == 200

    assert len(fake.consultas) == 1


def test_sin_proveedor_devuelve_lista_vacia(admin_client):
    app.dependency_overrides[get_geocoder] = lambda: NullGeocoder()

    response = admin_client.get("/destinations/suggest", params={"q": "Colón 1234"})

    assert response.status_code == 200
    assert response.json() == []


def test_una_consulta_muy_corta_responde_422(admin_client):
    _usar(FakeGeocoder())

    assert admin_client.get("/destinations/suggest", params={"q": "ab"}).status_code == 422


def test_el_limite_fuera_de_rango_responde_422(admin_client):
    _usar(FakeGeocoder())

    response = admin_client.get("/destinations/suggest", params={"q": "colon", "limit": 50})

    assert response.status_code == 422


def test_sugerir_exige_sesion(client):
    app.dependency_overrides.pop(get_current_user, None)

    assert client.get("/destinations/suggest", params={"q": "colon"}).status_code == 401


# ---- Photon ----


def _photon(monkeypatch, cuerpo, status=200):
    pedidos = []

    def get(url, params=None, headers=None, timeout=None):
        pedidos.append((url, params, headers))
        return httpx.Response(status, json=cuerpo, request=httpx.Request("GET", url))

    class Cliente:
        pass

    cliente = Cliente()
    cliente.get = get  # type: ignore[attr-defined]
    monkeypatch.setattr("source.services.geocoding._http", lambda: cliente)
    return pedidos


def _feature(lon, lat, **properties):
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {"countrycode": "AR", **properties},
    }


def test_photon_arma_etiquetas_y_descarta_otros_paises(monkeypatch):
    pedidos = _photon(
        monkeypatch,
        {
            "features": [
                _feature(
                    -64.1874, -31.4086, street="Avenida Colón", housenumber="1234",
                    district="Centro", city="Córdoba", state="Córdoba",
                ),
                _feature(-3.7, 40.4, name="Calle Colón", city="Madrid", countrycode="ES"),
                _feature(-64.18, -31.41, name="Colón", city="Córdoba", state="Córdoba"),
            ]
        },
    )

    resultados = PhotonGeocoder(base_url="https://photon.test").search("colon", limit=5)

    assert [(r.label, r.lat, r.lng) for r in resultados] == [
        ("Avenida Colón 1234, Centro, Córdoba", -31.4086, -64.1874),
        ("Colón, Córdoba", -31.41, -64.18),
    ]
    # Dos renglones: el lugar o la calle con número, y debajo la zona.
    assert (resultados[0].primary, resultados[0].secondary) == (
        "Avenida Colón 1234",
        "Centro, Córdoba",
    )
    assert (resultados[1].primary, resultados[1].secondary) == ("Colón", "Córdoba")
    url, params, headers = pedidos[0]
    assert url == "https://photon.test/api/"
    assert params["q"] == "colon" and "lat" in params and "lon" in params
    assert "User-Agent" in headers


def test_photon_caido_o_con_basura_devuelve_vacio(monkeypatch):
    def falla(*args, **kwargs):
        raise httpx.ConnectError("sin red")

    cliente = type("Cliente", (), {"get": staticmethod(falla)})()
    monkeypatch.setattr("source.services.geocoding._http", lambda: cliente)
    assert PhotonGeocoder(base_url="https://photon.test").search("colon") == []

    _photon(monkeypatch, {"features": [{"properties": {}}]})
    assert PhotonGeocoder(base_url="https://photon.test").search("colon") == []

    _photon(monkeypatch, {}, status=500)
    assert PhotonGeocoder(base_url="https://photon.test").search("colon") == []


def test_photon_geocodifica_con_el_primer_resultado(monkeypatch):
    _photon(monkeypatch, {"features": [_feature(-64.2, -31.4, name="Plaza", city="Córdoba")]})

    resultado = PhotonGeocoder(base_url="https://photon.test").geocode("Plaza")

    assert resultado is not None
    assert (resultado.lat, resultado.lng, resultado.provider) == (-31.4, -64.2, "photon")


# ---- borrar viajes ----


@pytest.fixture()
def viaje(db_session, test_org):
    dador = Charger(organization_id=test_org.id, name="Colchones Sur")
    db_session.add(dador)
    db_session.commit()
    trip = Trip(
        organization_id=test_org.id,
        charger_id=dador.id,
        departure_at=datetime(2026, 12, 20, 10, tzinfo=UTC),
        status="planned",
    )
    trip.stops.append(TripStop(seq=1, address="Av. Colón 1234", lat=-31.4, lng=-64.2, status="pending"))
    trip.stops.append(TripStop(seq=2, address="Bv. San Juan 50", lat=-31.41, lng=-64.19, status="pending"))
    db_session.add(trip)
    db_session.commit()
    return trip


def test_borrar_un_viaje_borra_tambien_sus_destinos(admin_client, db_session, viaje):
    trip_id = viaje.id

    response = admin_client.delete(f"/trips/{trip_id}")

    assert response.status_code == 204
    db_session.expire_all()
    assert db_session.get(Trip, trip_id) is None
    assert db_session.query(TripStop).filter_by(trip_id=trip_id).count() == 0
    assert admin_client.get(f"/trips/{trip_id}").status_code == 404


def test_borrar_un_viaje_inexistente_responde_404(admin_client):
    assert admin_client.delete("/trips/9999").status_code == 404


def test_borrar_un_viaje_de_otra_organizacion_responde_404(
    admin_client, db_session, test_org2
):
    dador = Charger(organization_id=test_org2.id, name="Otra empresa")
    db_session.add(dador)
    db_session.commit()
    ajeno = Trip(
        organization_id=test_org2.id,
        charger_id=dador.id,
        departure_at=datetime(2026, 12, 20, 10, tzinfo=UTC),
    )
    db_session.add(ajeno)
    db_session.commit()

    assert admin_client.delete(f"/trips/{ajeno.id}").status_code == 404
    assert db_session.get(Trip, ajeno.id) is not None


def test_un_miembro_no_puede_borrar_viajes(client, test_user, viaje):
    app.dependency_overrides[get_current_user] = lambda: test_user

    assert client.delete(f"/trips/{viaje.id}").status_code == 403
