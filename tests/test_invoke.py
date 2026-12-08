"""Pruebas de poc-customers desplegado en Apigee X.

Variables: API_BASE_URL, API_KEY, EXPECTED_ENV (dev|qa); opcionales EXPECTED_REVISION, EXPECTED_SHA.
Mock: CUS-0001 existe, CUS-0999 da 404, CUS-9500 da 500.
"""
import json
import os
import pathlib
import re
import time

import pytest
import requests

BASEPATH = "/poc-customers/v1"
TIMEOUT = 30
KEY_HEADER = "x-apikey"
# Reintentos ante 401 mientras la key se propaga
RETRIES = 9
RETRY_WAIT = 10
# Espaciado para no exceder SA-SpikeArrest (10 ps)
MIN_INTERVAL = 0.15
_ultima_peticion = [0.0]
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
CONFIG_DIR = pathlib.Path(__file__).resolve().parent.parent / "config"

CLIENTE_KEYS = {"id", "nombre", "documento", "segmento", "correo", "estado", "fechaCreacion"}
PAGINATION_KEYS = {"page", "size", "total", "totalPages"}
CLIENTE_NUEVO = {
    "nombre": "Cliente POC",
    "documento": "12345678",
    "segmento": "CENAM",
    "correo": "cliente.poc@example.com",
}


def _env(name, required=True):
    value = os.environ.get(name, "").strip()
    if required and not value:
        pytest.fail(f"Falta la variable de entorno {name}")
    return value


def _request(method, full_url, session=requests, **kwargs):
    espera = _ultima_peticion[0] + MIN_INTERVAL - time.monotonic()
    if espera > 0:
        time.sleep(espera)
    _ultima_peticion[0] = time.monotonic()
    return session.request(method, full_url, timeout=TIMEOUT, **kwargs)


@pytest.fixture(scope="module")
def url():
    return _env("API_BASE_URL").rstrip("/") + BASEPATH


@pytest.fixture(scope="module")
def api_key():
    return _env("API_KEY")


@pytest.fixture(scope="module")
def expected_env():
    return _env("EXPECTED_ENV")


@pytest.fixture(scope="module")
def api(url, api_key):
    session = requests.Session()
    session.headers[KEY_HEADER] = api_key
    for intento in range(1, RETRIES + 1):
        resp = _request("GET", f"{url}/customers", session=session)
        if resp.status_code != 401:
            break
        print(f"intento {intento}: 401 (la API key puede estar propagandose), reintentando...")
        time.sleep(RETRY_WAIT)

    def call(method, path, **kwargs):
        return _request(method, url + path, session=session, **kwargs)

    return call


def _assert_trazabilidad(resp, expected_env):
    assert resp.headers.get("X-Environment") == expected_env
    assert UUID_RE.match(resp.headers.get("x-correlation-id", "")), resp.headers
    expected_rev = _env("EXPECTED_REVISION", required=False)
    expected_sha = _env("EXPECTED_SHA", required=False)
    if expected_rev:
        assert resp.headers.get("X-Revision") == expected_rev
    if expected_sha:
        assert resp.headers.get("X-Build-SHA") == expected_sha


def _assert_meta(body, resp, expected_env):
    meta = body.get("meta", {})
    assert meta.get("api") == "poc-customers"
    assert meta.get("environment") == expected_env
    assert meta.get("correlationId") == resp.headers.get("x-correlation-id")
    assert str(meta.get("revision")) == resp.headers.get("X-Revision")
    assert meta.get("build") == resp.headers.get("X-Build-SHA")


def _assert_cliente(cliente):
    assert set(cliente) >= CLIENTE_KEYS, f"faltan campos: {sorted(CLIENTE_KEYS - set(cliente))}"
    assert cliente["id"].startswith("CUS-")
    assert re.fullmatch(r"[0-9]{5,20}", cliente["documento"]), cliente["documento"]
    assert "@" in cliente["correo"]


def _assert_error(resp, status, code=None):
    assert resp.status_code == status, f"HTTP {resp.status_code}: {resp.text[:500]}"
    assert resp.headers.get("Content-Type", "").startswith("application/json")
    error = resp.json().get("error", {})
    assert error.get("status") == status
    assert error.get("code"), "falta error.code"
    assert error.get("message"), "falta error.message"
    assert error.get("correlationId") == resp.headers.get("x-correlation-id")
    if code:
        assert error.get("code") == code


# --- Operaciones -------------------------------------------------------------

def test_listar_clientes(api, expected_env):
    resp = api("GET", "/customers")
    assert resp.status_code == 200, f"HTTP {resp.status_code}: {resp.text[:500]}"
    body = resp.json()
    assert set(body) == {"data", "pagination", "meta"}, f"cuerpo inesperado: {sorted(body)}"
    assert isinstance(body["data"], list) and body["data"], "data vacio"
    for cliente in body["data"]:
        _assert_cliente(cliente)
    assert set(body["pagination"]) >= PAGINATION_KEYS, body["pagination"]
    _assert_meta(body, resp, expected_env)
    _assert_trazabilidad(resp, expected_env)
    print(
        f"\nEVIDENCIA environment={body['meta']['environment']} revision={resp.headers.get('X-Revision')} "
        f"build={resp.headers.get('X-Build-SHA')} backend={body['meta'].get('backend')} "
        f"correlationId={resp.headers.get('x-correlation-id')}"
    )


def test_listar_clientes_paginado(api):
    # El mock siempre responde la misma pagina
    resp = api("GET", "/customers", params={"page": 3, "size": 5})
    assert resp.status_code == 200, f"HTTP {resp.status_code}: {resp.text[:500]}"
    assert set(resp.json()["pagination"]) >= PAGINATION_KEYS


