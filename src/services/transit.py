"""Análisis de compras pendientes: tránsito confiable e incertidumbres operativas."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

from src.domain.enums import CodigoAlerta, EstadoOrdenCompra
from src.domain.models import AlertaAbastecimiento, CompraPendiente
from src.domain.results import (
    DetalleTransitoConfiable,
    DetalleTransitoIncertidumbre,
    ResultadoTransito,
)

_ESTADOS_IGNORADOS: frozenset[EstadoOrdenCompra] = frozenset(
    {
        EstadoOrdenCompra.BORRADOR,
        EstadoOrdenCompra.PENDIENTE_APROBACION,
        EstadoOrdenCompra.RECHAZADA,
        EstadoOrdenCompra.CANCELADA,
    }
)


def evaluate_transit(
    *,
    producto_id: int,
    bodega_id: int,
    compras_par: Sequence[CompraPendiente],
    fecha_corte: date,
    fecha_fin_horizonte: date,
) -> ResultadoTransito:
    """Clasifica las líneas de ``compras_pendientes`` en tránsito confiable o incertidumbres.

    Reglas:
    - ``saldo_pendiente = cantidad_ordenada - cantidad_recibida``.
    - Solo ``estado == ENVIADA`` con ``saldo_pendiente > 0`` y
      ``fecha_corte < fecha_entrega_estimada <= fecha_fin_horizonte`` suma a ``transito_confiable``.
    - Líneas con ``saldo_pendiente <= 0`` ya fueron recibidas e incorporadas en el corte y no se suman.
    - Incertidumbres (NO se suman al tránsito confiable, pero emiten alerta):
      * ``ENVIADA`` con ``fecha_entrega_estimada <= fecha_corte`` -> ``ENTREGA_VENCIDA``.
      * ``ENVIADA`` con ``fecha_entrega_estimada is None`` -> ``ENTREGA_SIN_FECHA``.
      * ``ENVIADA`` con ``fecha_entrega_estimada > fecha_fin_horizonte`` -> ``ENTREGA_FUERA_HORIZONTE``.
      * ``APROBADA`` con ``saldo_pendiente > 0`` -> ``ORDEN_APROBADA_NO_ENVIADA``.
    - Estados ``BORRADOR``, ``PENDIENTE_APROBACION``, ``RECHAZADA`` y ``CANCELADA`` se ignoran.
    """
    transito_confiable = 0
    lineas_confiables: list[DetalleTransitoConfiable] = []
    incertidumbres: list[DetalleTransitoIncertidumbre] = []
    alertas: list[AlertaAbastecimiento] = []
    recibidas_ignoradas = 0
    no_elegibles_ignoradas = 0

    for linea in compras_par:
        if linea.estado in _ESTADOS_IGNORADOS:
            no_elegibles_ignoradas += 1
            continue

        saldo_pendiente = linea.cantidad_ordenada - linea.cantidad_recibida
        if saldo_pendiente <= 0:
            recibidas_ignoradas += 1
            continue

        if linea.estado == EstadoOrdenCompra.APROBADA:
            msg = (
                f"Orden {linea.orden_id} (detalle {linea.orden_detalle_id}) está APROBADA "
                f"con saldo pendiente de {saldo_pendiente} und., pero aún no ha sido ENVIADA al proveedor."
            )
            incertidumbres.append(
                DetalleTransitoIncertidumbre(
                    orden_id=linea.orden_id,
                    orden_detalle_id=linea.orden_detalle_id,
                    estado=linea.estado,
                    fecha_entrega_estimada=linea.fecha_entrega_estimada,
                    cantidad_ordenada=linea.cantidad_ordenada,
                    cantidad_recibida=linea.cantidad_recibida,
                    saldo_pendiente=saldo_pendiente,
                    codigo_alerta=CodigoAlerta.ORDEN_APROBADA_NO_ENVIADA,
                    mensaje=msg,
                )
            )
            alertas.append(
                AlertaAbastecimiento(
                    codigo=CodigoAlerta.ORDEN_APROBADA_NO_ENVIADA,
                    mensaje=msg,
                )
            )
            continue

        # Estado ENVIADA con saldo_pendiente > 0
        if linea.fecha_entrega_estimada is None:
            msg = (
                f"Orden ENVIADA {linea.orden_id} (detalle {linea.orden_detalle_id}) por "
                f"{saldo_pendiente} und. no tiene fecha de entrega estimada; no se suma al tránsito confiable."
            )
            incertidumbres.append(
                DetalleTransitoIncertidumbre(
                    orden_id=linea.orden_id,
                    orden_detalle_id=linea.orden_detalle_id,
                    estado=linea.estado,
                    fecha_entrega_estimada=None,
                    cantidad_ordenada=linea.cantidad_ordenada,
                    cantidad_recibida=linea.cantidad_recibida,
                    saldo_pendiente=saldo_pendiente,
                    codigo_alerta=CodigoAlerta.ENTREGA_SIN_FECHA,
                    mensaje=msg,
                )
            )
            alertas.append(
                AlertaAbastecimiento(
                    codigo=CodigoAlerta.ENTREGA_SIN_FECHA,
                    mensaje=msg,
                )
            )
            continue

        if linea.fecha_entrega_estimada <= fecha_corte:
            msg = (
                f"Orden ENVIADA {linea.orden_id} (detalle {linea.orden_detalle_id}) por "
                f"{saldo_pendiente} und. tiene fecha estimada vencida ({linea.fecha_entrega_estimada.isoformat()} "
                f"<= corte {fecha_corte.isoformat()}); no se suma al tránsito confiable."
            )
            incertidumbres.append(
                DetalleTransitoIncertidumbre(
                    orden_id=linea.orden_id,
                    orden_detalle_id=linea.orden_detalle_id,
                    estado=linea.estado,
                    fecha_entrega_estimada=linea.fecha_entrega_estimada,
                    cantidad_ordenada=linea.cantidad_ordenada,
                    cantidad_recibida=linea.cantidad_recibida,
                    saldo_pendiente=saldo_pendiente,
                    codigo_alerta=CodigoAlerta.ENTREGA_VENCIDA,
                    mensaje=msg,
                )
            )
            alertas.append(
                AlertaAbastecimiento(
                    codigo=CodigoAlerta.ENTREGA_VENCIDA,
                    mensaje=msg,
                )
            )
            continue

        if linea.fecha_entrega_estimada > fecha_fin_horizonte:
            msg = (
                f"Orden ENVIADA {linea.orden_id} (detalle {linea.orden_detalle_id}) por "
                f"{saldo_pendiente} und. llega fuera del horizonte ({linea.fecha_entrega_estimada.isoformat()} "
                f"> {fecha_fin_horizonte.isoformat()}); no se suma al tránsito confiable."
            )
            incertidumbres.append(
                DetalleTransitoIncertidumbre(
                    orden_id=linea.orden_id,
                    orden_detalle_id=linea.orden_detalle_id,
                    estado=linea.estado,
                    fecha_entrega_estimada=linea.fecha_entrega_estimada,
                    cantidad_ordenada=linea.cantidad_ordenada,
                    cantidad_recibida=linea.cantidad_recibida,
                    saldo_pendiente=saldo_pendiente,
                    codigo_alerta=CodigoAlerta.ENTREGA_FUERA_HORIZONTE,
                    mensaje=msg,
                )
            )
            alertas.append(
                AlertaAbastecimiento(
                    codigo=CodigoAlerta.ENTREGA_FUERA_HORIZONTE,
                    mensaje=msg,
                )
            )
            continue

        # Tránsito confiable: fecha_corte < fecha_entrega_estimada <= fecha_fin_horizonte
        transito_confiable += saldo_pendiente
        lineas_confiables.append(
            DetalleTransitoConfiable(
                orden_id=linea.orden_id,
                orden_detalle_id=linea.orden_detalle_id,
                fecha_entrega_estimada=linea.fecha_entrega_estimada,
                cantidad_ordenada=linea.cantidad_ordenada,
                cantidad_recibida=linea.cantidad_recibida,
                saldo_pendiente=saldo_pendiente,
            )
        )

    return ResultadoTransito(
        producto_id=producto_id,
        bodega_id=bodega_id,
        transito_confiable=transito_confiable,
        lineas_confiables=tuple(lineas_confiables),
        incertidumbres=tuple(incertidumbres),
        lineas_recibidas_ignoradas=recibidas_ignoradas,
        lineas_estado_no_elegible_ignoradas=no_elegibles_ignoradas,
        alertas=tuple(alertas),
    )
