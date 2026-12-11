"""Cargador y validador estricto de datos desde data/dataset.json (fuente única)."""

from __future__ import annotations

import json
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import Any, TypeVar

from src.data.integrity import verify_dataset_integrity
from src.domain.enums import (
    EstadoCobertura,
    EstadoDatoVenta,
    EstadoOrdenCompra,
    EstadoVentaRecibo,
    TipoBodega,
)
from src.domain.exceptions import DatasetValidationError
from src.domain.models import (
    Bodega,
    CoberturaVenta,
    Combo,
    ComboDetalle,
    CompraPendiente,
    CondicionCompra,
    DatasetMetadatos,
    DatasetSIRUMBA,
    GrupoInventario,
    InventarioExistenciaNivel,
    Marca,
    OrdenCompraOperativa,
    OrdenCompraOperativaDetalle,
    Producto,
    ProductoExistencia,
    ProductoPresentacion,
    Proveedor,
    Sede,
    Tercero,
    UsuarioPrueba,
    UsuarioSedePermiso,
    VentaDiaria,
    VentaRecibo,
    VentaReciboDetalle,
)

EnumT = TypeVar("EnumT", bound=Enum)

EXPECTED_TABLES: tuple[str, ...] = (
    "sedes",
    "bodegas",
    "grupos_inventario",
    "marcas",
    "productos",
    "terceros",
    "proveedores",
    "condiciones_compra",
    "producto_presentaciones",
    "combos",
    "combo_detalles",
    "cobertura_ventas",
    "venta_recibos",
    "venta_recibo_detalles",
    "ventas_diarias",
    "producto_existencias",
    "inventario_existencia_niveles",
    "ordenes_compra_operativas",
    "ordenes_compra_operativas_detalles",
    "compras_pendientes",
    "usuarios_prueba",
    "usuario_sede_permisos",
)


# ---------------------------------------------------------------------------
# Utilidades de validación estricta de tipos, campos y fechas
# ---------------------------------------------------------------------------


def _require_field(row: dict[str, Any], field_name: str, ctx: str) -> Any:
    if field_name not in row:
        raise ValueError(f"{ctx}: falta el campo obligatorio '{field_name}'")
    return row[field_name]


def _require_int(
    row: dict[str, Any],
    field_name: str,
    ctx: str,
    *,
    min_value: int | None = None,
) -> int:
    val = _require_field(row, field_name, ctx)
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(
            f"{ctx}.{field_name}: se esperaba int, se recibió {type(val).__name__} ({val!r})"
        )
    if min_value is not None and val < min_value:
        raise ValueError(
            f"{ctx}.{field_name}: valor {val} menor al mínimo permitido ({min_value})"
        )
    return val


def _optional_int(
    row: dict[str, Any],
    field_name: str,
    ctx: str,
    *,
    min_value: int | None = None,
) -> int | None:
    val = _require_field(row, field_name, ctx)
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(
            f"{ctx}.{field_name}: se esperaba int o null, se recibió {type(val).__name__} ({val!r})"
        )
    if min_value is not None and val < min_value:
        raise ValueError(
            f"{ctx}.{field_name}: valor {val} menor al mínimo permitido ({min_value})"
        )
    return val


def _optional_float(
    row: dict[str, Any],
    field_name: str,
    ctx: str,
    *,
    min_value: float | None = None,
) -> float | None:
    val = _require_field(row, field_name, ctx)
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise ValueError(
            f"{ctx}.{field_name}: se esperaba número o null, se recibió {type(val).__name__} ({val!r})"
        )
    result = float(val)
    if min_value is not None and result < min_value:
        raise ValueError(
            f"{ctx}.{field_name}: valor {result} menor al mínimo permitido ({min_value})"
        )
    return result


def _require_str(
    row: dict[str, Any],
    field_name: str,
    ctx: str,
    *,
    allow_empty: bool = False,
) -> str:
    val = _require_field(row, field_name, ctx)
    if not isinstance(val, str):
        raise ValueError(
            f"{ctx}.{field_name}: se esperaba str, se recibió {type(val).__name__} ({val!r})"
        )
    if not allow_empty and not val.strip():
        raise ValueError(f"{ctx}.{field_name}: cadena vacía no permitida")
    return val


def _require_bool_flag(row: dict[str, Any], field_name: str, ctx: str) -> bool:
    val = _require_field(row, field_name, ctx)
    if isinstance(val, bool):
        return val
    if isinstance(val, int) and val in (0, 1):
        return bool(val)
    raise ValueError(
        f"{ctx}.{field_name}: se esperaba booleano (0 o 1), se recibió {val!r}"
    )


def _parse_date_str(val: Any, field_name: str, ctx: str) -> date:
    if not isinstance(val, str):
        raise ValueError(
            f"{ctx}.{field_name}: se esperaba fecha 'YYYY-MM-DD', se recibió {type(val).__name__}"
        )
    try:
        return datetime.strptime(val, "%Y-%m-%d").date()
    except ValueError as exc:
        raise ValueError(
            f"{ctx}.{field_name}: fecha inválida {val!r} (formato esperado YYYY-MM-DD)"
        ) from exc


def _require_date(row: dict[str, Any], field_name: str, ctx: str) -> date:
    return _parse_date_str(_require_field(row, field_name, ctx), field_name, ctx)


def _optional_date(row: dict[str, Any], field_name: str, ctx: str) -> date | None:
    val = _require_field(row, field_name, ctx)
    if val is None:
        return None
    return _parse_date_str(val, field_name, ctx)


