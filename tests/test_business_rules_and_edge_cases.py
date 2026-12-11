"""Pruebas unitarias y de integración de reglas de negocio y casos borde sobre data/dataset.json."""

from __future__ import annotations

import math
from datetime import date, datetime

import pytest

from src.domain.enums import (
    CodigoAlerta,
    EstadoDatoVenta,
    PrioridadAbastecimiento,
    TipoBodega,
)
from src.domain.models import DatasetSIRUMBA
from src.domain.results import RecomendacionAbastecimiento, ResumenAbastecimiento
from src.services.demand import calculate_demand, validate_horizon_and_cutoff
from src.services.replenishment import generate_replenishment_plan
from src.services.transit import evaluate_transit


def _alert_codes(rec: RecomendacionAbastecimiento) -> set[CodigoAlerta]:
    return {a.codigo for a in rec.alertas}


# ---------------------------------------------------------------------------
# 1. Existencias: inconsistencia reserva > saldo, stock desconocido y disp. 0
# ---------------------------------------------------------------------------


def test_producto_8_bodega_104_reserva_supera_saldo(
    rec_por_par_14d: dict[tuple[int, int], RecomendacionAbastecimiento],
) -> None:
    """Producto 8 / Bodega 104: 6 físicos vs 9 reservados -> REQUIERE_REVISION + alerta."""
    rec = rec_por_par_14d[(8, 104)]

    assert rec.prioridad == PrioridadAbastecimiento.REQUIERE_REVISION
    assert rec.desglose.cantidad_fisica == 6
    assert rec.desglose.cantidad_reservada == 9
    assert rec.disponibilidad_real is None
    assert rec.cantidad_recomendada is None
    assert rec.inversion_cop is None
    assert CodigoAlerta.INCONSISTENCIA_RESERVA_SUPERA_SALDO in _alert_codes(rec)


@pytest.mark.parametrize("par", [(5, 102), (26, 103)])
def test_stock_desconocido_no_asume_cero(
    rec_por_par_14d: dict[tuple[int, int], RecomendacionAbastecimiento],
    par: tuple[int, int],
) -> None:
    """Producto 5 / Bodega 102 y Producto 26 / Bodega 103: sin registro -> STOCK_DESCONOCIDO."""
    rec = rec_por_par_14d[par]

    assert rec.prioridad == PrioridadAbastecimiento.REQUIERE_REVISION
    assert rec.desglose.cantidad_fisica is None
    assert rec.desglose.cantidad_reservada is None
    assert rec.disponibilidad_real is None
    assert rec.cantidad_recomendada is None
    assert rec.inversion_cop is None
    assert CodigoAlerta.STOCK_DESCONOCIDO in _alert_codes(rec)


def test_producto_12_bodega_103_fisico_igual_a_reservado_es_disponibilidad_cero_valida(
    rec_por_par_14d: dict[tuple[int, int], RecomendacionAbastecimiento],
) -> None:
    """Producto 12 / Bodega 103: 18 físicos vs 18 reservados -> disponibilidad 0 válida + CRITICA."""
    rec = rec_por_par_14d[(12, 103)]

    assert rec.desglose.cantidad_fisica == 18
    assert rec.desglose.cantidad_reservada == 18
    assert rec.disponibilidad_real == 0
    assert rec.transito_confiable == 48
    assert rec.prioridad == PrioridadAbastecimiento.CRITICA
    assert rec.cantidad_recomendada == 48
    assert rec.inversion_cop == 48 * 2280
    assert CodigoAlerta.INCONSISTENCIA_RESERVA_SUPERA_SALDO not in _alert_codes(rec)
    assert CodigoAlerta.STOCK_DESCONOCIDO not in _alert_codes(rec)


# ---------------------------------------------------------------------------
# 2. Costo desconocido y niveles no configurados
# ---------------------------------------------------------------------------


