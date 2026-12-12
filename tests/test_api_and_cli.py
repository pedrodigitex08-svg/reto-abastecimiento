"""Pruebas de integración de la API REST (FastAPI) y del comando CLI."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.api.app import SECURITY_HEADERS, create_app
from src.cli.main import run_cli


@pytest.fixture(scope="module")
def api_client() -> TestClient:
    """Cliente de pruebas FastAPI sobre los datos reales y vista web local."""
    app = create_app()
    return TestClient(app)


# ---------------------------------------------------------------------------
# 1. Salud, cabeceras de seguridad y solo lectura
# ---------------------------------------------------------------------------


def test_health_devuelve_200_sha256_ok_y_cabeceras_seguridad(
    api_client: TestClient,
) -> None:
    resp = api_client.get("/health")
    assert resp.status_code == 200

    body = resp.json()
    assert body["status"] == "ok"
    assert body["solo_lectura"] is True
    assert body["integridad_sha256"]["valido"] is True
    assert body["fecha_corte"] == "2026-12-10"
    assert body["conteos_basicos"]["sedes"] == 5
    assert body["conteos_basicos"]["productos_elegibles"] == 28
    assert body["conteos_basicos"]["productos_excluidos"] == 2

    for header_name, expected_val in SECURITY_HEADERS.items():
        assert resp.headers.get(header_name) == expected_val


def test_api_es_estrictamente_solo_lectura(api_client: TestClient) -> None:
    """Los métodos de escritura (POST/PUT/DELETE) no existen y son rechazados con 405."""
    for method in ("post", "put", "delete", "patch"):
        resp = getattr(api_client, method)(
            "/api/recomendaciones",
            headers={"X-Actor-Id": "9001"},
        )
        assert resp.status_code == 405


def test_docs_externos_deshabilitados_y_openapi_json_offline_activo(
    api_client: TestClient,
) -> None:
    """/docs y /redoc están deshabilitados por CSP/offline; /openapi.json responde 200 local."""
    assert api_client.get("/docs").status_code == 404
    assert api_client.get("/redoc").status_code == 404

    resp_schema = api_client.get("/openapi.json")
    assert resp_schema.status_code == 200
    schema = resp_schema.json()
    assert "/api/recomendaciones" in schema["paths"]
    assert "/health" in schema["paths"]


# ---------------------------------------------------------------------------
# 2. Usuarios, sedes y autorización por X-Actor-Id
# ---------------------------------------------------------------------------


def test_api_usuarios_y_sedes_autorizadas(api_client: TestClient) -> None:
    resp_users = api_client.get("/api/usuarios")
    assert resp_users.status_code == 200
    usuarios = resp_users.json()["usuarios"]
    assert [u["id"] for u in usuarios] == [9001, 9002, 9003, 9004]

    resp_sedes = api_client.get("/api/sedes", headers={"X-Actor-Id": "9002"})
    assert resp_sedes.status_code == 200
    sedes = resp_sedes.json()["sedes"]
    assert len(sedes) == 1
    assert sedes[0]["id"] == 2
    assert sedes[0]["nombre"] == "Rodadero"
    assert sedes[0]["color_identidad"] == "#00416A"
    assert sedes[0]["color_texto"] == "#FEFFFB"


def test_recomendaciones_usuario_9001_devuelve_140_items(
    api_client: TestClient,
) -> None:
    resp = api_client.get(
        "/api/recomendaciones",
        headers={"X-Actor-Id": "9001"},
    )
    assert resp.status_code == 200
    body = resp.json()

    assert body["actor"]["usuario_id"] == 9001
    assert body["metadatos"]["fecha_corte"] == "2026-12-10"
    assert body["resumen"]["total_pares_evaluados"] == 140
    assert len(body["recomendaciones"]) == 140
    assert len(body["productos_excluidos"]) == 2
    assert resp.headers.get("Cache-Control") == "no-store"


def test_recomendaciones_usuario_9002_devuelve_28_items_solo_rodadero(
    api_client: TestClient,
) -> None:
    resp = api_client.get(
        "/api/recomendaciones",
        headers={"X-Actor-Id": "9002"},
    )
    assert resp.status_code == 200
    body = resp.json()

    assert body["resumen"]["total_pares_evaluados"] == 28
    assert len(body["recomendaciones"]) == 28
    assert {r["sede_id"] for r in body["recomendaciones"]} == {2}
    assert {r["bodega_id"] for r in body["recomendaciones"]} == {102}


def test_recomendaciones_autorizacion_401_y_403(api_client: TestClient) -> None:
    # Sin cabecera X-Actor-Id -> 401
    resp_sin_header = api_client.get("/api/recomendaciones")
    assert resp_sin_header.status_code == 401
    assert resp_sin_header.headers.get("X-Frame-Options") == "DENY"

    # Usuario 9004 (permiso_consulta = 0) -> 403
    resp_9004 = api_client.get(
        "/api/recomendaciones",
        headers={"X-Actor-Id": "9004"},
    )
    assert resp_9004.status_code == 403

    # Usuario 9002 pidiendo sede_id = 1 (Líbano, fuera de su alcance) -> 403
    resp_sede_ajena = api_client.get(
        "/api/recomendaciones?sede_id=1",
        headers={"X-Actor-Id": "9002"},
    )
    assert resp_sede_ajena.status_code == 403


# ---------------------------------------------------------------------------
# 3. Validación defensiva de query params (422) y exportación CSV
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "query_string",
    [
        "horizonte_dias=0",
        "horizonte_dias=-5",
        "horizonte_dias=366",
        "sede_id=0",
        "prioridad=INVENTADA",
    ],
)
def test_validacion_defensiva_query_params_devuelve_422(
    api_client: TestClient,
    query_string: str,
) -> None:
    resp = api_client.get(
        f"/api/recomendaciones?{query_string}",
        headers={"X-Actor-Id": "9001"},
    )
    assert resp.status_code == 422


def test_descarga_csv_devuelve_200_text_csv_utf8_bom(api_client: TestClient) -> None:
    resp = api_client.get(
        "/api/recomendaciones/csv?horizonte_dias=14",
        headers={"X-Actor-Id": "9002"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert resp.content.startswith(b"\xef\xbb\xbf")

    texto = resp.content.decode("utf-8-sig")
    filas = list(csv.DictReader(io.StringIO(texto)))
    assert len(filas) == 28
    assert {row["sede_id"] for row in filas} == {"2"}


def test_descarga_csv_formato_excel_usa_punto_y_coma_y_preserva_campos_con_punto_y_coma(
    api_client: TestClient,
) -> None:
    """formato_excel=true genera UTF-8 BOM + delimitador ';' sin romper filas con ';' internos."""
    resp = api_client.get(
        "/api/recomendaciones/csv?horizonte_dias=14&formato_excel=true",
        headers={"X-Actor-Id": "9001"},
    )
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "text/csv; charset=utf-8"
    assert resp.content.startswith(b"\xef\xbb\xbf")

    texto = resp.content.decode("utf-8-sig")
    primera_linea = texto.splitlines()[0]
    assert ";" in primera_linea
    assert "," not in primera_linea

    reader = csv.DictReader(io.StringIO(texto), delimiter=";")
    filas = list(reader)
    assert len(filas) == 140
    # Ninguna fila debe generar columnas sobrantes ni faltantes al parsear con ';'
    for row in filas:
        assert None not in row
        assert all(val is not None for val in row.values())

    # Verificar explícitamente filas reales que contienen ';' en alertas y en justificación
    filas_con_punto_y_coma_alertas = [row for row in filas if ";" in row["alertas"]]
    filas_con_punto_y_coma_justif = [row for row in filas if ";" in row["justificacion"]]
    assert len(filas_con_punto_y_coma_alertas) > 0
    assert len(filas_con_punto_y_coma_justif) > 0
    # Confirmar preservación de tildes UTF-8 (ej. Líbano)
    assert any(row["sede_nombre"] == "Líbano" for row in filas)


# ---------------------------------------------------------------------------
# 4. Vista web 100 % offline (sin enlaces externos)
# ---------------------------------------------------------------------------


def test_vista_web_y_estaticos_sin_enlaces_externos(api_client: TestClient) -> None:
    resp_html = api_client.get("/")
    assert resp_html.status_code == 200
    assert "text/html" in resp_html.headers["content-type"]

    html = resp_html.text.lower()
    assert "http://" not in html
    assert "https://" not in html
    assert "sirumba" in html

    for asset_path in ("/static/styles.css", "/static/app.js"):
        resp_asset = api_client.get(asset_path)
        assert resp_asset.status_code == 200
        text = resp_asset.text.lower()
        assert "http://" not in text
        assert "https://" not in text
        assert resp_asset.headers.get("X-Content-Type-Options") == "nosniff"


# ---------------------------------------------------------------------------
# 5. Comando CLI ejecutable (src/cli)
# ---------------------------------------------------------------------------


def test_cli_usuario_9001_json_y_exportacion_csv(
    capsys: pytest.CaptureFixture[str],
    tmp_path: Path,
) -> None:
    csv_out = tmp_path / "salida_9001.csv"
    exit_code = run_cli(
        [
            "--usuario-id",
            "9001",
            "--horizonte",
            "14",
            "--formato",
            "json",
            "--exportar-csv",
            str(csv_out),
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert captured.err == ""
    data = json.loads(captured.out)
    assert data["actor"]["usuario_id"] == 9001
    assert data["resumen"]["total_pares_autorizados"] == 140
    assert len(data["recomendaciones"]) == 140
    assert len(data["productos_excluidos"]) == 2
    assert csv_out.is_file()
    assert csv_out.read_bytes().startswith(b"\xef\xbb\xbf")


def test_cli_usuario_9002_solo_rodadero_en_tabla(
    capsys: pytest.CaptureFixture[str],
) -> None:
    exit_code = run_cli(
        [
            "--usuario-id",
            "9002",
            "--horizonte",
            "14",
            "--formato",
            "tabla",
        ]
    )
    captured = capsys.readouterr()

    assert exit_code == 0
    assert captured.err == ""
    assert "Rodadero" in captured.out
    assert "28 mostrados (de 28 evaluados)" in captured.out
    assert "Líbano" not in captured.out


def test_cli_usuario_9004_y_sede_no_autorizada_fallan_de_forma_controlada(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code_9004 = run_cli(["--usuario-id", "9004", "--horizonte", "14"])
    cap_9004 = capsys.readouterr()
    assert code_9004 != 0
    assert "ERROR DE AUTORIZACIÓN" in cap_9004.err
    assert "Traceback" not in cap_9004.err

    code_sede = run_cli(
        ["--usuario-id", "9002", "--horizonte", "14", "--sede-id", "1"]
    )
    cap_sede = capsys.readouterr()
    assert code_sede != 0
    assert "ERROR DE AUTORIZACIÓN" in cap_sede.err
    assert "Traceback" not in cap_sede.err
