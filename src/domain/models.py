"""Modelos de entidades del dominio SIRUMBA."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from src.domain.enums import (
    CodigoAlerta,
    EstadoCobertura,
    EstadoDatoVenta,
    EstadoOrdenCompra,
    EstadoVentaRecibo,
    TipoBodega,
)


# ---------------------------------------------------------------------------
# Metadatos del conjunto de datos
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class DatasetMetadatos:
    proyecto: str
    naturaleza: str
    semilla: int
    fecha_corte: date
    fecha_inicio_ventas: date
    fecha_fin_ventas: date
    dias_historial: int
    zona_horaria: str
    moneda: str
    horizonte_ejemplo_dias: int
    fuente_ventas: str
    sistema_de_origen: str
    conteos: dict[str, int]


# ---------------------------------------------------------------------------
# A. Maestros
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Sede:
    id: int
    codigo: str
    nombre: str
    color_identidad: str
    color_texto: str
    zona_horaria: str
    activa: bool


@dataclass(frozen=True)
class Bodega:
    id: int
    sede_id: int
    codigo: str
    nombre: str
    tipo_bodega: TipoBodega
    controla_existencias: bool
    permite_ventas: bool
    activa: bool


@dataclass(frozen=True)
class GrupoInventario:
    id: int
    codigo: str
    nombre: str
    activo: bool


@dataclass(frozen=True)
class Marca:
    id: int
    nombre: str
    activa: bool


@dataclass(frozen=True)
class Producto:
    id: int
    codigo: str
    grupo_inventario_id: int
    marca_id: int
    nombre: str
    activo: bool
    controla_inventario: bool
    unidad_codigo: str
    unidad_nombre: str
    unidad_etiqueta: str
    created_at: datetime


@dataclass(frozen=True)
class Tercero:
    id: int
    nombre: str
    tipo_entidad: str


@dataclass(frozen=True)
class Proveedor:
    id: int
    tercero_id: int
    activo: bool


# ---------------------------------------------------------------------------
# B. Abastecimiento: insumos principales
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CondicionCompra:
    id: int
    producto_id: int
    proveedor_id: int
    costo_unitario_cop: int | None
    cantidad_minima_compra: int
    multiplo_compra: int
    dias_reposicion: int
    moneda: str
    fecha_costo: date | None
    activo: bool


@dataclass(frozen=True)
class ProductoExistencia:
    id: int
    producto_id: int
    bodega_id: int
    cantidad: int
    cantidad_reservada: int
    stock_minimo: int | None
    stock_maximo: int | None
    updated_at: datetime


@dataclass(frozen=True)
class InventarioExistenciaNivel:
    id: int
    producto_id: int
    bodega_id: int
    existencia_vital: int | None
    existencia_minima: int | None
    existencia_maxima: int | None
    punto_reorden: int | None
    existencia_seguridad: int | None
    dias_reposicion: int
    consumo_diario_promedio: float | None
    activo: bool


@dataclass(frozen=True)
class CompraPendiente:
    orden_id: int
    orden_detalle_id: int
    producto_id: int
    bodega_id: int
    proveedor_id: int
    estado: EstadoOrdenCompra
    fecha_entrega_estimada: date | None
    cantidad_ordenada: int
    cantidad_recibida: int
    costo_unitario_cop: int | None


# ---------------------------------------------------------------------------
# C. Ventas normalizadas y cobertura
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CoberturaVenta:
    fecha: date
    bodega_id: int
    estado: EstadoCobertura


@dataclass(frozen=True)
class VentaDiaria:
    fecha: date
    bodega_id: int
    producto_id: int
    estado_dato: EstadoDatoVenta
    unidades_directas: int | None
    unidades_presentaciones: int | None
    unidades_combos: int | None
    unidades_vendidas: int | None


# ---------------------------------------------------------------------------
# D. Trazabilidad comercial opcional
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ProductoPresentacion:
    id: int
    producto_id: int
    codigo: str
    nombre: str
    cantidad_unidades: int
    permite_venta: bool
    activo: bool


@dataclass(frozen=True)
class Combo:
    id: int
    codigo: str
    nombre: str
    activo: bool


@dataclass(frozen=True)
class ComboDetalle:
    id: int
    combo_id: int
    producto_id: int
    producto_presentacion_id: int | None
    cantidad: int


@dataclass(frozen=True)
class VentaRecibo:
    id: int
    numero: str
    sede_id: int
    bodega_id: int
    fecha_venta: datetime
    estado: EstadoVentaRecibo
    subtotal: int
    descuento: int
    impuestos: int
    costo_domicilio: int
    total: int


@dataclass(frozen=True)
class VentaReciboDetalle:
    id: int
    venta_recibo_id: int
    producto_id: int | None
    producto_presentacion_id: int | None
    combo_id: int | None
    cantidad: int
    precio_unitario: int
    descuento: int
    impuestos: int
    total: int


@dataclass(frozen=True)
class OrdenCompraOperativa:
    id: int
    numero: str
    proveedor_id: int
    bodega_id: int
    estado: EstadoOrdenCompra
    fecha_entrega_estimada: date | None
    subtotal: int
    total: int
    created_at: datetime


@dataclass(frozen=True)
class OrdenCompraOperativaDetalle:
    id: int
    orden_id: int
    descripcion: str
    cantidad: int
    precio_unitario: int
    total: int


# ---------------------------------------------------------------------------
# E. Permisos simulados
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class UsuarioPrueba:
    id: int
    nombre: str
    permiso_consulta: bool


@dataclass(frozen=True)
class UsuarioSedePermiso:
    usuario_id: int
    sede_id: int


# ---------------------------------------------------------------------------
# Entidades auxiliares de alerta y contenedor inmutable del dataset
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AlertaAbastecimiento:
    """Alerta estructurada emitida durante el análisis de abastecimiento."""

    codigo: CodigoAlerta
    mensaje: str


@dataclass(frozen=True)
class DatasetSIRUMBA:
    """Contenedor inmutable y validado de todas las tablas de data/dataset.json."""

    metadatos: DatasetMetadatos
    sedes: tuple[Sede, ...]
    bodegas: tuple[Bodega, ...]
    grupos_inventario: tuple[GrupoInventario, ...]
    marcas: tuple[Marca, ...]
    productos: tuple[Producto, ...]
    terceros: tuple[Tercero, ...]
    proveedores: tuple[Proveedor, ...]
    condiciones_compra: tuple[CondicionCompra, ...]
    producto_presentaciones: tuple[ProductoPresentacion, ...]
    combos: tuple[Combo, ...]
    combo_detalles: tuple[ComboDetalle, ...]
    cobertura_ventas: tuple[CoberturaVenta, ...]
    venta_recibos: tuple[VentaRecibo, ...]
    venta_recibo_detalles: tuple[VentaReciboDetalle, ...]
    ventas_diarias: tuple[VentaDiaria, ...]
    producto_existencias: tuple[ProductoExistencia, ...]
    inventario_existencia_niveles: tuple[InventarioExistenciaNivel, ...]
    ordenes_compra_operativas: tuple[OrdenCompraOperativa, ...]
    ordenes_compra_operativas_detalles: tuple[OrdenCompraOperativaDetalle, ...]
    compras_pendientes: tuple[CompraPendiente, ...]
    usuarios_prueba: tuple[UsuarioPrueba, ...]
    usuario_sede_permisos: tuple[UsuarioSedePermiso, ...]

    # Índices relacionales derivados explícitamente por clave foránea
    sedes_por_id: dict[int, Sede] = field(init=False, repr=False)
    bodegas_por_id: dict[int, Bodega] = field(init=False, repr=False)
    bodegas_por_sede_id: dict[int, tuple[Bodega, ...]] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        sedes_idx = {s.id: s for s in self.sedes}
        bodegas_idx = {b.id: b for b in self.bodegas}

        por_sede: dict[int, list[Bodega]] = {s.id: [] for s in self.sedes}
        for bodega in self.bodegas:
            # Relación estricta mediante bodega.sede_id (nunca por aritmética de IDs)
            por_sede.setdefault(bodega.sede_id, []).append(bodega)

        object.__setattr__(self, "sedes_por_id", sedes_idx)
        object.__setattr__(self, "bodegas_por_id", bodegas_idx)
        object.__setattr__(
            self,
            "bodegas_por_sede_id",
            {sid: tuple(bods) for sid, bods in por_sede.items()},
        )

    def sede_de_bodega(self, bodega_id: int) -> Sede:
        """Retorna la sede asociada a una bodega usando explícitamente bodega.sede_id."""
        bodega = self.bodegas_por_id[bodega_id]
        return self.sedes_por_id[bodega.sede_id]

    def conteos_cargados(self) -> dict[str, int]:
        """Devuelve el conteo exacto de registros cargados por tabla."""
        return {
            "sedes": len(self.sedes),
            "bodegas": len(self.bodegas),
            "grupos_inventario": len(self.grupos_inventario),
            "marcas": len(self.marcas),
            "productos": len(self.productos),
            "terceros": len(self.terceros),
            "proveedores": len(self.proveedores),
            "condiciones_compra": len(self.condiciones_compra),
            "producto_presentaciones": len(self.producto_presentaciones),
            "combos": len(self.combos),
            "combo_detalles": len(self.combo_detalles),
            "cobertura_ventas": len(self.cobertura_ventas),
            "venta_recibos": len(self.venta_recibos),
            "venta_recibo_detalles": len(self.venta_recibo_detalles),
            "ventas_diarias": len(self.ventas_diarias),
            "producto_existencias": len(self.producto_existencias),
            "inventario_existencia_niveles": len(self.inventario_existencia_niveles),
            "ordenes_compra_operativas": len(self.ordenes_compra_operativas),
            "ordenes_compra_operativas_detalles": len(
                self.ordenes_compra_operativas_detalles
            ),
            "compras_pendientes": len(self.compras_pendientes),
            "usuarios_prueba": len(self.usuarios_prueba),
            "usuario_sede_permisos": len(self.usuario_sede_permisos),
        }
