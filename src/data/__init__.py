"""Exportaciones públicas de la capa de acceso y validación de datos."""

from src.data.integrity import (
    IntegrityCheckResult,
    compute_sha256_and_size,
    verify_dataset_integrity,
)
from src.data.loader import EXPECTED_TABLES, load_dataset, load_metadatos_json

__all__ = [
    "EXPECTED_TABLES",
    "IntegrityCheckResult",
    "compute_sha256_and_size",
    "load_dataset",
    "load_metadatos_json",
    "verify_dataset_integrity",
]