def _require_datetime(row: dict[str, Any], field_name: str, ctx: str) -> datetime:
    val = _require_field(row, field_name, ctx)
    if not isinstance(val, str):
        raise ValueError(
            f"{ctx}.{field_name}: se esperaba fecha-hora 'YYYY-MM-DD HH:MM:SS', se recibió {type(val).__name__}"
        )
    try:
        return datetime.strptime(val, "%Y-%m-%d %H:%M:%S")
    except ValueError as exc:
        raise ValueError(
            f"{ctx}.{field_name}: fecha-hora inválida {val!r} (formato esperado YYYY-MM-DD HH:MM:SS)"
        ) from exc


def _require_enum(
    row: dict[str, Any],
    field_name: str,
    enum_cls: type[EnumT],
    ctx: str,
) -> EnumT:
    raw = _require_str(row, field_name, ctx)
    try:
        return enum_cls(raw)
    except ValueError as exc:
        valid = [member.value for member in enum_cls]
        raise ValueError(
            f"{ctx}.{field_name}: valor {raw!r} inválido; valores permitidos: {valid}"
        ) from exc


def _parse_metadata(raw_meta: Any, ctx: str = "metadatos") -> DatasetMetadatos:
    if not isinstance(raw_meta, dict):
        raise DatasetValidationError(f"'{ctx}' debe ser un objeto JSON.")

    errors: list[str] = []
    try:
        proyecto = _require_str(raw_meta, "proyecto", ctx)
        naturaleza = _require_str(raw_meta, "naturaleza", ctx)
        semilla = _require_int(raw_meta, "semilla", ctx)
        fecha_corte = _require_date(raw_meta, "fecha_corte", ctx)
        fecha_inicio_ventas = _require_date(raw_meta, "fecha_inicio_ventas", ctx)
        fecha_fin_ventas = _require_date(raw_meta, "fecha_fin_ventas", ctx)
        dias_historial = _require_int(raw_meta, "dias_historial", ctx, min_value=1)
        zona_horaria = _require_str(raw_meta, "zona_horaria", ctx)
        moneda = _require_str(raw_meta, "moneda", ctx)
        horizonte_ejemplo_dias = _require_int(
            raw_meta, "horizonte_ejemplo_dias", ctx, min_value=1
        )
        fuente_ventas = _require_str(raw_meta, "fuente_ventas", ctx)
        sistema_de_origen = _require_str(raw_meta, "sistema_de_origen", ctx)

        raw_conteos = _require_field(raw_meta, "conteos", ctx)
        if not isinstance(raw_conteos, dict):
            raise ValueError(f"{ctx}.conteos: debe ser un diccionario")
        conteos: dict[str, int] = {}
        for tbl_name, count_val in raw_conteos.items():
            if isinstance(count_val, bool) or not isinstance(count_val, int) or count_val < 0:
                raise ValueError(
                    f"{ctx}.conteos.{tbl_name}: conteo inválido ({count_val!r})"
                )
            conteos[str(tbl_name)] = count_val
    except ValueError as exc:
        raise DatasetValidationError(f"Error al validar {ctx}", [str(exc)]) from exc

    if fecha_inicio_ventas > fecha_fin_ventas:
        errors.append(
            f"{ctx}: fecha_inicio_ventas ({fecha_inicio_ventas}) es posterior a fecha_fin_ventas ({fecha_fin_ventas})"
        )
    if fecha_fin_ventas != fecha_corte:
        errors.append(
            f"{ctx}: fecha_fin_ventas ({fecha_fin_ventas}) no coincide con fecha_corte ({fecha_corte})"
        )
    expected_days = (fecha_fin_ventas - fecha_inicio_ventas).days + 1
    if expected_days != dias_historial:
        errors.append(
            f"{ctx}: dias_historial ({dias_historial}) no coincide con el rango calendario ({expected_days} días)"
        )

    if errors:
        raise DatasetValidationError(f"Inconsistencia temporal en {ctx}", errors)

    return DatasetMetadatos(
        proyecto=proyecto,
        naturaleza=naturaleza,
        semilla=semilla,
        fecha_corte=fecha_corte,
        fecha_inicio_ventas=fecha_inicio_ventas,
        fecha_fin_ventas=fecha_fin_ventas,
        dias_historial=dias_historial,
        zona_horaria=zona_horaria,
        moneda=moneda,
        horizonte_ejemplo_dias=horizonte_ejemplo_dias,
        fuente_ventas=fuente_ventas,
        sistema_de_origen=sistema_de_origen,
        conteos=conteos,
    )


# ---------------------------------------------------------------------------
# Parseadores por tabla
# ---------------------------------------------------------------------------


def _parse_rows(
    tablas: dict[str, Any],
    table_name: str,
    parser: Any,
    errors: list[str],
) -> tuple[Any, ...]:
    raw_rows = tablas.get(table_name)
    if not isinstance(raw_rows, list):
        errors.append(f"tablas.{table_name}: se esperaba una lista de registros")
        return ()

    parsed: list[Any] = []
    for idx, row in enumerate(raw_rows):
        ctx = f"{table_name}[{idx}]"
        if not isinstance(row, dict):
            errors.append(f"{ctx}: se esperaba objeto JSON, se recibió {type(row).__name__}")
            continue
        try:
            parsed.append(parser(row, ctx))
        except ValueError as exc:
            errors.append(str(exc))
    return tuple(parsed)


def _parse_sede(row: dict[str, Any], ctx: str) -> Sede:
    return Sede(
        id=_require_int(row, "id", ctx, min_value=1),
        codigo=_require_str(row, "codigo", ctx),
        nombre=_require_str(row, "nombre", ctx),
        color_identidad=_require_str(row, "color_identidad", ctx),
        color_texto=_require_str(row, "color_texto", ctx),
        zona_horaria=_require_str(row, "zona_horaria", ctx),
        activa=_require_bool_flag(row, "activa", ctx),
    )