def test_producto_7_costo_desconocido_compra_vs_sin_compra(
    rec_por_par_14d: dict[tuple[int, int], RecomendacionAbastecimiento],
) -> None:
    """Producto 7: costo nulo -> inversión None + COSTO_DESCONOCIDO si compra, $0 si no compra."""
    for bodega_id in (101, 102, 103):
        rec = rec_por_par_14d[(7, bodega_id)]
        assert rec.cantidad_recomendada is not None and rec.cantidad_recomendada > 0
        assert rec.costo_unitario_cop is None
        assert rec.inversion_cop is None
        assert CodigoAlerta.COSTO_DESCONOCIDO in _alert_codes(rec)

    for bodega_id in (104, 105):
        rec = rec_por_par_14d[(7, bodega_id)]
        assert rec.cantidad_recomendada == 0
        assert rec.prioridad == PrioridadAbastecimiento.SIN_COMPRA
        assert rec.costo_unitario_cop is None
        assert rec.inversion_cop == 0
        assert CodigoAlerta.COSTO_DESCONOCIDO not in _alert_codes(rec)


def test_producto_26_bodega_104_niveles_nulos_usa_respaldo_y_alerta(
    rec_por_par_14d: dict[tuple[int, int], RecomendacionAbastecimiento],
) -> None:
    """Producto 26 / Bodega 104: niveles nulos -> respaldo ceil(demanda_diaria * dias_reposicion)."""
    rec = rec_por_par_14d[(26, 104)]
    d = rec.desglose

    assert d.existencia_vital is None
    assert d.existencia_minima is None
    assert d.existencia_seguridad_configurada is None
    assert d.existencia_maxima is None
    assert d.dias_reposicion == 2
    assert d.demanda_diaria_promedio is not None

    esperado_seguridad = math.ceil(round(d.demanda_diaria_promedio * d.dias_reposicion, 6))
    assert d.stock_seguridad_aplicado == esperado_seguridad == 9
    assert CodigoAlerta.NIVEL_NO_CONFIGURADO in _alert_codes(rec)


# ---------------------------------------------------------------------------
# 3. Cobertura de ventas, historial corto y exclusión de productos
# ---------------------------------------------------------------------------


def test_exclusion_sin_cobertura_del_denominador_en_libano_y_garagoa(
    dataset: DatasetSIRUMBA,
) -> None:
    """Los días SIN_COBERTURA (Líbano 2 días, Garagoa 1 día) se excluyen del denominador."""
    for bodega_id, obs_esperados, sin_cob_esperados in ((101, 88, 2), (103, 89, 1)):
        bodega = dataset.bodegas_por_id[bodega_id]
        ventas_par = [
            v
            for v in dataset.ventas_diarias
            if v.producto_id == 1 and v.bodega_id == bodega_id
        ]
        res = calculate_demand(
            producto_id=1,
            bodega=bodega,
            ventas_par=ventas_par,
            fecha_corte=dataset.metadatos.fecha_corte,
            horizonte_dias=14,
        )

        total_obs = sum(
            v.unidades_vendidas
            for v in ventas_par
            if v.estado_dato == EstadoDatoVenta.OBSERVADA and v.unidades_vendidas is not None
        )
        assert res.dias_observados == obs_esperados
        assert res.dias_sin_cobertura == sin_cob_esperados
        assert res.unidades_observadas_total == total_obs
        assert res.demanda_diaria_promedio == round(total_obs / obs_esperados, 4)
        # No equivale a dividir entre los 90 días calendario
        assert res.demanda_diaria_promedio != round(total_obs / 90, 4)


