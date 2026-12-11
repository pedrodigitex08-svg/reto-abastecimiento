"""Pruebas de autorización y alcance por sede contra usuarios_prueba y usuario_sede_permisos."""

from __future__ import annotations

import pytest

from src.domain.exceptions import AuthorizationError
from src.domain.models import DatasetSIRUMBA
from src.services.permissions import resolve_authorization
from src.services.replenishment import generate_replenishment_plan


def test_usuario_9001_accede_a_las_5_sedes_y_140_pares(dataset: DatasetSIRUMBA) -> None:
    """Usuario 9001 (Compras central) tiene acceso a las 5 sedes y evalúa 140 pares."""
    ctx = resolve_authorization(dataset, usuario_id=9001)
    assert [s.id for s in ctx.sedes_consultadas] == [1, 2, 3, 4, 5]
    assert [b.id for b in ctx.bodegas_consultadas] == [101, 102, 103, 104, 105]

    plan = generate_replenishment_plan(dataset, usuario_id=9001, horizonte_dias=14)
    assert plan.total_pares_evaluados == 140
    assert {r.sede_id for r in plan.recomendaciones} == {1, 2, 3, 4, 5}


def test_usuario_9002_accede_unicamente_a_rodadero(dataset: DatasetSIRUMBA) -> None:
    """Usuario 9002 accede únicamente a Rodadero (sede 2, bodega 102, 28 pares)."""
    ctx = resolve_authorization(dataset, usuario_id=9002)
    assert [s.id for s in ctx.sedes_consultadas] == [2]
    assert [s.nombre for s in ctx.sedes_consultadas] == ["Rodadero"]
    assert [b.id for b in ctx.bodegas_consultadas] == [102]

    plan = generate_replenishment_plan(dataset, usuario_id=9002, horizonte_dias=14)
    assert plan.total_pares_evaluados == 28
    assert {r.sede_id for r in plan.recomendaciones} == {2}
    assert {r.bodega_id for r in plan.recomendaciones} == {102}


def test_usuario_9003_accede_unicamente_a_libano_y_garagoa(
    dataset: DatasetSIRUMBA,
) -> None:
    """Usuario 9003 accede únicamente a Líbano (1) y Garagoa (3), 56 pares en total."""
    ctx = resolve_authorization(dataset, usuario_id=9003)
    assert [s.id for s in ctx.sedes_consultadas] == [1, 3]
    assert [s.nombre for s in ctx.sedes_consultadas] == ["Líbano", "Garagoa"]
    assert [b.id for b in ctx.bodegas_consultadas] == [101, 103]

    plan = generate_replenishment_plan(dataset, usuario_id=9003, horizonte_dias=14)
    assert plan.total_pares_evaluados == 56
    assert {r.sede_id for r in plan.recomendaciones} == {1, 3}
    assert {r.bodega_id for r in plan.recomendaciones} == {101, 103}

    # También puede filtrar explícitamente a una de sus sedes autorizadas
    plan_libano = generate_replenishment_plan(
        dataset, usuario_id=9003, sede_id=1, horizonte_dias=14
    )
    assert plan_libano.total_pares_evaluados == 28
    assert {r.sede_id for r in plan_libano.recomendaciones} == {1}


def test_usuario_9004_sin_permiso_consulta_es_rechazado(
    dataset: DatasetSIRUMBA,
) -> None:
    """Usuario 9004 tiene permiso_consulta = 0 y debe ser rechazado con AuthorizationError."""
    with pytest.raises(AuthorizationError, match="no tiene permiso de consulta"):
        resolve_authorization(dataset, usuario_id=9004)

    with pytest.raises(AuthorizationError):
        generate_replenishment_plan(dataset, usuario_id=9004, horizonte_dias=14)


def test_usuario_inexistente_es_rechazado(dataset: DatasetSIRUMBA) -> None:
    """Un usuario_id inexistente no puede consultar recomendaciones."""
    with pytest.raises(AuthorizationError, match="no existe"):
        resolve_authorization(dataset, usuario_id=99999)

    with pytest.raises(AuthorizationError):
        generate_replenishment_plan(dataset, usuario_id=99999, horizonte_dias=14)


@pytest.mark.parametrize("sede_no_autorizada", [1, 3, 4, 5, 999])
def test_usuario_9002_no_puede_consultar_sede_ajena_o_inexistente(
    dataset: DatasetSIRUMBA,
    sede_no_autorizada: int,
) -> None:
    """Usuario 9002 intentando consultar sede 1 (u otra no autorizada/inexistente) es rechazado."""
    with pytest.raises(AuthorizationError, match="no está autorizado"):
        resolve_authorization(dataset, usuario_id=9002, sede_id=sede_no_autorizada)

    with pytest.raises(AuthorizationError):
        generate_replenishment_plan(
            dataset,
            usuario_id=9002,
            sede_id=sede_no_autorizada,
            horizonte_dias=14,
        )