def _parse_bodega(row: dict[str, Any], ctx: str) -> Bodega:
    return Bodega(
        id=_require_int(row, "id", ctx, min_value=1),
        sede_id=_require_int(row, "sede_id", ctx, min_value=1),
        codigo=_require_str(row, "codigo", ctx),
        nombre=_require_str(row, "nombre", ctx),
        tipo_bodega=_require_enum(row, "tipo_bodega", TipoBodega, ctx),
        controla_existencias=_require_bool_flag(row, "controla_existencias", ctx),
        permite_ventas=_require_bool_flag(row, "permite_ventas", ctx),
        activa=_require_bool_flag(row, "activa", ctx),
    )


def _parse_grupo_inventario(row: dict[str, Any], ctx: str) -> GrupoInventario:
    return GrupoInventario(
        id=_require_int(row, "id", ctx, min_value=1),
        codigo=_require_str(row, "codigo", ctx),
        nombre=_require_str(row, "nombre", ctx),
        activo=_require_bool_flag(row, "activo", ctx),
    )


def _parse_marca(row: dict[str, Any], ctx: str) -> Marca:
    return Marca(
        id=_require_int(row, "id", ctx, min_value=1),
        nombre=_require_str(row, "nombre", ctx),
        activa=_require_bool_flag(row, "activa", ctx),
    )


def _parse_producto(row: dict[str, Any], ctx: str) -> Producto:
    return Producto(
        id=_require_int(row, "id", ctx, min_value=1),
        codigo=_require_str(row, "codigo", ctx),
        grupo_inventario_id=_require_int(row, "grupo_inventario_id", ctx, min_value=1),
        marca_id=_require_int(row, "marca_id", ctx, min_value=1),
        nombre=_require_str(row, "nombre", ctx),
        activo=_require_bool_flag(row, "activo", ctx),
        controla_inventario=_require_bool_flag(row, "controla_inventario", ctx),
        unidad_codigo=_require_str(row, "unidad_codigo", ctx),
        unidad_nombre=_require_str(row, "unidad_nombre", ctx),
        unidad_etiqueta=_require_str(row, "unidad_etiqueta", ctx),
        created_at=_require_datetime(row, "created_at", ctx),
    )


def _parse_tercero(row: dict[str, Any], ctx: str) -> Tercero:
    return Tercero(
        id=_require_int(row, "id", ctx, min_value=1),
        nombre=_require_str(row, "nombre", ctx),
        tipo_entidad=_require_str(row, "tipo_entidad", ctx),
    )


def _parse_proveedor(row: dict[str, Any], ctx: str) -> Proveedor:
    return Proveedor(
        id=_require_int(row, "id", ctx, min_value=1),
        tercero_id=_require_int(row, "tercero_id", ctx, min_value=1),
        activo=_require_bool_flag(row, "activo", ctx),
    )


def _parse_condicion_compra(row: dict[str, Any], ctx: str) -> CondicionCompra:
    return CondicionCompra(
        id=_require_int(row, "id", ctx, min_value=1),
        producto_id=_require_int(row, "producto_id", ctx, min_value=1),
        proveedor_id=_require_int(row, "proveedor_id", ctx, min_value=1),
        costo_unitario_cop=_optional_int(row, "costo_unitario_cop", ctx, min_value=0),
        cantidad_minima_compra=_require_int(
            row, "cantidad_minima_compra", ctx, min_value=1
        ),
        multiplo_compra=_require_int(row, "multiplo_compra", ctx, min_value=1),
        dias_reposicion=_require_int(row, "dias_reposicion", ctx, min_value=0),
        moneda=_require_str(row, "moneda", ctx),
        fecha_costo=_optional_date(row, "fecha_costo", ctx),
        activo=_require_bool_flag(row, "activo", ctx),
    )


def _parse_producto_presentacion(row: dict[str, Any], ctx: str) -> ProductoPresentacion:
    return ProductoPresentacion(
        id=_require_int(row, "id", ctx, min_value=1),
        producto_id=_require_int(row, "producto_id", ctx, min_value=1),
        codigo=_require_str(row, "codigo", ctx),
        nombre=_require_str(row, "nombre", ctx),
        cantidad_unidades=_require_int(row, "cantidad_unidades", ctx, min_value=1),
        permite_venta=_require_bool_flag(row, "permite_venta", ctx),
        activo=_require_bool_flag(row, "activo", ctx),
    )


def _parse_combo(row: dict[str, Any], ctx: str) -> Combo:
    return Combo(
        id=_require_int(row, "id", ctx, min_value=1),
        codigo=_require_str(row, "codigo", ctx),
        nombre=_require_str(row, "nombre", ctx),
        activo=_require_bool_flag(row, "activo", ctx),
    )


def _parse_combo_detalle(row: dict[str, Any], ctx: str) -> ComboDetalle:
    return ComboDetalle(
        id=_require_int(row, "id", ctx, min_value=1),
        combo_id=_require_int(row, "combo_id", ctx, min_value=1),
        producto_id=_require_int(row, "producto_id", ctx, min_value=1),
        producto_presentacion_id=_optional_int(
            row, "producto_presentacion_id", ctx, min_value=1
        ),
        cantidad=_require_int(row, "cantidad", ctx, min_value=1),
    )


def _parse_cobertura_venta(row: dict[str, Any], ctx: str) -> CoberturaVenta:
    return CoberturaVenta(
        fecha=_require_date(row, "fecha", ctx),
        bodega_id=_require_int(row, "bodega_id", ctx, min_value=1),
        estado=_require_enum(row, "estado", EstadoCobertura, ctx),
    )