def test_producto_30_historial_corto_excluye_previo_alta_y_sin_cobertura(
    rec_por_par_14d: dict[tuple[int, int], RecomendacionAbastecimiento],
) -> None:
    """Producto 30 tiene 14 días OBSERVADA en tiendas (excluyendo PREVIO_ALTA y SIN_COBERTURA)."""
    esperado_por_bodega = {
        101: (14, 74, 2),
        102: (14, 76, 0),
        103: (14, 75, 1),
        104: (14, 76, 0),
    }

    for bodega_id, (obs, prev_alta, sin_cob) in esperado_por_bodega.items():
        rec = rec_por_par_14d[(30, bodega_id)]
        d = rec.desglose

        assert d.metodo_demanda == "PROMEDIO_SIMPLE_CORTO"
        assert d.dias_observados == obs
        assert d.dias_excluidos_previo_alta == prev_alta
        assert d.dias_excluidos_sin_cobertura == sin_cob
        assert CodigoAlerta.HISTORIAL_CORTO in _alert_codes(rec)
        assert d.demanda_diaria_promedio is not None
        assert rec.demanda_estimada == round(d.demanda_diaria_promedio * 14, 2)


def test_productos_28_y_29_excluidos_del_calculo_y_reportados(
    plan_9001_14d: ResumenAbastecimiento,
) -> None:
    """Productos 28 (sin control de inventario) y 29 (inactivo) quedan excluidos con trazabilidad."""
    productos_en_recomendaciones = {r.producto_id for r in plan_9001_14d.recomendaciones}
    assert 28 not in productos_en_recomendaciones
    assert 29 not in productos_en_recomendaciones

    excluidos_por_id = {e.producto_id: e for e in plan_9001_14d.productos_excluidos}
    assert set(excluidos_por_id.keys()) == {28, 29}

    assert excluidos_por_id[28].activo is True
    assert excluidos_por_id[28].controla_inventario is False
    assert "control de inventario" in excluidos_por_id[28].motivo.lower()

    assert excluidos_por_id[29].activo is False
    assert excluidos_por_id[29].controla_inventario is True
    assert "inactivo" in excluidos_por_id[29].motivo.lower()


# ---------------------------------------------------------------------------
# 4. Bodega de Distribución (105) separada de las tiendas
# ---------------------------------------------------------------------------


def test_bodega_105_separada_de_tiendas_y_evaluada_por_niveles(
    dataset: DatasetSIRUMBA,
    plan_9001_14d: ResumenAbastecimiento,
    rec_por_par_14d: dict[tuple[int, int], RecomendacionAbastecimiento],
) -> None:
    """Bodega 105 no suma su inventario a las tiendas y se evalúa aparte contra sus niveles."""
    recs_105 = [r for r in plan_9001_14d.recomendaciones if r.bodega_id == 105]
    assert len(recs_105) == 28

    for rec in recs_105:
        assert rec.tipo_bodega == TipoBodega.DISTRIBUCION
        assert rec.demanda_estimada is None
        assert rec.desglose.metodo_demanda == "BODEGA_DISTRIBUCION_SIN_VENTAS"
        assert CodigoAlerta.BODEGA_DISTRIBUCION_SIN_VENTAS_DIRECTAS in _alert_codes(rec)

    # Producto 18 en Bodega 105 está bajo existencia_minima (11 < 14) -> repone hasta 14 + 9 = 23
    rec_18_105 = rec_por_par_14d[(18, 105)]
    assert rec_18_105.disponibilidad_real == 11
    assert rec_18_105.desglose.existencia_minima == 14
    assert rec_18_105.desglose.existencia_seguridad_configurada == 9
    assert rec_18_105.desglose.stock_objetivo == 23.0
    assert rec_18_105.cantidad_recomendada == 12
    assert rec_18_105.prioridad == PrioridadAbastecimiento.ALTA

    # Confirmar que el stock de Bodega 105 NO se suma a una tienda agotada (ej. Prod 12 en Bod 103)
    ex_12_105 = next(
        e for e in dataset.producto_existencias if e.producto_id == 12 and e.bodega_id == 105
    )
    assert ex_12_105.cantidad - ex_12_105.cantidad_reservada > 0
    assert rec_por_par_14d[(12, 103)].disponibilidad_real == 0


# ---------------------------------------------------------------------------
# 5. Compras pendientes: tránsito confiable, parciales, recibidas e incertidumbres
# ---------------------------------------------------------------------------


