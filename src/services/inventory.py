"""Evaluación de disponibilidad real de inventario al corte por producto y bodega."""

from __future__ import annotations

from src.domain.enums import CodigoAlerta
from src.domain.models import AlertaAbastecimiento, ProductoExistencia
from src.domain.results import ResultadoInventario


def evaluate_inventory(
    *,
    producto_id: int,
    bodega_id: int,
    existencia: ProductoExistencia | None,
) -> ResultadoInventario:
    """Determina la disponibilidad real de un par exacto (producto_id, bodega_id).

    Reglas:
    - Evalúa exclusivamente el registro de esa bodega (nunca suma inventario de otra bodega,
      incluida la Bodega de Distribución 105).
    - Si no existe fila -> ``disponibilidad_real = None`` + ``STOCK_DESCONOCIDO`` (no asumir 0).
    - Si ``cantidad_reservada > cantidad`` -> ``disponibilidad_real = None`` +
      ``INCONSISTENCIA_RESERVA_SUPERA_SALDO``.
    - En caso normal -> ``disponibilidad_real = cantidad - cantidad_reservada``
      (incluyendo el caso válido donde ``cantidad == cantidad_reservada`` -> 0).
    """
    if existencia is None:
        alerta = AlertaAbastecimiento(
            codigo=CodigoAlerta.STOCK_DESCONOCIDO,
            mensaje=(
                f"No existe registro de existencia para producto {producto_id} en bodega "
                f"{bodega_id}; el saldo es desconocido y no se asume cero."
            ),
        )
        return ResultadoInventario(
            producto_id=producto_id,
            bodega_id=bodega_id,
            registro_encontrado=False,
            cantidad_fisica=None,
            cantidad_reservada=None,
            disponibilidad_real=None,
            es_inconsistente=False,
            alertas=(alerta,),
        )

    if existencia.cantidad_reservada > existencia.cantidad:
        alerta = AlertaAbastecimiento(
            codigo=CodigoAlerta.INCONSISTENCIA_RESERVA_SUPERA_SALDO,
            mensaje=(
                f"Inconsistencia de inventario en bodega {bodega_id}: la cantidad reservada "
                f"({existencia.cantidad_reservada}) supera el saldo físico ({existencia.cantidad}). "
                "Disponibilidad no fiable."
            ),
        )
        return ResultadoInventario(
            producto_id=producto_id,
            bodega_id=bodega_id,
            registro_encontrado=True,
            cantidad_fisica=existencia.cantidad,
            cantidad_reservada=existencia.cantidad_reservada,
            disponibilidad_real=None,
            es_inconsistente=True,
            alertas=(alerta,),
        )

    disponibilidad = existencia.cantidad - existencia.cantidad_reservada
    return ResultadoInventario(
        producto_id=producto_id,
        bodega_id=bodega_id,
        registro_encontrado=True,
        cantidad_fisica=existencia.cantidad,
        cantidad_reservada=existencia.cantidad_reservada,
        disponibilidad_real=disponibilidad,
        es_inconsistente=False,
        alertas=(),
    )
