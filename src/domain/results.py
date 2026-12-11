"""Modelos inmutables de salida y auditoría para el motor de abastecimiento."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from src.domain.enums import (
    CodigoAlerta,
    EstadoOrdenCompra,
    PrioridadAbastecimiento,
    TipoBodega,
)
from src.domain.models import AlertaAbastecimiento, Bodega, Sede, UsuarioPrueba


@dataclass(frozen=True)
class ContextoAutorizacion:
    """Alcance resuelto y validado para el actor autenticado."""

    usuario: UsuarioPrueba
    sedes_autorizadas: tuple[Sede, ...]
    sedes_consultadas: tuple[Sede, ...]
    bodegas_consultadas: tuple[Bodega, ...]


@dataclass(frozen=True)
class ResultadoDemanda:
    """Resultado trazable de la estimación de demanda para un par producto/bodega."""

    producto_id: int
    bodega_id: int
    horizonte_dias: int
    fecha_inicio_horizonte: date
    fecha_fin_horizonte: date
    metodo: str
    dias_observados: int
    dias_sin_cobertura: int
    dias_previo_alta: int
    dias_no_aplica: int
    unidades_observadas_total: int
    demanda_diaria_promedio: float | None
    demanda_estimada: float | None
    promedios_por_dia_semana: dict[str, float] | None
    alertas: tuple[AlertaAbastecimiento, ...]


@dataclass(frozen=True)
class ResultadoInventario:
    """Resultado de evaluación de existencias físicas y reservadas al corte."""

    producto_id: int
    bodega_id: int
    registro_encontrado: bool
    cantidad_fisica: int | None
    cantidad_reservada: int | None
    disponibilidad_real: int | None
    es_inconsistente: bool
    alertas: tuple[AlertaAbastecimiento, ...]


@dataclass(frozen=True)
class DetalleTransitoConfiable:
    """Línea de orden ENVIADA con saldo pendiente dentro del horizonte."""

    orden_id: int
    orden_detalle_id: int
    fecha_entrega_estimada: date
    cantidad_ordenada: int
    cantidad_recibida: int
    saldo_pendiente: int


@dataclass(frozen=True)
class DetalleTransitoIncertidumbre:
    """Línea de compra pendiente que NO se suma al tránsito confiable por incertidumbre."""

    orden_id: int
    orden_detalle_id: int
    estado: EstadoOrdenCompra
    fecha_entrega_estimada: date | None
    cantidad_ordenada: int
    cantidad_recibida: int
    saldo_pendiente: int
    codigo_alerta: CodigoAlerta
    mensaje: str


@dataclass(frozen=True)
class ResultadoTransito:
    """Resultado consolidado de compras pendientes para un par producto/bodega."""

    producto_id: int
    bodega_id: int
    transito_confiable: int
    lineas_confiables: tuple[DetalleTransitoConfiable, ...]
    incertidumbres: tuple[DetalleTransitoIncertidumbre, ...]
    lineas_recibidas_ignoradas: int
    lineas_estado_no_elegible_ignoradas: int
    alertas: tuple[AlertaAbastecimiento, ...]


@dataclass(frozen=True)
class ProductoExcluido:
    """Registro trazable de un producto excluido de las recomendaciones de compra."""

    producto_id: int
    codigo: str
    nombre: str
    activo: bool
    controla_inventario: bool
    motivo: str


@dataclass(frozen=True)
class DesgloseNumerico:
    """Desglose numérico completo y auditable de una recomendación de abastecimiento."""

    horizonte_dias: int
    fecha_corte: date
    fecha_inicio_horizonte: date
    fecha_fin_horizonte: date
    metodo_demanda: str
    dias_observados: int
    dias_excluidos_sin_cobertura: int
    dias_excluidos_previo_alta: int
    dias_excluidos_no_aplica: int
    demanda_diaria_promedio: float | None
    demanda_estimada: float | None
    cantidad_fisica: int | None
    cantidad_reservada: int | None
    disponibilidad_real: int | None
    transito_confiable: int
    disponibilidad_con_transito: int | None
    dias_cobertura_actual: float | None
    existencia_vital: int | None
    existencia_minima: int | None
    existencia_seguridad_configurada: int | None
    existencia_maxima: int | None
    dias_reposicion: int
    stock_seguridad_aplicado: int | None
    stock_objetivo: float | None
    necesidad_bruta: float | None
    necesidad_neta: int | None
    cantidad_minima_compra: int | None
    multiplo_compra: int | None
    cantidad_recomendada: int | None
    costo_unitario_cop: int | None
    inversion_cop: int | None
    stock_proyectado_post_compra: int | None


@dataclass(frozen=True)
class RecomendacionAbastecimiento:
    """Recomendación auditable para un par (producto, bodega)."""

    sede_id: int
    sede_codigo: str
    sede_nombre: str
    sede_color_identidad: str
    sede_color_texto: str
    bodega_id: int
    bodega_codigo: str
    bodega_nombre: str
    tipo_bodega: TipoBodega
    producto_id: int
    producto_codigo: str
    producto_nombre: str
    grupo_inventario: str
    marca: str
    unidad_etiqueta: str
    proveedor_id: int | None
    proveedor_nombre: str | None
    prioridad: PrioridadAbastecimiento
    demanda_estimada: float | None
    disponibilidad_real: int | None
    transito_confiable: int
    cantidad_recomendada: int | None
    costo_unitario_cop: int | None
    inversion_cop: int | None
    alertas: tuple[AlertaAbastecimiento, ...]
    justificacion: str
    desglose: DesgloseNumerico


@dataclass(frozen=True)
class ResumenAbastecimiento:
    """Respuesta consolidada del motor de abastecimiento para un actor y horizonte."""

    usuario_id: int
    usuario_nombre: str
    fecha_corte: date
    fecha_inicio_horizonte: date
    fecha_fin_horizonte: date
    horizonte_dias: int
    sedes_consultadas: tuple[Sede, ...]
    bodegas_consultadas: tuple[Bodega, ...]
    total_pares_evaluados: int
    total_recomendaciones_compra: int
    conteo_por_prioridad: dict[str, int]
    inversion_total_conocida_cop: int
    items_con_costo_desconocido: int
    items_con_alertas: int
    recomendaciones: tuple[RecomendacionAbastecimiento, ...]
    productos_excluidos: tuple[ProductoExcluido, ...]