def test_compras_pendientes_parciales_recibidas_incertidumbres_y_descartes(
    dataset: DatasetSIRUMBA,
    rec_por_par_14d: dict[tuple[int, int], RecomendacionAbastecimiento],
) -> None:
    """Valida cada categoría de compras_pendientes en horizonte de 14 días."""
    corte = dataset.metadatos.fecha_corte
    _, fin_14 = validate_horizon_and_cutoff(corte, 14)

    def _eval_par(producto_id: int, bodega_id: int):
        compras = [
            c
            for c in dataset.compras_pendientes
            if c.producto_id == producto_id and c.bodega_id == bodega_id
        ]
        return evaluate_transit(
            producto_id=producto_id,
            bodega_id=bodega_id,
            compras_par=compras,
            fecha_corte=corte,
            fecha_fin_horizonte=fin_14,
        )

    # Parcial: Orden 2 (Prod 2 / Bod 103) -> 60 - 48 = 12 und.; Orden 3 CANCELADA ignorada; Orden 4 APROBADA alerta
    t_2_103 = _eval_par(2, 103)
    assert t_2_103.transito_confiable == 12
    assert t_2_103.lineas_estado_no_elegible_ignoradas == 1
    assert {u.codigo_alerta for u in t_2_103.incertidumbres} == {
        CodigoAlerta.ORDEN_APROBADA_NO_ENVIADA
    }
    assert rec_por_par_14d[(2, 103)].transito_confiable == 12
    assert CodigoAlerta.ORDEN_APROBADA_NO_ENVIADA in _alert_codes(rec_por_par_14d[(2, 103)])

    # Parcial: Orden 17 det 19 (Prod 1 / Bod 105) -> 240 - 48 = 192 und.
    t_1_105 = _eval_par(1, 105)
    assert t_1_105.transito_confiable == 192
    assert rec_por_par_14d[(1, 105)].transito_confiable == 192

    # Ya recibida: Orden 8 (Prod 13 / Bod 104, 24/24, fecha 2026-12-09) -> 0 und., sin falsa alerta vencida
    t_13_104 = _eval_par(13, 104)
    assert t_13_104.transito_confiable == 0
    assert t_13_104.lineas_recibidas_ignoradas == 1
    assert t_13_104.alertas == ()
    assert CodigoAlerta.ENTREGA_VENCIDA not in _alert_codes(rec_por_par_14d[(13, 104)])

    # Vencida: Orden 6 (Prod 9 / Bod 102, 2026-12-08) -> 0 tránsito + ENTREGA_VENCIDA
    assert rec_por_par_14d[(9, 102)].transito_confiable == 0
    assert CodigoAlerta.ENTREGA_VENCIDA in _alert_codes(rec_por_par_14d[(9, 102)])

    # Sin fecha: Orden 7 (Prod 11 / Bod 101) -> 0 tránsito + ENTREGA_SIN_FECHA
    assert rec_por_par_14d[(11, 101)].transito_confiable == 0
    assert CodigoAlerta.ENTREGA_SIN_FECHA in _alert_codes(rec_por_par_14d[(11, 101)])

    # Fuera de horizonte (H=14): Orden 5 (Prod 4 / Bod 104, 2026-12-30) y Orden 27 (Prod 10 / Bod 102, 2026-12-27)
    for par in ((4, 104), (10, 102)):
        assert rec_por_par_14d[par].transito_confiable == 0
        assert CodigoAlerta.ENTREGA_FUERA_HORIZONTE in _alert_codes(rec_por_par_14d[par])

    # APROBADA no enviada en Bodega 105: Orden 21 (Prod 24 / Bod 105)
    assert rec_por_par_14d[(24, 105)].transito_confiable == 0
    assert CodigoAlerta.ORDEN_APROBADA_NO_ENVIADA in _alert_codes(rec_por_par_14d[(24, 105)])

    # Descarte de estados BORRADOR (OC #9), PENDIENTE_APROBACION (OC #10), RECHAZADA (OC #11) y CANCELADA (OC #28)
    for par in ((14, 102), (15, 103), (16, 101), (11, 105)):
        t_res = _eval_par(*par)
        assert t_res.transito_confiable == 0
        assert t_res.lineas_estado_no_elegible_ignoradas >= 1
        assert t_res.incertidumbres == ()
        assert t_res.alertas == ()