def _parse_venta_recibo(row: dict[str, Any], ctx: str) -> VentaRecibo:
    return VentaRecibo(
        id=_require_int(row, "id", ctx, min_value=1),
        numero=_require_str(row, "numero", ctx),
        sede_id=_require_int(row, "sede_id", ctx, min_value=1),
        bodega_id=_require_int(row, "bodega_id", ctx, min_value=1),
        fecha_venta=_require_datetime(row, "fecha_venta", ctx),
        estado=_require_enum(row, "estado", EstadoVentaRecibo, ctx),
        subtotal=_require_int(row, "subtotal", ctx, min_value=0),
        descuento=_require_int(row, "descuento", ctx, min_value=0),
        impuestos=_require_int(row, "impuestos", ctx, min_value=0),
        costo_domicilio=_require_int(row, "costo_domicilio", ctx, min_value=0),
        total=_require_int(row, "total", ctx, min_value=0),
    )


def _parse_venta_recibo_detalle(row: dict[str, Any], ctx: str) -> VentaReciboDetalle:
    producto_id = _optional_int(row, "producto_id", ctx, min_value=1)
    producto_presentacion_id = _optional_int(
        row, "producto_presentacion_id", ctx, min_value=1
    )
    combo_id = _optional_int(row, "combo_id", ctx, min_value=1)

    referencias_activas = sum(
        ref is not None for ref in (producto_id, producto_presentacion_id, combo_id)
    )
    if referencias_activas != 1:
        raise ValueError(
            f"{ctx}: debe tener exactamente una referencia entre producto_id, "
            f"producto_presentacion_id y combo_id (encontradas: {referencias_activas})"
        )

    return VentaReciboDetalle(
        id=_require_int(row, "id", ctx, min_value=1),
        venta_recibo_id=_require_int(row, "venta_recibo_id", ctx, min_value=1),
        producto_id=producto_id,
        producto_presentacion_id=producto_presentacion_id,
        combo_id=combo_id,
        cantidad=_require_int(row, "cantidad", ctx, min_value=1),
        precio_unitario=_require_int(row, "precio_unitario", ctx, min_value=0),
        descuento=_require_int(row, "descuento", ctx, min_value=0),
        impuestos=_require_int(row, "impuestos", ctx, min_value=0),
        total=_require_int(row, "total", ctx, min_value=0),
    )


def _parse_venta_diaria(row: dict[str, Any], ctx: str) -> VentaDiaria:
    estado_dato = _require_enum(row, "estado_dato", EstadoDatoVenta, ctx)
    unidades_directas = _optional_int(row, "unidades_directas", ctx, min_value=0)
    unidades_presentaciones = _optional_int(
        row, "unidades_presentaciones", ctx, min_value=0
    )
    unidades_combos = _optional_int(row, "unidades_combos", ctx, min_value=0)
    unidades_vendidas = _optional_int(row, "unidades_vendidas", ctx, min_value=0)

    if estado_dato == EstadoDatoVenta.OBSERVADA:
        if any(
            val is None
            for val in (
                unidades_directas,
                unidades_presentaciones,
                unidades_combos,
                unidades_vendidas,
            )
        ):
            raise ValueError(
                f"{ctx}: fila con estado_dato='OBSERVADA' no puede tener unidades nulas"
            )
    else:
        if any(
            val is not None
            for val in (
                unidades_directas,
                unidades_presentaciones,
                unidades_combos,
                unidades_vendidas,
            )
        ):
            raise ValueError(
                f"{ctx}: fila con estado_dato='{estado_dato.value}' debe tener unidades nulas"
            )

    return VentaDiaria(
        fecha=_require_date(row, "fecha", ctx),
        bodega_id=_require_int(row, "bodega_id", ctx, min_value=1),
        producto_id=_require_int(row, "producto_id", ctx, min_value=1),
        estado_dato=estado_dato,
        unidades_directas=unidades_directas,
        unidades_presentaciones=unidades_presentaciones,
        unidades_combos=unidades_combos,
        unidades_vendidas=unidades_vendidas,
    )


def _parse_producto_existencia(row: dict[str, Any], ctx: str) -> ProductoExistencia:
    # Nota: cantidad_reservada > cantidad NO se rechaza aquí porque es un caso borde
    # explícito del reto que el motor debe reportar con INCONSISTENCIA_RESERVA_SUPERA_SALDO.
    return ProductoExistencia(
        id=_require_int(row, "id", ctx, min_value=1),
        producto_id=_require_int(row, "producto_id", ctx, min_value=1),
        bodega_id=_require_int(row, "bodega_id", ctx, min_value=1),
        cantidad=_require_int(row, "cantidad", ctx, min_value=0),
        cantidad_reservada=_require_int(row, "cantidad_reservada", ctx, min_value=0),
        stock_minimo=_optional_int(row, "stock_minimo", ctx, min_value=0),
        stock_maximo=_optional_int(row, "stock_maximo", ctx, min_value=0),
        updated_at=_require_datetime(row, "updated_at", ctx),
    )


def _parse_inventario_nivel(
    row: dict[str, Any], ctx: str
) -> InventarioExistenciaNivel:
    return InventarioExistenciaNivel(
        id=_require_int(row, "id", ctx, min_value=1),
        producto_id=_require_int(row, "producto_id", ctx, min_value=1),
        bodega_id=_require_int(row, "bodega_id", ctx, min_value=1),
        existencia_vital=_optional_int(row, "existencia_vital", ctx, min_value=0),
        existencia_minima=_optional_int(row, "existencia_minima", ctx, min_value=0),
        existencia_maxima=_optional_int(row, "existencia_maxima", ctx, min_value=0),
        punto_reorden=_optional_int(row, "punto_reorden", ctx, min_value=0),
        existencia_seguridad=_optional_int(
            row, "existencia_seguridad", ctx, min_value=0
        ),
        dias_reposicion=_require_int(row, "dias_reposicion", ctx, min_value=0),
        consumo_diario_promedio=_optional_float(
            row, "consumo_diario_promedio", ctx, min_value=0.0
        ),
        activo=_require_bool_flag(row, "activo", ctx),
    )


