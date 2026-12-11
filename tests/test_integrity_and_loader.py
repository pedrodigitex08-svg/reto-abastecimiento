"""Pruebas de integridad SHA-256, validación de dataset.json y garantía de solo lectura."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from src.data.integrity import compute_sha256_and_size, verify_dataset_integrity
from src.data.loader import EXPECTED_TABLES, load_dataset, load_metadatos_json
from src.domain.exceptions import DatasetValidationError, IntegrityVerificationError
from src.domain.models import DatasetSIRUMBA
from src.services.replenishment import generate_replenishment_plan


def test_sha256_valido_con_dataset_real(data_dir: Path) -> None:
    """El validador SHA-256 aprueba data/dataset.json contra data/manifest_sha256.json."""
    resultado = verify_dataset_integrity(data_dir, raise_on_error=True)

    assert resultado.valido is True
    assert resultado.coincide_sha256 is True
    assert resultado.coincide_bytes is True
    assert resultado.archivo == "dataset.json"
    assert resultado.sha256_calculado == resultado.sha256_esperado
    assert resultado.bytes_calculados == resultado.bytes_esperados == 7_879_330


def test_sha256_detecta_y_rechaza_archivo_alterado(tmp_path: Path) -> None:
    """Si dataset.json es alterado respecto al manifiesto, el verificador lo rechaza."""
    archivo_original = b'{"metadatos": {}, "tablas": {}}\n'
    dataset_tmp = tmp_path / "dataset.json"
    dataset_tmp.write_bytes(archivo_original)

    sha_original, bytes_original = compute_sha256_and_size(dataset_tmp)
    manifest_tmp = tmp_path / "manifest_sha256.json"
    manifest_tmp.write_text(
        json.dumps(
            {
                "dataset.json": {
                    "sha256": sha_original,
                    "bytes": bytes_original,
                }
            }
        ),
        encoding="utf-8",
    )

    # Sin alteración debe aprobar
    ok = verify_dataset_integrity(tmp_path, raise_on_error=True)
    assert ok.valido is True

    # Al alterar un solo carácter debe fallar tanto en modo retorno como lanzando excepción
    dataset_tmp.write_bytes(b'{"metadatos": {}, "tablas": {"x": 1}}\n')

    fallo = verify_dataset_integrity(tmp_path, raise_on_error=False)
    assert fallo.valido is False
    assert fallo.coincide_sha256 is False

    with pytest.raises(IntegrityVerificationError):
        verify_dataset_integrity(tmp_path, raise_on_error=True)


def test_cargador_valida_conteos_contra_metadatos_json(
    data_dir: Path,
    dataset: DatasetSIRUMBA,
) -> None:
    """Todas las 22 tablas cargadas desde dataset.json coinciden con data/metadatos.json."""
    metadatos_externos = load_metadatos_json(data_dir)
    conteos_cargados = dataset.conteos_cargados()

    assert set(conteos_cargados.keys()) == set(EXPECTED_TABLES)
    assert conteos_cargados == metadatos_externos.conteos
    assert sum(conteos_cargados.values()) == 43_096
    assert dataset.metadatos.fecha_corte == metadatos_externos.fecha_corte
    assert dataset.metadatos.zona_horaria == "America/Bogota"


def test_cargador_relaciona_bodegas_por_sede_id_explicitamente(
    dataset: DatasetSIRUMBA,
) -> None:
    """Cada bodega se relaciona con su sede mediante bodega.sede_id y coincide con venta_recibos."""
    esperado_bodega_a_sede = {
        101: (1, "LIB"),
        102: (2, "ROD"),
        103: (3, "GAR"),
        104: (4, "AVR"),
        105: (5, "DIS"),
    }

    for bodega in dataset.bodegas:
        sede = dataset.sede_de_bodega(bodega.id)
        assert (bodega.sede_id, sede.codigo) == esperado_bodega_a_sede[bodega.id]
        assert bodega in dataset.bodegas_por_sede_id[sede.id]

    for recibo in dataset.venta_recibos:
        bodega = dataset.bodegas_por_id[recibo.bodega_id]
        assert recibo.sede_id == bodega.sede_id


def test_cargador_rechaza_relacion_sede_id_invalida(
    data_dir: Path,
    tmp_path: Path,
) -> None:
    """Un dataset temporal con bodega.sede_id inexistente es rechazado por el validador."""
    copia_dataset = tmp_path / "dataset.json"
    shutil.copyfile(data_dir / "dataset.json", copia_dataset)

    raw = json.loads(copia_dataset.read_text(encoding="utf-8"))
    raw["tablas"]["bodegas"][0]["sede_id"] = 999
    copia_dataset.write_text(json.dumps(raw), encoding="utf-8")

    with pytest.raises(DatasetValidationError, match="sede_id=999"):
        load_dataset(tmp_path, verify_integrity=False)


def test_regla_solo_lectura_no_modifica_archivos_ni_hashes_en_data(
    data_dir: Path,
) -> None:
    """Cargar el dataset y ejecutar el motor no crea, borra ni altera ningún archivo en data/."""
    def _snapshot(root: Path) -> dict[str, tuple[str, int]]:
        return {
            p.relative_to(root).as_posix(): compute_sha256_and_size(p)
            for p in sorted(root.rglob("*"))
            if p.is_file()
        }

    snapshot_antes = _snapshot(data_dir)

    ds = load_dataset(data_dir, verify_integrity=True)
    for uid in (9001, 9002, 9003):
        generate_replenishment_plan(ds, usuario_id=uid, horizonte_dias=14)

    snapshot_despues = _snapshot(data_dir)

    assert snapshot_despues == snapshot_antes
    assert verify_dataset_integrity(data_dir, target_key="dataset.json").valido is True
    assert verify_dataset_integrity(data_dir, target_key="metadatos.json").valido is True
