"""Serializadores de presentación (JSON y CSV UTF-8 BOM) para la API REST."""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from typing import Any

from src.domain.enums import CodigoAlerta, PrioridadAbastecimiento
from src.domain.models import Bodega, Sede
from src.domain.results import RecomendacionAbastecimiento, ResumenAbastecimiento

CSV_COLUMNS: tuple[str, ...] = (
    "prioridad",
    "sede_id",
    "sede_codigo",
    "sede_nombre",
    "bodega_id",
    "bodega_codigo",
    "tipo_bodega",
    "producto_id",
    "producto_codigo",
    "producto_nombre",
    "grupo_inventario",
    "marca",
    "proveedor_nombre",
    "metodo_demanda",
    "dias_observados",
    "demanda_estimada",
    "cantidad_fisica",
    "cantidad_reservada",
    "disponibilidad_real",
    "transito_confiable",
    "stock_seguridad_aplicado",
    "necesidad_neta",
    "cantidad_minima_compra",
    "multiplo_compra",
    "cantidad_recomendada",
    "costo_unitario_cop",
    "inversion_cop",
    "dias_cobertura_actual",
    "alertas",
    "justificacion",
)


def filter_recommendations(
    recomendaciones: Sequence[RecomendacionAbastecimiento],
    *,
    prioridad: PrioridadAbastecimiento | None = None,
    solo_con_compra: bool = False,
    solo_alertas: bool = False,
) -> list[RecomendacionAbastecimiento]:
    """Aplica filtros de vista sobre recomendaciones ya emitidas por el motor."""
    resultado: list[RecomendacionAbastecimiento] = []
    for rec in recomendaciones:
        if prioridad is not None and rec.prioridad != prioridad:
            continue
        if solo_con_compra and (
            rec.cantidad_recomendada is None or rec.cantidad_recomendada <= 0
        ):
            continue
        if solo_alertas and not rec.alertas:
            continue
        resultado.append(rec)
    return resultado


def serialize_sede(
    sede: Sede,
    bodegas: Sequence[Bodega] = (),
) -> dict[str, Any]:
    """Serializa una sede con sus colores oficiales y bodegas asociadas por sede_id."""
    data: dict[str, Any] = {
        "id": sede.id,
        "codigo": sede.codigo,
        "nombre": sede.nombre,
        "color_identidad": sede.color_identidad,
        "color_texto": sede.color_texto,
        "zona_horaria": sede.zona_horaria,
        "activa": sede.activa,
    }
    if bodegas:
        data["bodegas"] = [
            {
                "id": b.id,
                "sede_id": b.sede_id,
                "codigo": b.codigo,
                "nombre": b.nombre,
                "tipo_bodega": b.tipo_bodega.value,
                "permite_ventas": b.permite_ventas,
            }
            for b in bodegas
        ]
    return data


def serialize_recommendation(rec: RecomendacionAbastecimiento) -> dict[str, Any]:
    """Convierte una recomendación del dominio en dict JSON auditable."""
    d = rec.desglose
    return {
        "sede_id": rec.sede_id,
        "sede_codigo": rec.sede_codigo,
        "sede_nombre": rec.sede_nombre,
        "sede_color_identidad": rec.sede_color_identidad,
        "sede_color_texto": rec.sede_color_texto,
        "bodega_id": rec.bodega_id,
        "bodega_codigo": rec.bodega_codigo,
        "bodega_nombre": rec.bodega_nombre,
        "tipo_bodega": rec.tipo_bodega.value,
        "producto_id": rec.producto_id,
        "producto_codigo": rec.producto_codigo,
        "producto_nombre": rec.producto_nombre,
        "grupo_inventario": rec.grupo_inventario,
        "marca": rec.marca,
        "unidad_etiqueta": rec.unidad_etiqueta,
        "proveedor_id": rec.proveedor_id,
        "proveedor_nombre": rec.proveedor_nombre,
        "prioridad": rec.prioridad.value,
        "demanda_estimada": rec.demanda_estimada,
        "disponibilidad_real": rec.disponibilidad_real,
        "transito_confiable": rec.transito_confiable,
        "cantidad_recomendada": rec.cantidad_recomendada,
        "costo_unitario_cop": rec.costo_unitario_cop,
        "inversion_cop": rec.inversion_cop,
        "alertas": [
            {"codigo": a.codigo.value, "mensaje": a.mensaje} for a in rec.alertas
        ],
        "justificacion": rec.justificacion,
        "desglose": {
            "horizonte_dias": d.horizonte_dias,
            "fecha_corte": d.fecha_corte.isoformat(),
            "fecha_inicio_horizonte": d.fecha_inicio_horizonte.isoformat(),
            "fecha_fin_horizonte": d.fecha_fin_horizonte.isoformat(),
            "metodo_demanda": d.metodo_demanda,
            "dias_observados": d.dias_observados,
            "dias_excluidos_sin_cobertura": d.dias_excluidos_sin_cobertura,
            "dias_excluidos_previo_alta": d.dias_excluidos_previo_alta,
            "dias_excluidos_no_aplica": d.dias_excluidos_no_aplica,
            "demanda_diaria_promedio": d.demanda_diaria_promedio,
            "demanda_estimada": d.demanda_estimada,
            "cantidad_fisica": d.cantidad_fisica,
            "cantidad_reservada": d.cantidad_reservada,
            "disponibilidad_real": d.disponibilidad_real,
            "transito_confiable": d.transito_confiable,
            "disponibilidad_con_transito": d.disponibilidad_con_transito,
            "dias_cobertura_actual": d.dias_cobertura_actual,
            "existencia_vital": d.existencia_vital,
            "existencia_minima": d.existencia_minima,
            "existencia_seguridad_configurada": d.existencia_seguridad_configurada,
            "existencia_maxima": d.existencia_maxima,
            "dias_reposicion": d.dias_reposicion,
            "stock_seguridad_aplicado": d.stock_seguridad_aplicado,
            "stock_objetivo": d.stock_objetivo,
            "necesidad_bruta": d.necesidad_bruta,
            "necesidad_neta": d.necesidad_neta,
            "cantidad_minima_compra": d.cantidad_minima_compra,
            "multiplo_compra": d.multiplo_compra,
            "cantidad_recomendada": d.cantidad_recomendada,
            "costo_unitario_cop": d.costo_unitario_cop,
            "inversion_cop": d.inversion_cop,
            "stock_proyectado_post_compra": d.stock_proyectado_post_compra,
        },
    }