def _parse_orden_compra_operativa(
    row: dict[str, Any], ctx: str
) -> OrdenCompraOperativa:
    return OrdenCompraOperativa(
        id=_require_int(row, "id", ctx, min_value=1),
        numero=_require_str(row, "numero", ctx),
        proveedor_id=_require_int(row, "proveedor_id", ctx, min_value=1),
        bodega_id=_require_int(row, "bodega_id", ctx, min_value=1),
        estado=_require_enum(row, "estado", EstadoOrdenCompra, ctx),
        fecha_entrega_estimada=_optional_date(row, "fecha_entrega_estimada", ctx),
        subtotal=_require_int(row, "subtotal", ctx, min_value=0),
        total=_require_int(row, "total", ctx, min_value=0),
        created_at=_require_datetime(row, "created_at", ctx),
    )


def _parse_orden_compra_operativa_detalle(
    row: dict[str, Any], ctx: str
) -> OrdenCompraOperativaDetalle:
    return OrdenCompraOperativaDetalle(
        id=_require_int(row, "id", ctx, min_value=1),
        orden_id=_require_int(row, "orden_id", ctx, min_value=1),
        descripcion=_require_str(row, "descripcion", ctx),
        cantidad=_require_int(row, "cantidad", ctx, min_value=1),
        precio_unitario=_require_int(row, "precio_unitario", ctx, min_value=0),
        total=_require_int(row, "total", ctx, min_value=0),
    )


def _parse_compra_pendiente(row: dict[str, Any], ctx: str) -> CompraPendiente:
    return CompraPendiente(
        orden_id=_require_int(row, "orden_id", ctx, min_value=1),
        orden_detalle_id=_require_int(row, "orden_detalle_id", ctx, min_value=1),
        producto_id=_require_int(row, "producto_id", ctx, min_value=1),
        bodega_id=_require_int(row, "bodega_id", ctx, min_value=1),
        proveedor_id=_require_int(row, "proveedor_id", ctx, min_value=1),
        estado=_require_enum(row, "estado", EstadoOrdenCompra, ctx),
        fecha_entrega_estimada=_optional_date(row, "fecha_entrega_estimada", ctx),
        cantidad_ordenada=_require_int(row, "cantidad_ordenada", ctx, min_value=0),
        cantidad_recibida=_require_int(row, "cantidad_recibida", ctx, min_value=0),
        costo_unitario_cop=_optional_int(row, "costo_unitario_cop", ctx, min_value=0),
    )


def _parse_usuario_prueba(row: dict[str, Any], ctx: str) -> UsuarioPrueba:
    return UsuarioPrueba(
        id=_require_int(row, "id", ctx, min_value=1),
        nombre=_require_str(row, "nombre", ctx),
        permiso_consulta=_require_bool_flag(row, "permiso_consulta", ctx),
    )


def _parse_usuario_sede_permiso(row: dict[str, Any], ctx: str) -> UsuarioSedePermiso:
    return UsuarioSedePermiso(
        usuario_id=_require_int(row, "usuario_id", ctx, min_value=1),
        sede_id=_require_int(row, "sede_id", ctx, min_value=1),
    )


# ---------------------------------------------------------------------------
# Validación de unicidad e integridad referencial (sin inferir IDs por aritmética)
# ---------------------------------------------------------------------------


def _check_unique_key(
    records: tuple[Any, ...],
    key_fn: Any,
    label: str,
    errors: list[str],
) -> set[Any]:
    seen: set[Any] = set()
    for record in records:
        key = key_fn(record)
        if key in seen:
            errors.append(f"{label}: clave duplicada {key!r}")
        else:
            seen.add(key)
    return seen