# ---------------------------------------------------------------------------
# 6. Restricciones comerciales: mínimo y múltiplo de compra
# ---------------------------------------------------------------------------


def test_respeto_estricto_cantidad_minima_y_multiplo_compra(
    dataset: DatasetSIRUMBA,
    plan_9001_14d: ResumenAbastecimiento,
) -> None:
    """Toda recomendación > 0 respeta cantidad_minima_compra y multiplo_compra hacia arriba."""
    cond_por_prod = {c.producto_id: c for c in dataset.condiciones_compra if c.activo}

    recomendaciones_con_compra = [
        r for r in plan_9001_14d.recomendaciones if (r.cantidad_recomendada or 0) > 0
    ]
    assert len(recomendaciones_con_compra) == 79

    for rec in recomendaciones_con_compra:
        cond = cond_por_prod[rec.producto_id]
        assert rec.cantidad_recomendada is not None
        assert rec.desglose.necesidad_neta is not None
        assert rec.cantidad_recomendada >= cond.cantidad_minima_compra
        assert rec.cantidad_recomendada >= rec.desglose.necesidad_neta
        assert rec.cantidad_recomendada % cond.multiplo_compra == 0
        # Redondeo mínimo posible hacia arriba
        assert rec.cantidad_recomendada - cond.multiplo_compra < max(
            rec.desglose.necesidad_neta, cond.cantidad_minima_compra
        )


# ---------------------------------------------------------------------------
# 7. Horizonte configurable (H = 7, 14, 30) y validación defensiva
# ---------------------------------------------------------------------------


def test_horizonte_configurable_escala_demanda_y_actualiza_transito_en_h30(
    dataset: DatasetSIRUMBA,
) -> None:
    """Con H=7, 14 y 30 la demanda escala y en H=30 las órdenes del 27 y 30 dic entran en tránsito."""
    plan_7 = generate_replenishment_plan(dataset, usuario_id=9001, horizonte_dias=7)
    plan_14 = generate_replenishment_plan(dataset, usuario_id=9001, horizonte_dias=14)
    plan_30 = generate_replenishment_plan(dataset, usuario_id=9001, horizonte_dias=30)

    assert plan_7.fecha_inicio_horizonte == date(2026, 12, 11)
    assert plan_7.fecha_fin_horizonte == date(2026, 12, 17)
    assert plan_14.fecha_fin_horizonte == date(2026, 12, 24)
    assert plan_30.fecha_fin_horizonte == date(2027, 1, 9)

    p7 = {(r.producto_id, r.bodega_id): r for r in plan_7.recomendaciones}
    p14 = {(r.producto_id, r.bodega_id): r for r in plan_14.recomendaciones}
    p30 = {(r.producto_id, r.bodega_id): r for r in plan_30.recomendaciones}

    # La demanda proyectada en tiendas comerciales escala estrictamente con H
    for par in ((1, 101), (2, 102), (30, 104)):
        d7 = p7[par].demanda_estimada
        d14 = p14[par].demanda_estimada
        d30 = p30[par].demanda_estimada
        assert d7 is not None and d14 is not None and d30 is not None
        assert d7 < d14 < d30

    # Orden 5 (Prod 4 / Bod 104, 24 und., llega 2026-12-30) pasa a tránsito confiable en H=30
    assert p14[(4, 104)].transito_confiable == 0
    assert CodigoAlerta.ENTREGA_FUERA_HORIZONTE in _alert_codes(p14[(4, 104)])
    assert p30[(4, 104)].transito_confiable == 24
    assert CodigoAlerta.ENTREGA_FUERA_HORIZONTE not in _alert_codes(p30[(4, 104)])

    # Orden 27 (Prod 10 / Bod 102, 36 und., llega 2026-12-27) pasa a tránsito confiable en H=30
    assert p14[(10, 102)].transito_confiable == 0
    assert CodigoAlerta.ENTREGA_FUERA_HORIZONTE in _alert_codes(p14[(10, 102)])
    assert p30[(10, 102)].transito_confiable == 36
    assert CodigoAlerta.ENTREGA_FUERA_HORIZONTE not in _alert_codes(p30[(10, 102)])