def build_kpi_summary(
    resumen: ResumenAbastecimiento,
    filtradas: Sequence[RecomendacionAbastecimiento],
) -> dict[str, Any]:
    """Construye el resumen KPI para los registros devueltos por la consulta."""
    conteo_prio = {p.value: 0 for p in PrioridadAbastecimiento}
    for rec in filtradas:
        conteo_prio[rec.prioridad.value] += 1

    inversion_conocida = sum(
        rec.inversion_cop
        for rec in filtradas
        if rec.inversion_cop is not None and (rec.cantidad_recomendada or 0) > 0
    )
    items_con_compra = sum(
        1 for rec in filtradas if (rec.cantidad_recomendada or 0) > 0
    )
    items_costo_desconocido = sum(
        1
        for rec in filtradas
        if any(a.codigo == CodigoAlerta.COSTO_DESCONOCIDO for a in rec.alertas)
    )
    items_con_alertas = sum(1 for rec in filtradas if rec.alertas)

    return {
        "total_pares_evaluados": resumen.total_pares_evaluados,
        "total_mostrados": len(filtradas),
        "total_recomendaciones_compra": items_con_compra,
        "conteo_por_prioridad": conteo_prio,
        "criticos_y_revision": (
            conteo_prio[PrioridadAbastecimiento.CRITICA.value]
            + conteo_prio[PrioridadAbastecimiento.REQUIERE_REVISION.value]
        ),
        "inversion_total_conocida_cop": inversion_conocida,
        "items_con_costo_desconocido": items_costo_desconocido,
        "items_con_alertas": items_con_alertas,
    }


def serialize_csv_utf8_bom(
    recomendaciones: Sequence[RecomendacionAbastecimiento],
    *,
    formato_excel: bool = False,
) -> bytes:
    """Genera un archivo CSV UTF-8 con BOM listo para descarga directa.

    Por defecto utiliza coma (``,``). Si ``formato_excel=True``, usa punto y coma
    (``;``) con entrecomillado estándar para compatibilidad con Microsoft Excel
    en español/Colombia.
    """
    delimiter = ";" if formato_excel else ","
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=CSV_COLUMNS,
        delimiter=delimiter,
        lineterminator="\n",
    )
    writer.writeheader()

    for rec in recomendaciones:
        d = rec.desglose
        writer.writerow(
            {
                "prioridad": rec.prioridad.value,
                "sede_id": rec.sede_id,
                "sede_codigo": rec.sede_codigo,
                "sede_nombre": rec.sede_nombre,
                "bodega_id": rec.bodega_id,
                "bodega_codigo": rec.bodega_codigo,
                "tipo_bodega": rec.tipo_bodega.value,
                "producto_id": rec.producto_id,
                "producto_codigo": rec.producto_codigo,
                "producto_nombre": rec.producto_nombre,
                "grupo_inventario": rec.grupo_inventario,
                "marca": rec.marca,
                "proveedor_nombre": rec.proveedor_nombre or "",
                "metodo_demanda": d.metodo_demanda,
                "dias_observados": d.dias_observados,
                "demanda_estimada": (
                    f"{rec.demanda_estimada:.2f}"
                    if rec.demanda_estimada is not None
                    else ""
                ),
                "cantidad_fisica": (
                    d.cantidad_fisica if d.cantidad_fisica is not None else ""
                ),
                "cantidad_reservada": (
                    d.cantidad_reservada if d.cantidad_reservada is not None else ""
                ),
                "disponibilidad_real": (
                    rec.disponibilidad_real
                    if rec.disponibilidad_real is not None
                    else ""
                ),
                "transito_confiable": rec.transito_confiable,
                "stock_seguridad_aplicado": (
                    d.stock_seguridad_aplicado
                    if d.stock_seguridad_aplicado is not None
                    else ""
                ),
                "necesidad_neta": (
                    d.necesidad_neta if d.necesidad_neta is not None else ""
                ),
                "cantidad_minima_compra": (
                    d.cantidad_minima_compra
                    if d.cantidad_minima_compra is not None
                    else ""
                ),
                "multiplo_compra": (
                    d.multiplo_compra if d.multiplo_compra is not None else ""
                ),
                "cantidad_recomendada": (
                    rec.cantidad_recomendada
                    if rec.cantidad_recomendada is not None
                    else ""
                ),
                "costo_unitario_cop": (
                    rec.costo_unitario_cop if rec.costo_unitario_cop is not None else ""
                ),
                "inversion_cop": (
                    rec.inversion_cop if rec.inversion_cop is not None else ""
                ),
                "dias_cobertura_actual": (
                    f"{d.dias_cobertura_actual:.2f}"
                    if d.dias_cobertura_actual is not None
                    else ""
                ),
                "alertas": "; ".join(a.codigo.value for a in rec.alertas),
                "justificacion": rec.justificacion,
            }
        )

    return ("\ufeff" + buffer.getvalue()).encode("utf-8")