def _validate_relations(dataset: DatasetSIRUMBA) -> None:
    errors: list[str] = []

    # 1. Claves primarias y claves compuestas únicas
    sede_ids = _check_unique_key(dataset.sedes, lambda r: r.id, "sedes.id", errors)
    bodega_ids = _check_unique_key(
        dataset.bodegas, lambda r: r.id, "bodegas.id", errors
    )
    grupo_ids = _check_unique_key(
        dataset.grupos_inventario, lambda r: r.id, "grupos_inventario.id", errors
    )
    marca_ids = _check_unique_key(dataset.marcas, lambda r: r.id, "marcas.id", errors)
    producto_ids = _check_unique_key(
        dataset.productos, lambda r: r.id, "productos.id", errors
    )
    tercero_ids = _check_unique_key(
        dataset.terceros, lambda r: r.id, "terceros.id", errors
    )
    proveedor_ids = _check_unique_key(
        dataset.proveedores, lambda r: r.id, "proveedores.id", errors
    )
    _check_unique_key(
        dataset.condiciones_compra, lambda r: r.id, "condiciones_compra.id", errors
    )
    presentacion_ids = _check_unique_key(
        dataset.producto_presentaciones,
        lambda r: r.id,
        "producto_presentaciones.id",
        errors,
    )
    combo_ids = _check_unique_key(dataset.combos, lambda r: r.id, "combos.id", errors)
    _check_unique_key(
        dataset.combo_detalles, lambda r: r.id, "combo_detalles.id", errors
    )
    _check_unique_key(
        dataset.cobertura_ventas,
        lambda r: (r.fecha, r.bodega_id),
        "cobertura_ventas(fecha, bodega_id)",
        errors,
    )
    venta_recibo_ids = _check_unique_key(
        dataset.venta_recibos, lambda r: r.id, "venta_recibos.id", errors
    )
    _check_unique_key(
        dataset.venta_recibo_detalles,
        lambda r: r.id,
        "venta_recibo_detalles.id",
        errors,
    )
    _check_unique_key(
        dataset.ventas_diarias,
        lambda r: (r.fecha, r.bodega_id, r.producto_id),
        "ventas_diarias(fecha, bodega_id, producto_id)",
        errors,
    )
    _check_unique_key(
        dataset.producto_existencias,
        lambda r: r.id,
        "producto_existencias.id",
        errors,
    )
    _check_unique_key(
        dataset.producto_existencias,
        lambda r: (r.producto_id, r.bodega_id),
        "producto_existencias(producto_id, bodega_id)",
        errors,
    )
    _check_unique_key(
        dataset.inventario_existencia_niveles,
        lambda r: r.id,
        "inventario_existencia_niveles.id",
        errors,
    )
    _check_unique_key(
        dataset.inventario_existencia_niveles,
        lambda r: (r.producto_id, r.bodega_id),
        "inventario_existencia_niveles(producto_id, bodega_id)",
        errors,
    )
    orden_ids = _check_unique_key(
        dataset.ordenes_compra_operativas,
        lambda r: r.id,
        "ordenes_compra_operativas.id",
        errors,
    )
    orden_detalle_ids = _check_unique_key(
        dataset.ordenes_compra_operativas_detalles,
        lambda r: r.id,
        "ordenes_compra_operativas_detalles.id",
        errors,
    )
    _check_unique_key(
        dataset.compras_pendientes,
        lambda r: r.orden_detalle_id,
        "compras_pendientes.orden_detalle_id",
        errors,
    )
    usuario_ids = _check_unique_key(
        dataset.usuarios_prueba, lambda r: r.id, "usuarios_prueba.id", errors
    )
    _check_unique_key(
        dataset.usuario_sede_permisos,
        lambda r: (r.usuario_id, r.sede_id),
        "usuario_sede_permisos(usuario_id, sede_id)",
        errors,
    )

    # 2. Relación explícita bodegas -> sedes mediante bodega.sede_id (sin aritmética de IDs)
    bodega_a_sede: dict[int, int] = {}
    for bodega in dataset.bodegas:
        if bodega.sede_id not in sede_ids:
            errors.append(
                f"bodegas(id={bodega.id}): sede_id={bodega.sede_id} no existe en sedes"
            )
        else:
            bodega_a_sede[bodega.id] = bodega.sede_id

    # 3. Maestros: productos y proveedores
    for prod in dataset.productos:
        if prod.grupo_inventario_id not in grupo_ids:
            errors.append(
                f"productos(id={prod.id}): grupo_inventario_id={prod.grupo_inventario_id} inexistente"
            )
        if prod.marca_id not in marca_ids:
            errors.append(
                f"productos(id={prod.id}): marca_id={prod.marca_id} inexistente"
            )

    for prov in dataset.proveedores:
        if prov.tercero_id not in tercero_ids:
            errors.append(
                f"proveedores(id={prov.id}): tercero_id={prov.tercero_id} inexistente"
            )

    # 4. Abastecimiento
    for cond in dataset.condiciones_compra:
        if cond.producto_id not in producto_ids:
            errors.append(
                f"condiciones_compra(id={cond.id}): producto_id={cond.producto_id} inexistente"
            )
        if cond.proveedor_id not in proveedor_ids:
            errors.append(
                f"condiciones_compra(id={cond.id}): proveedor_id={cond.proveedor_id} inexistente"
            )

    for ex in dataset.producto_existencias:
        if ex.producto_id not in producto_ids:
            errors.append(
                f"producto_existencias(id={ex.id}): producto_id={ex.producto_id} inexistente"
            )
        if ex.bodega_id not in bodega_ids:
            errors.append(
                f"producto_existencias(id={ex.id}): bodega_id={ex.bodega_id} inexistente"
            )

    for niv in dataset.inventario_existencia_niveles:
        if niv.producto_id not in producto_ids:
            errors.append(
                f"inventario_existencia_niveles(id={niv.id}): producto_id={niv.producto_id} inexistente"
            )
        if niv.bodega_id not in bodega_ids:
            errors.append(
                f"inventario_existencia_niveles(id={niv.id}): bodega_id={niv.bodega_id} inexistente"
            )

    # 5. Presentaciones y combos
    for pres in dataset.producto_presentaciones:
        if pres.producto_id not in producto_ids:
            errors.append(
                f"producto_presentaciones(id={pres.id}): producto_id={pres.producto_id} inexistente"
            )

    for cdet in dataset.combo_detalles:
        if cdet.combo_id not in combo_ids:
            errors.append(
                f"combo_detalles(id={cdet.id}): combo_id={cdet.combo_id} inexistente"
            )
        if cdet.producto_id not in producto_ids:
            errors.append(
                f"combo_detalles(id={cdet.id}): producto_id={cdet.producto_id} inexistente"
            )
        if (
            cdet.producto_presentacion_id is not None
            and cdet.producto_presentacion_id not in presentacion_ids
        ):
            errors.append(
                f"combo_detalles(id={cdet.id}): producto_presentacion_id={cdet.producto_presentacion_id} inexistente"
            )

    # 6. Cobertura y ventas normalizadas
    fecha_ini = dataset.metadatos.fecha_inicio_ventas
    fecha_fin = dataset.metadatos.fecha_fin_ventas

    for cob in dataset.cobertura_ventas:
        if cob.bodega_id not in bodega_ids:
            errors.append(
                f"cobertura_ventas({cob.fecha}, bodega_id={cob.bodega_id}): bodega inexistente"
            )
        if not (fecha_ini <= cob.fecha <= fecha_fin):
            errors.append(
                f"cobertura_ventas({cob.fecha}): fecha fuera del rango [{fecha_ini}, {fecha_fin}]"
            )

    for vd in dataset.ventas_diarias:
        if vd.bodega_id not in bodega_ids:
            errors.append(
                f"ventas_diarias({vd.fecha}, bodega_id={vd.bodega_id}): bodega inexistente"
            )
        if vd.producto_id not in producto_ids:
            errors.append(
                f"ventas_diarias({vd.fecha}, producto_id={vd.producto_id}): producto inexistente"
            )
        if not (fecha_ini <= vd.fecha <= fecha_fin):
            errors.append(
                f"ventas_diarias({vd.fecha}): fecha fuera del rango [{fecha_ini}, {fecha_fin}]"
            )

    # 7. Recibos de venta y consistencia explícita sede_id <-> bodega.sede_id
    for rec in dataset.venta_recibos:
        if rec.sede_id not in sede_ids:
            errors.append(
                f"venta_recibos(id={rec.id}): sede_id={rec.sede_id} inexistente"
            )
        if rec.bodega_id not in bodega_ids:
            errors.append(
                f"venta_recibos(id={rec.id}): bodega_id={rec.bodega_id} inexistente"
            )
        elif bodega_a_sede.get(rec.bodega_id) != rec.sede_id:
            errors.append(
                f"venta_recibos(id={rec.id}): sede_id={rec.sede_id} no coincide con "
                f"bodega(id={rec.bodega_id}).sede_id={bodega_a_sede.get(rec.bodega_id)}"
            )

    for rdet in dataset.venta_recibo_detalles:
        if rdet.venta_recibo_id not in venta_recibo_ids:
            errors.append(
                f"venta_recibo_detalles(id={rdet.id}): venta_recibo_id={rdet.venta_recibo_id} inexistente"
            )
        if rdet.producto_id is not None and rdet.producto_id not in producto_ids:
            errors.append(
                f"venta_recibo_detalles(id={rdet.id}): producto_id={rdet.producto_id} inexistente"
            )
        if (
            rdet.producto_presentacion_id is not None
            and rdet.producto_presentacion_id not in presentacion_ids
        ):
            errors.append(
                f"venta_recibo_detalles(id={rdet.id}): producto_presentacion_id={rdet.producto_presentacion_id} inexistente"
            )
        if rdet.combo_id is not None and rdet.combo_id not in combo_ids:
            errors.append(
                f"venta_recibo_detalles(id={rdet.id}): combo_id={rdet.combo_id} inexistente"
            )

    # 8. Órdenes de compra operativas y compras pendientes
    for oc in dataset.ordenes_compra_operativas:
        if oc.proveedor_id not in proveedor_ids:
            errors.append(
                f"ordenes_compra_operativas(id={oc.id}): proveedor_id={oc.proveedor_id} inexistente"
            )
        if oc.bodega_id not in bodega_ids:
            errors.append(
                f"ordenes_compra_operativas(id={oc.id}): bodega_id={oc.bodega_id} inexistente"
            )

    orden_por_detalle: dict[int, int] = {}
    for ocd in dataset.ordenes_compra_operativas_detalles:
        if ocd.orden_id not in orden_ids:
            errors.append(
                f"ordenes_compra_operativas_detalles(id={ocd.id}): orden_id={ocd.orden_id} inexistente"
            )
        else:
            orden_por_detalle[ocd.id] = ocd.orden_id

    for cp in dataset.compras_pendientes:
        if cp.orden_id not in orden_ids:
            errors.append(
                f"compras_pendientes(orden_detalle_id={cp.orden_detalle_id}): orden_id={cp.orden_id} inexistente"
            )
        if cp.orden_detalle_id not in orden_detalle_ids:
            errors.append(
                f"compras_pendientes(orden_detalle_id={cp.orden_detalle_id}): orden_detalle_id inexistente"
            )
        elif orden_por_detalle.get(cp.orden_detalle_id) != cp.orden_id:
            errors.append(
                f"compras_pendientes(orden_detalle_id={cp.orden_detalle_id}): "
                f"orden_id={cp.orden_id} no coincide con orden del detalle ({orden_por_detalle.get(cp.orden_detalle_id)})"
            )
        if cp.producto_id not in producto_ids:
            errors.append(
                f"compras_pendientes(orden_detalle_id={cp.orden_detalle_id}): producto_id={cp.producto_id} inexistente"
            )
        if cp.bodega_id not in bodega_ids:
            errors.append(
                f"compras_pendientes(orden_detalle_id={cp.orden_detalle_id}): bodega_id={cp.bodega_id} inexistente"
            )
        if cp.proveedor_id not in proveedor_ids:
            errors.append(
                f"compras_pendientes(orden_detalle_id={cp.orden_detalle_id}): proveedor_id={cp.proveedor_id} inexistente"
            )

    # 9. Permisos simulados por sede_id
    for perm in dataset.usuario_sede_permisos:
        if perm.usuario_id not in usuario_ids:
            errors.append(
                f"usuario_sede_permisos: usuario_id={perm.usuario_id} inexistente"
            )
        if perm.sede_id not in sede_ids:
            errors.append(
                f"usuario_sede_permisos: sede_id={perm.sede_id} inexistente"
            )

    # 10. Consistencia interna de conteos declarados en dataset.json -> metadatos.conteos
    conteos_cargados = dataset.conteos_cargados()
    for tabla, esperado in dataset.metadatos.conteos.items():
        actual = conteos_cargados.get(tabla)
        if actual != esperado:
            errors.append(
                f"metadatos.conteos.{tabla}: esperado={esperado}, cargado={actual}"
            )

    if errors:
        raise DatasetValidationError(
            "Falló la validación relacional o de integridad de dataset.json", errors
        )


