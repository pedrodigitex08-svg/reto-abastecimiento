"""Enumeraciones del dominio de abastecimiento SIRUMBA."""

from __future__ import annotations

from enum import Enum


class PrioridadAbastecimiento(str, Enum):
    """Nivel de prioridad de abastecimiento ordenado de mayor a menor urgencia."""

    REQUIERE_REVISION = "REQUIERE_REVISION"
    CRITICA = "CRITICA"
    ALTA = "ALTA"
    MEDIA = "MEDIA"
    BAJA = "BAJA"
    SIN_COMPRA = "SIN_COMPRA"


class CodigoAlerta(str, Enum):
    """Códigos explícitos de alertas operativas, comerciales y de calidad de datos."""

    # Alertas de demanda e historial
    HISTORIAL_CORTO = "HISTORIAL_CORTO"
    SIN_HISTORIAL = "SIN_HISTORIAL"
    BODEGA_DISTRIBUCION_SIN_VENTAS_DIRECTAS = (
        "BODEGA_DISTRIBUCION_SIN_VENTAS_DIRECTAS"
    )

    # Alertas de existencias y disponibilidad
    STOCK_DESCONOCIDO = "STOCK_DESCONOCIDO"
    INCONSISTENCIA_RESERVA_SUPERA_SALDO = "INCONSISTENCIA_RESERVA_SUPERA_SALDO"

    # Alertas de compras pendientes y tránsito
    ENTREGA_VENCIDA = "ENTREGA_VENCIDA"
    ENTREGA_SIN_FECHA = "ENTREGA_SIN_FECHA"
    ENTREGA_FUERA_HORIZONTE = "ENTREGA_FUERA_HORIZONTE"
    ORDEN_APROBADA_NO_ENVIADA = "ORDEN_APROBADA_NO_ENVIADA"

    # Alertas de niveles, restricciones comerciales y costos
    NIVEL_NO_CONFIGURADO = "NIVEL_NO_CONFIGURADO"
    SUPERA_STOCK_MAXIMO_POR_MULTIPLO = "SUPERA_STOCK_MAXIMO_POR_MULTIPLO"
    COSTO_DESCONOCIDO = "COSTO_DESCONOCIDO"


class TipoBodega(str, Enum):
    """Clasificación funcional de una bodega en SIRUMBA."""

    VENTAS = "ventas"
    DISTRIBUCION = "distribucion"


class EstadoDatoVenta(str, Enum):
    """Estado de observabilidad de una fila en ventas_diarias."""

    OBSERVADA = "OBSERVADA"
    SIN_COBERTURA = "SIN_COBERTURA"
    PREVIO_ALTA = "PREVIO_ALTA"
    NO_APLICA = "NO_APLICA"


class EstadoCobertura(str, Enum):
    """Estado diario de cobertura de ventas por bodega."""

    OBSERVADA = "OBSERVADA"
    SIN_COBERTURA = "SIN_COBERTURA"
    NO_APLICA = "NO_APLICA"


class EstadoOrdenCompra(str, Enum):
    """Estados operativos de órdenes de compra en SIRUMBA."""

    BORRADOR = "BORRADOR"
    PENDIENTE_APROBACION = "PENDIENTE_APROBACION"
    APROBADA = "APROBADA"
    RECHAZADA = "RECHAZADA"
    ENVIADA = "ENVIADA"
    CANCELADA = "CANCELADA"


class EstadoVentaRecibo(str, Enum):
    """Estados operativos de recibos de venta locales."""

    BORRADOR = "BORRADOR"
    PENDIENTE = "PENDIENTE"
    EN_PREPARACION = "EN_PREPARACION"
    COMPLETADA = "COMPLETADA"
    PAGADO = "PAGADO"
    ENTREGADO = "ENTREGADO"
    ANULADO = "ANULADO"