@pytest.mark.parametrize("horizonte_invalido", [0, -1, -14, 366, 1000, True, False])
def test_validacion_defensiva_horizonte_invalido(
    dataset: DatasetSIRUMBA,
    horizonte_invalido: int,
) -> None:
    """Horizontes fuera de [1, 365] o booleanos deben rechazarse con ValueError."""
    with pytest.raises(ValueError):
        generate_replenishment_plan(
            dataset, usuario_id=9001, horizonte_dias=horizonte_invalido
        )


def test_alerta_supera_stock_maximo_distingue_horizonte_vs_multiplo_comercial(
    dataset: DatasetSIRUMBA,
    plan_9001_14d: ResumenAbastecimiento,
) -> None:
    """Distingue cuando el exceso sobre existencia_maxima viene del lote vs. del horizonte."""
    flagged_14 = [
        r
        for r in plan_9001_14d.recomendaciones
        if CodigoAlerta.SUPERA_STOCK_MAXIMO_POR_MULTIPLO in _alert_codes(r)
    ]

    caso_solo_multiplo = next(
        r
        for r in flagged_14
        if r.desglose.stock_objetivo is not None
        and r.desglose.existencia_maxima is not None
        and r.desglose.stock_objetivo <= r.desglose.existencia_maxima
    )
    alerta_mult = next(
        a
        for a in caso_solo_multiplo.alertas
        if a.codigo == CodigoAlerta.SUPERA_STOCK_MAXIMO_POR_MULTIPLO
    )
    assert "restricciones comerciales" in alerta_mult.mensaje.lower()
    assert "ya supera existencia_maxima" not in alerta_mult.mensaje.lower()
    assert "mínimo/lote del proveedor" in caso_solo_multiplo.justificacion.lower()

    plan_30 = generate_replenishment_plan(dataset, usuario_id=9001, horizonte_dias=30)
    caso_horizonte = next(
        r
        for r in plan_30.recomendaciones
        if CodigoAlerta.SUPERA_STOCK_MAXIMO_POR_MULTIPLO in _alert_codes(r)
        and r.desglose.stock_objetivo is not None
        and r.desglose.existencia_maxima is not None
        and r.desglose.stock_objetivo > r.desglose.existencia_maxima
    )
    alerta_hor = next(
        a
        for a in caso_horizonte.alertas
        if a.codigo == CodigoAlerta.SUPERA_STOCK_MAXIMO_POR_MULTIPLO
    )
    assert "horizonte de 30 días" in alerta_hor.mensaje.lower()
    assert "ya supera existencia_maxima" in alerta_hor.mensaje.lower()
    assert "horizonte de 30 días" in caso_horizonte.justificacion.lower()


@pytest.mark.parametrize(
    "fecha_invalida",
    ["2026-12-10", datetime(2026, 12, 10, 23, 59, 59), 20261210],
)
def test_validacion_defensiva_fecha_corte_invalida(
    dataset: DatasetSIRUMBA,
    fecha_invalida: object,
) -> None:
    """Una fecha_corte con tipo inválido debe rechazarse con ValueError."""
    with pytest.raises(ValueError):
        generate_replenishment_plan(
            dataset,
            usuario_id=9001,
            horizonte_dias=14,
            fecha_corte=fecha_invalida,  # type: ignore[arg-type]
        )
