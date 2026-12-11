"""Fixtures compartidos de pytest basados en el conjunto de datos real de data/."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.data.loader import load_dataset
from src.domain.models import DatasetSIRUMBA
from src.domain.results import RecomendacionAbastecimiento, ResumenAbastecimiento
from src.services.replenishment import generate_replenishment_plan

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"


@pytest.fixture(scope="session")
def data_dir() -> Path:
    """Ruta absoluta al directorio de datos de solo lectura."""
    return DATA_DIR


@pytest.fixture(scope="session")
def dataset(data_dir: Path) -> DatasetSIRUMBA:
    """Carga y valida el conjunto real data/dataset.json una sola vez por sesión."""
    return load_dataset(data_dir, verify_integrity=True)


@pytest.fixture(scope="session")
def plan_9001_14d(dataset: DatasetSIRUMBA) -> ResumenAbastecimiento:
    """Plan de abastecimiento real para usuario 9001 con horizonte por defecto de 14 días."""
    return generate_replenishment_plan(dataset, usuario_id=9001, horizonte_dias=14)


@pytest.fixture(scope="session")
def rec_por_par_14d(
    plan_9001_14d: ResumenAbastecimiento,
) -> dict[tuple[int, int], RecomendacionAbastecimiento]:
    """Índice de recomendaciones por (producto_id, bodega_id) para horizonte de 14 días."""
    return {(r.producto_id, r.bodega_id): r for r in plan_9001_14d.recomendaciones}
