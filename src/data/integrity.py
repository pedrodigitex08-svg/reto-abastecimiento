"""Verificador de integridad SHA-256 para data/dataset.json contra data/manifest_sha256.json."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from src.domain.exceptions import IntegrityVerificationError

_CHUNK_SIZE = 65536


@dataclass(frozen=True)
class IntegrityCheckResult:
    """Resultado auditable de la verificación SHA-256 y tamaño en bytes."""

    archivo: str
    ruta: Path
    sha256_esperado: str
    sha256_calculado: str
    bytes_esperados: int
    bytes_calculados: int
    coincide_sha256: bool
    coincide_bytes: bool

    @property
    def valido(self) -> bool:
        return self.coincide_sha256 and self.coincide_bytes


def compute_sha256_and_size(file_path: Path) -> tuple[str, int]:
    """Calcula el digest SHA-256 hexadecimal y tamaño exacto en bytes de un archivo."""
    hasher = hashlib.sha256()
    total_bytes = 0
    with file_path.open("rb") as fh:
        while chunk := fh.read(_CHUNK_SIZE):
            hasher.update(chunk)
            total_bytes += len(chunk)
    return hasher.hexdigest().lower(), total_bytes


def verify_dataset_integrity(
    data_dir: Path | str = Path("data"),
    *,
    target_key: str = "dataset.json",
    manifest_filename: str = "manifest_sha256.json",
    raise_on_error: bool = True,
) -> IntegrityCheckResult:
    """Compara data/dataset.json contra su entrada en data/manifest_sha256.json.

    Parameters
    ----------
    data_dir:
        Directorio raíz que contiene ``dataset.json`` y ``manifest_sha256.json``.
    target_key:
        Clave relativa dentro del manifiesto (por defecto ``"dataset.json"``).
    manifest_filename:
        Nombre del archivo de manifiesto SHA-256.
    raise_on_error:
        Si es ``True``, lanza ``IntegrityVerificationError`` ante cualquier discrepancia.
    """
    base_dir = Path(data_dir)
    manifest_path = base_dir / manifest_filename
    target_path = base_dir / target_key

    if not manifest_path.is_file():
        raise IntegrityVerificationError(
            f"No se encontró el archivo de manifiesto: {manifest_path}"
        )
    if not target_path.is_file():
        raise IntegrityVerificationError(
            f"No se encontró el archivo objetivo a verificar: {target_path}"
        )

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise IntegrityVerificationError(
            f"No se pudo leer o parsear {manifest_path}: {exc}"
        ) from exc

    if not isinstance(manifest, dict) or target_key not in manifest:
        raise IntegrityVerificationError(
            f"El manifiesto {manifest_path} no contiene la clave '{target_key}'."
        )

    entry = manifest[target_key]
    if not isinstance(entry, dict) or "sha256" not in entry or "bytes" not in entry:
        raise IntegrityVerificationError(
            f"La entrada '{target_key}' en {manifest_path} no tiene los campos obligatorios 'sha256' y 'bytes'."
        )

    expected_sha256 = str(entry["sha256"]).strip().lower()
    expected_bytes = entry["bytes"]
    if isinstance(expected_bytes, bool) or not isinstance(expected_bytes, int):
        raise IntegrityVerificationError(
            f"El campo 'bytes' para '{target_key}' en {manifest_path} debe ser un entero."
        )

    actual_sha256, actual_bytes = compute_sha256_and_size(target_path)

    result = IntegrityCheckResult(
        archivo=target_key,
        ruta=target_path,
        sha256_esperado=expected_sha256,
        sha256_calculado=actual_sha256,
        bytes_esperados=expected_bytes,
        bytes_calculados=actual_bytes,
        coincide_sha256=(actual_sha256 == expected_sha256),
        coincide_bytes=(actual_bytes == expected_bytes),
    )

    if raise_on_error and not result.valido:
        raise IntegrityVerificationError(
            f"Fallo de integridad en '{target_key}': "
            f"SHA-256 esperado={result.sha256_esperado}, calculado={result.sha256_calculado}; "
            f"bytes esperados={result.bytes_esperados}, calculados={result.bytes_calculados}."
        )

    return result