# ---------------------------------------------------------------------------
# Funciones públicas de carga
# ---------------------------------------------------------------------------


def load_dataset(
    data_dir: Path | str = Path("data"),
    *,
    verify_integrity: bool = True,
) -> DatasetSIRUMBA:
    """Carga y valida todo el conjunto de datos exclusivamente desde data/dataset.json."""
    base_dir = Path(data_dir)
    dataset_path = base_dir / "dataset.json"

    if verify_integrity:
        verify_dataset_integrity(base_dir, raise_on_error=True)

    if not dataset_path.is_file():
        raise DatasetValidationError(f"No se encontró el archivo {dataset_path}")

    try:
        raw = json.loads(dataset_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetValidationError(
            f"No se pudo leer o decodificar {dataset_path}: {exc}"
        ) from exc

    if not isinstance(raw, dict):
        raise DatasetValidationError("La raíz de dataset.json debe ser un objeto JSON.")

    if "metadatos" not in raw or "tablas" not in raw:
        raise DatasetValidationError(
            "dataset.json debe contener las claves raíz 'metadatos' y 'tablas'."
        )

    metadatos = _parse_metadata(raw["metadatos"], ctx="dataset.metadatos")

    tablas = raw["tablas"]
    if not isinstance(tablas, dict):
        raise DatasetValidationError("La clave 'tablas' de dataset.json debe ser un objeto.")

    faltantes = [tbl for tbl in EXPECTED_TABLES if tbl not in tablas]
    if faltantes:
        raise DatasetValidationError(
            "Faltan tablas obligatorias en dataset.json",
            [f"Tabla faltante: {tbl}" for tbl in faltantes],
        )

    errors: list[str] = []
    sedes = _parse_rows(tablas, "sedes", _parse_sede, errors)
    bodegas = _parse_rows(tablas, "bodegas", _parse_bodega, errors)
    grupos_inventario = _parse_rows(
        tablas, "grupos_inventario", _parse_grupo_inventario, errors
    )
    marcas = _parse_rows(tablas, "marcas", _parse_marca, errors)
    productos = _parse_rows(tablas, "productos", _parse_producto, errors)
    terceros = _parse_rows(tablas, "terceros", _parse_tercero, errors)
    proveedores = _parse_rows(tablas, "proveedores", _parse_proveedor, errors)
    condiciones_compra = _parse_rows(
        tablas, "condiciones_compra", _parse_condicion_compra, errors
    )
    producto_presentaciones = _parse_rows(
        tablas, "producto_presentaciones", _parse_producto_presentacion, errors
    )
    combos = _parse_rows(tablas, "combos", _parse_combo, errors)
    combo_detalles = _parse_rows(
        tablas, "combo_detalles", _parse_combo_detalle, errors
    )
    cobertura_ventas = _parse_rows(
        tablas, "cobertura_ventas", _parse_cobertura_venta, errors
    )
    venta_recibos = _parse_rows(tablas, "venta_recibos", _parse_venta_recibo, errors)
    venta_recibo_detalles = _parse_rows(
        tablas, "venta_recibo_detalles", _parse_venta_recibo_detalle, errors
    )
    ventas_diarias = _parse_rows(tablas, "ventas_diarias", _parse_venta_diaria, errors)
    producto_existencias = _parse_rows(
        tablas, "producto_existencias", _parse_producto_existencia, errors
    )
    inventario_existencia_niveles = _parse_rows(
        tablas, "inventario_existencia_niveles", _parse_inventario_nivel, errors
    )
    ordenes_compra_operativas = _parse_rows(
        tablas, "ordenes_compra_operativas", _parse_orden_compra_operativa, errors
    )
    ordenes_compra_operativas_detalles = _parse_rows(
        tablas,
        "ordenes_compra_operativas_detalles",
        _parse_orden_compra_operativa_detalle,
        errors,
    )
    compras_pendientes = _parse_rows(
        tablas, "compras_pendientes", _parse_compra_pendiente, errors
    )
    usuarios_prueba = _parse_rows(
        tablas, "usuarios_prueba", _parse_usuario_prueba, errors
    )
    usuario_sede_permisos = _parse_rows(
        tablas, "usuario_sede_permisos", _parse_usuario_sede_permiso, errors
    )

    if errors:
        raise DatasetValidationError(
            "Falló la validación de tipos, fechas o campos obligatorios en dataset.json",
            errors,
        )

    dataset = DatasetSIRUMBA(
        metadatos=metadatos,
        sedes=sedes,
        bodegas=bodegas,
        grupos_inventario=grupos_inventario,
        marcas=marcas,
        productos=productos,
        terceros=terceros,
        proveedores=proveedores,
        condiciones_compra=condiciones_compra,
        producto_presentaciones=producto_presentaciones,
        combos=combos,
        combo_detalles=combo_detalles,
        cobertura_ventas=cobertura_ventas,
        venta_recibos=venta_recibos,
        venta_recibo_detalles=venta_recibo_detalles,
        ventas_diarias=ventas_diarias,
        producto_existencias=producto_existencias,
        inventario_existencia_niveles=inventario_existencia_niveles,
        ordenes_compra_operativas=ordenes_compra_operativas,
        ordenes_compra_operativas_detalles=ordenes_compra_operativas_detalles,
        compras_pendientes=compras_pendientes,
        usuarios_prueba=usuarios_prueba,
        usuario_sede_permisos=usuario_sede_permisos,
    )

    _validate_relations(dataset)
    return dataset


def load_metadatos_json(
    data_dir: Path | str = Path("data"),
    *,
    filename: str = "metadatos.json",
) -> DatasetMetadatos:
    """Lee y valida data/metadatos.json para contrastar conteos y metadatos de corte."""
    metadatos_path = Path(data_dir) / filename
    if not metadatos_path.is_file():
        raise DatasetValidationError(f"No se encontró {metadatos_path}")
    try:
        raw = json.loads(metadatos_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise DatasetValidationError(
            f"No se pudo leer o decodificar {metadatos_path}: {exc}"
        ) from exc
    return _parse_metadata(raw, ctx=filename)