def test_listar_clientes_paginacion_invalida(api, expected_env):
    resp = api("GET", "/customers", params={"size": 500})
    _assert_error(resp, 400, "INVALID_REQUEST")
    _assert_trazabilidad(resp, expected_env)


def test_obtener_cliente(api, expected_env):
    resp = api("GET", "/customers/CUS-0001")
    assert resp.status_code == 200, f"HTTP {resp.status_code}: {resp.text[:500]}"
    body = resp.json()
    assert set(body) == {"data", "meta"}, f"cuerpo inesperado: {sorted(body)}"
    assert body["data"]["id"] == "CUS-0001"
    _assert_cliente(body["data"])
    _assert_meta(body, resp, expected_env)


def test_obtener_cliente_inexistente_da_404(api, expected_env):
    resp = api("GET", "/customers/CUS-0999")
    _assert_error(resp, 404, "CUSTOMER_NOT_FOUND")
    assert "CUS-0999" in resp.json()["error"]["message"]
    _assert_trazabilidad(resp, expected_env)


def test_error_del_backend_da_500(api, expected_env):
    resp = api("GET", "/customers/CUS-9500")
    _assert_error(resp, 500, "INTERNAL_ERROR")
    assert "Falla simulada" not in resp.text
    _assert_trazabilidad(resp, expected_env)


def test_cliente_que_acepta_brotli(api):
    # requests no pide br por defecto
    resp = api("GET", "/customers/CUS-0001", headers={"Accept-Encoding": "gzip, deflate, br"})
    assert resp.status_code == 200, f"HTTP {resp.status_code}: {resp.text[:500]}"
    assert resp.json()["data"]["id"] == "CUS-0001"


@pytest.mark.parametrize("path", ["/customers", "/customers/CUS-0001"])
def test_respuesta_sin_comprimir_si_el_cliente_no_lo_pide(api, path):
    resp = api("GET", path, headers={"Accept-Encoding": "identity"})
    assert resp.status_code == 200, f"HTTP {resp.status_code}: {resp.text[:500]}"
    assert resp.headers.get("Content-Encoding", "identity") == "identity", resp.headers
    assert resp.json()["data"]


def test_crear_cliente(api, expected_env):
    resp = api("POST", "/customers", json=CLIENTE_NUEVO)
    assert resp.status_code == 201, f"HTTP {resp.status_code}: {resp.text[:500]}"
    body = resp.json()
    assert set(body) == {"data", "meta"}, f"cuerpo inesperado: {sorted(body)}"
    assert body["data"]["id"].startswith("CUS-")
    _assert_cliente(body["data"])
    _assert_meta(body, resp, expected_env)


@pytest.mark.parametrize("cambio", [
    {"nombre": None},
    {"nombre": ""},
    {"documento": None},
    {"documento": "12AB5678"},
    {"documento": "1234"},
    {"segmento": None},
    {"segmento": "S" * 31},
    {"correo": None},
    {"correo": "no-es-correo"},
], ids=lambda c: next(f"{k}={'ausente' if v is None else repr(v)[:12]}" for k, v in c.items()))
def test_crear_cliente_payload_invalido(api, cambio):
    payload = {k: v for k, v in {**CLIENTE_NUEVO, **cambio}.items() if v is not None}
    _assert_error(api("POST", "/customers", json=payload), 400, "INVALID_CUSTOMER")


def test_crear_cliente_json_mal_formado(api):
    resp = api("POST", "/customers", data='{"nombre": "x", "correo": ',
               headers={"Content-Type": "application/json"})
    _assert_error(resp, 400, "INVALID_CUSTOMER")


def test_crear_cliente_payload_mayor_a_2kb(api):
    grande = json.dumps({**CLIENTE_NUEVO, "nombre": "x" * 2100})
    resp = api("POST", "/customers", data=grande, headers={"Content-Type": "application/json"})
    _assert_error(resp, 413, "PAYLOAD_TOO_LARGE")


def test_crear_cliente_content_type_no_json(api):
    resp = api("POST", "/customers", data="nombre=x", headers={"Content-Type": "text/plain"})
    _assert_error(resp, 415, "UNSUPPORTED_MEDIA_TYPE")


# --- Politicas transversales ---------------------------------------------------

def test_quota_desde_kvm(api, expected_env):
    config = json.loads((CONFIG_DIR / expected_env / "env.json").read_text(encoding="utf-8"))
    limite = config["kvm"]["entries"]["quota-limit"]
    resp = api("GET", "/customers")
    assert resp.status_code == 200, f"HTTP {resp.status_code}: {resp.text[:500]}"
    assert resp.headers.get("X-RateLimit-Limit") == limite
    assert int(resp.headers.get("X-RateLimit-Remaining", "-1")) >= 0


def test_ruta_inexistente_da_404(api, expected_env):
    resp = api("GET", "/orders")
    _assert_error(resp, 404, "NOT_FOUND")
    _assert_trazabilidad(resp, expected_env)


def test_metodo_no_soportado_da_404(api):
    _assert_error(api("DELETE", "/customers/CUS-0001"), 404, "NOT_FOUND")


def test_sin_api_key_da_401(url, expected_env):
    resp = _request("GET", f"{url}/customers")
    _assert_error(resp, 401)
    _assert_trazabilidad(resp, expected_env)


def test_api_key_invalida_da_401(url):
    resp = _request("GET", f"{url}/customers", headers={KEY_HEADER: "key-invalida"})
    _assert_error(resp, 401)
