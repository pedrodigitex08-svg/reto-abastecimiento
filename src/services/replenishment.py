"""Orquestador puro del motor de recomendación de abastecimiento SIRUMBA."""

from __future__ import annotations

import math
from collections import defaultdict
from datetime import date

from src.domain.enums import (
    CodigoAlerta,
    PrioridadAbastecimiento,
    TipoBodega,
    etiqueta_alerta,
)
from src.domain.models import (
    AlertaAbastecimiento,
    Bodega,
    CompraPendiente,
    CondicionCompra,
    DatasetSIRUMBA,
    InventarioExistenciaNivel,
    Producto,
    VentaDiaria,
)
from src.domain.results import (
    DesgloseNumerico,
    ProductoExcluido,
    RecomendacionAbastecimiento,
    ResultadoDemanda,
    ResultadoInventario,
    ResultadoTransito,
    ResumenAbastecimiento,
)
from src.services.demand import calculate_demand, validate_horizon_and_cutoff
from src.services.inventory import evaluate_inventory
from src.services.permissions import resolve_authorization
from src.services.transit import evaluate_transit

PRIORIDAD_ORDEN: dict[PrioridadAbastecimiento, int] = {
    PrioridadAbastecimiento.REQUIERE_REVISION: 0,
    PrioridadAbastecimiento.CRITICA: 1,
    PrioridadAbastecimiento.ALTA: 2,
    PrioridadAbastecimiento.MEDIA: 3,
    PrioridadAbastecimiento.BAJA: 4,
    PrioridadAbastecimiento.SIN_COMPRA: 5,
}

_PRIORIDAD_TEXTO: dict[PrioridadAbastecimiento, str] = {
    PrioridadAbastecimiento.REQUIERE_REVISION: "requiere revisión",
    PrioridadAbastecimiento.CRITICA: "crítica",
    PrioridadAbastecimiento.ALTA: "alta",
    PrioridadAbastecimiento.MEDIA: "media",
    PrioridadAbastecimiento.BAJA: "baja",
    PrioridadAbastecimiento.SIN_COMPRA: "sin compra",
}


def _classify_catalog(
    productos: tuple[Producto, ...],
) -> tuple[list[Producto], tuple[ProductoExcluido, ...]]:
    """Separa productos elegibles (activo=1 y controla_inventario=1) de excluidos."""
    elegibles: list[Producto] = []
    excluidos: list[ProductoExcluido] = []

    for producto in sorted(productos, key=lambda p: p.id):
        if producto.activo and producto.controla_inventario:
            elegibles.append(producto)
            continue

        if not producto.activo and not producto.controla_inventario:
            motivo = "Producto inactivo (activo = 0) y sin control de inventario (controla_inventario = 0)."
        elif not producto.activo:
            motivo = "Producto inactivo (activo = 0); se conserva historial pero no se recomienda compra."
        else:
            motivo = "Producto sin control de inventario (controla_inventario = 0); no aplica reposición."

        excluidos.append(
            ProductoExcluido(
                producto_id=producto.id,
                codigo=producto.codigo,
                nombre=producto.nombre,
                activo=producto.activo,
                controla_inventario=producto.controla_inventario,
                motivo=motivo,
            )
        )

    return elegibles, tuple(excluidos)


def _apply_commercial_constraints(
    necesidad_neta: int,
    condicion: CondicionCompra | None,
) -> int:
    """Aplica cantidad_minima_compra y redondeo hacia arriba al multiplo_compra."""
    if necesidad_neta <= 0:
        return 0
    if condicion is None:
        return necesidad_neta
    base = max(necesidad_neta, condicion.cantidad_minima_compra)
    return math.ceil(base / condicion.multiplo_compra) * condicion.multiplo_compra


def _classify_priority(
    *,
    disponibilidad_real: int | None,
    transito_confiable: int,
    cantidad_recomendada: int | None,
    demanda_estimada: float | None,
    dias_cobertura_actual: float | None,
    dias_reposicion: int,
    horizonte_dias: int,
    nivel: InventarioExistenciaNivel | None,
) -> PrioridadAbastecimiento:
    """Asigna la prioridad determinística de abastecimiento."""
    if disponibilidad_real is None or cantidad_recomendada is None:
        return PrioridadAbastecimiento.REQUIERE_REVISION

    if cantidad_recomendada == 0:
        return PrioridadAbastecimiento.SIN_COMPRA

    existencia_vital = nivel.existencia_vital if nivel is not None else None
    existencia_minima = nivel.existencia_minima if nivel is not None else None

    if (
        disponibilidad_real == 0
        or (existencia_vital is not None and disponibilidad_real <= existencia_vital)
        or (dias_cobertura_actual is not None and dias_cobertura_actual < dias_reposicion)
    ):
        return PrioridadAbastecimiento.CRITICA

    if (
        (existencia_minima is not None and disponibilidad_real <= existencia_minima)
        or (
            dias_cobertura_actual is not None
            and dias_cobertura_actual < (horizonte_dias * 0.5)
        )
    ):
        return PrioridadAbastecimiento.ALTA

    if (
        demanda_estimada is not None
        and (disponibilidad_real + transito_confiable) >= demanda_estimada
    ):
        return PrioridadAbastecimiento.BAJA

    return PrioridadAbastecimiento.MEDIA


def _build_justification(
    *,
    bodega: Bodega,
    dem_res: ResultadoDemanda,
    inv_res: ResultadoInventario,
    trn_res: ResultadoTransito,
    nivel: InventarioExistenciaNivel | None,
    condicion: CondicionCompra | None,
    stock_seguridad: int | None,
    stock_objetivo: float | None,
    necesidad_neta: int | None,
    cantidad_recomendada: int | None,
    stock_proyectado_post_compra: int | None,
    inversion_cop: int | None,
    prioridad: PrioridadAbastecimiento,
    alertas: tuple[AlertaAbastecimiento, ...],
) -> str:
    """Construye una explicación auditable en español claro para la recomendación."""
    partes: list[str] = []

    # 1. Inventario
    if not inv_res.registro_encontrado:
        partes.append(
            "Sin registro de inventario en esta bodega; no se asume saldo cero y requiere verificación física."
        )
    elif inv_res.es_inconsistente:
        partes.append(
            f"Reserva mayor al stock físico ({inv_res.cantidad_reservada} reservadas frente a "
            f"{inv_res.cantidad_fisica} físicas); el saldo no es fiable y requiere revisión."
        )
    else:
        partes.append(
            f"Disponible real: {inv_res.disponibilidad_real} und. "
            f"({inv_res.cantidad_fisica} físicas menos {inv_res.cantidad_reservada} reservadas)."
        )

    # 2. Demanda o regla de bodega de distribución
    if bodega.tipo_bodega == TipoBodega.DISTRIBUCION or not bodega.permite_ventas:
        if nivel is not None and nivel.existencia_minima is not None:
            partes.append(
                f"Bodega central (sin venta en tienda): evaluada por niveles configurados "
                f"(mínimo {nivel.existencia_minima}, seguridad {stock_seguridad}, "
                f"máximo {nivel.existencia_maxima if nivel.existencia_maxima is not None else 'N/D'}; "
                f"objetivo {int(stock_objetivo) if stock_objetivo is not None else 'N/D'} und.)."
            )
        else:
            partes.append(
                "Bodega central (sin venta en tienda) sin nivel mínimo configurado; requiere revisión."
            )
    else:
        if dem_res.demanda_estimada is None:
            partes.append(
                "Sin historial de ventas observadas hasta la fecha de corte; no se estima demanda."
            )
        elif dem_res.metodo == "PROMEDIO_SIMPLE_CORTO":
            partes.append(
                f"Demanda estimada: {dem_res.demanda_estimada:.2f} und. en {dem_res.horizonte_dias} días "
                f"(pocas ventas registradas: promedio de {dem_res.demanda_diaria_promedio:.2f} und/día "
                f"en {dem_res.dias_observados} días observados)."
            )
        else:
            partes.append(
                f"Demanda proyectada: {dem_res.demanda_estimada:.2f} und. en {dem_res.horizonte_dias} días "
                f"(estacionalidad por día de la semana con {dem_res.dias_observados} días observados)."
            )

    # 3. Tránsito confiable e incertidumbres
    if trn_res.transito_confiable > 0:
        n_ord = len(trn_res.lineas_confiables)
        etiqueta_ord = "orden enviada" if n_ord == 1 else "órdenes enviadas"
        partes.append(
            f"En tránsito confiable dentro del período: {trn_res.transito_confiable} und. "
            f"({n_ord} {etiqueta_ord})."
        )
    else:
        partes.append("En tránsito confiable: 0 und.")

    if trn_res.incertidumbres:
        codigos_inc = ", ".join(
            f"{etiqueta_alerta(inc.codigo_alerta)} ({inc.saldo_pendiente} und., OC #{inc.orden_id})"
            for inc in trn_res.incertidumbres
        )
        partes.append(f"Órdenes no sumadas al tránsito por incertidumbre: {codigos_inc}.")

    # 4. Necesidad, ajuste comercial e inversión
    prioridad_txt = _PRIORIDAD_TEXTO.get(prioridad, prioridad.value)
    if cantidad_recomendada is None:
        partes.append(f"No se sugiere compra automática (prioridad: {prioridad_txt}).")
    elif cantidad_recomendada == 0:
        partes.append(
            f"Cobertura suficiente para el período (faltante neto: 0 und.; prioridad: {prioridad_txt})."
        )
    else:
        if stock_seguridad is not None and (
            bodega.permite_ventas and bodega.tipo_bodega != TipoBodega.DISTRIBUCION
        ):
            origen_seg = (
                "configurado"
                if (nivel is not None and nivel.existencia_seguridad is not None)
                else "estimado por respaldo según plazo de reposición"
            )
            partes.append(f"Stock de seguridad: {stock_seguridad} und. ({origen_seg}).")

        if condicion is not None:
            ajuste = (
                f"Faltante neto de {necesidad_neta} und.; se sugiere comprar {cantidad_recomendada} und. "
                f"(mínimo {condicion.cantidad_minima_compra}, lote de {condicion.multiplo_compra})."
            )
        else:
            ajuste = f"Cantidad sugerida: {cantidad_recomendada} und."
        partes.append(ajuste)

        if inversion_cop is None:
            partes.append("Sin costo unitario registrado: inversión en COP no disponible.")
        else:
            partes.append(f"Inversión estimada: ${inversion_cop:,} COP.")

        if (
            nivel is not None
            and nivel.existencia_maxima is not None
            and stock_proyectado_post_compra is not None
            and stock_proyectado_post_compra > nivel.existencia_maxima
        ):
            if stock_objetivo is not None and stock_objetivo > nivel.existencia_maxima:
                partes.append(
                    f"El stock objetivo para el horizonte de {dem_res.horizonte_dias} días "
                    f"({stock_objetivo:.2f} und.) ya supera el máximo configurado "
                    f"({nivel.existencia_maxima} und.), proyectando {stock_proyectado_post_compra} und. "
                    "tras el ajuste comercial."
                )
            else:
                partes.append(
                    f"Al ajustar al mínimo/lote del proveedor, el stock proyectado "
                    f"({stock_proyectado_post_compra} und.) supera el máximo configurado "
                    f"({nivel.existencia_maxima} und.)."
                )

    # 5. Etiquetas de alerta resumidas si existen
    if alertas:
        etiquetas = ", ".join(dict.fromkeys(etiqueta_alerta(a.codigo) for a in alertas))
        partes.append(f"Alertas: {etiquetas}.")

    return " ".join(partes)


def generate_replenishment_plan(
    dataset: DatasetSIRUMBA,
    *,
    usuario_id: int,
    sede_id: int | None = None,
    horizonte_dias: int = 14,
    fecha_corte: date | None = None,
) -> ResumenAbastecimiento:
    """Ejecuta el motor determinístico de recomendación de abastecimiento.

    Parameters
    ----------
    dataset:
        Conjunto de datos validado en memoria (``DatasetSIRUMBA``).
    usuario_id:
        Identificador del actor autenticado (validado contra ``usuarios_prueba``).
    sede_id:
        Filtro opcional de sede. Debe pertenecer a las sedes autorizadas del usuario.
    horizonte_dias:
        Horizonte de proyección en días calendario (>= 1; por defecto 14).
    fecha_corte:
        Fecha de corte explícita. Si se omite, se toma ``dataset.metadatos.fecha_corte``
        (nunca se usa la fecha actual del sistema).
    """
    corte_efectivo = fecha_corte if fecha_corte is not None else dataset.metadatos.fecha_corte
    fecha_inicio, fecha_fin = validate_horizon_and_cutoff(corte_efectivo, horizonte_dias)

    contexto = resolve_authorization(dataset, usuario_id=usuario_id, sede_id=sede_id)
    elegibles, excluidos = _classify_catalog(dataset.productos)

    # Índices en memoria para evaluación O(1) por par (producto_id, bodega_id)
    grupos_por_id = {g.id: g for g in dataset.grupos_inventario}
    marcas_por_id = {m.id: m for m in dataset.marcas}
    terceros_por_id = {t.id: t for t in dataset.terceros}
    proveedores_por_id = {p.id: p for p in dataset.proveedores}
    condiciones_activas = {
        c.producto_id: c for c in dataset.condiciones_compra if c.activo
    }
    existencias_por_par = {
        (e.producto_id, e.bodega_id): e for e in dataset.producto_existencias
    }
    niveles_activos_por_par = {
        (n.producto_id, n.bodega_id): n
        for n in dataset.inventario_existencia_niveles
        if n.activo
    }

    ventas_por_par: dict[tuple[int, int], list[VentaDiaria]] = defaultdict(list)
    for venta in dataset.ventas_diarias:
        ventas_por_par[(venta.producto_id, venta.bodega_id)].append(venta)

    compras_por_par: dict[tuple[int, int], list[CompraPendiente]] = defaultdict(list)
    for compra in dataset.compras_pendientes:
        compras_por_par[(compra.producto_id, compra.bodega_id)].append(compra)

    recomendaciones: list[RecomendacionAbastecimiento] = []

    for bodega in contexto.bodegas_consultadas:
        sede = dataset.sede_de_bodega(bodega.id)
        es_distribucion = (
            bodega.tipo_bodega == TipoBodega.DISTRIBUCION or not bodega.permite_ventas
        )

        for producto in elegibles:
            par = (producto.id, bodega.id)
            existencia = existencias_por_par.get(par)
            nivel = niveles_activos_por_par.get(par)
            condicion = condiciones_activas.get(producto.id)

            dem_res = calculate_demand(
                producto_id=producto.id,
                bodega=bodega,
                ventas_par=ventas_por_par.get(par, ()),
                fecha_corte=corte_efectivo,
                horizonte_dias=horizonte_dias,
            )
            inv_res = evaluate_inventory(
                producto_id=producto.id,
                bodega_id=bodega.id,
                existencia=existencia,
            )
            trn_res = evaluate_transit(
                producto_id=producto.id,
                bodega_id=bodega.id,
                compras_par=compras_por_par.get(par, ()),
                fecha_corte=corte_efectivo,
                fecha_fin_horizonte=fecha_fin,
            )

            alertas: list[AlertaAbastecimiento] = [
                *inv_res.alertas,
                *dem_res.alertas,
                *trn_res.alertas,
            ]

            dias_reposicion = (
                nivel.dias_reposicion
                if nivel is not None
                else (condicion.dias_reposicion if condicion is not None else 0)
            )

            disponibilidad_con_transito: int | None = (
                inv_res.disponibilidad_real + trn_res.transito_confiable
                if inv_res.disponibilidad_real is not None
                else None
            )

            dias_cobertura_actual: float | None = None
            if (
                inv_res.disponibilidad_real is not None
                and dem_res.demanda_diaria_promedio is not None
                and dem_res.demanda_diaria_promedio > 0
            ):
                dias_cobertura_actual = round(
                    inv_res.disponibilidad_real / dem_res.demanda_diaria_promedio, 2
                )

            stock_seguridad: int | None = None
            stock_objetivo: float | None = None
            necesidad_bruta: float | None = None
            necesidad_neta: int | None = None
            cantidad_recomendada: int | None = None
            stock_proyectado_post_compra: int | None = None

            if inv_res.disponibilidad_real is not None:
                if es_distribucion:
                    if nivel is None or nivel.existencia_minima is None:
                        alertas.append(
                            AlertaAbastecimiento(
                                codigo=CodigoAlerta.NIVEL_NO_CONFIGURADO,
                                mensaje=(
                                    f"Bodega de distribución {bodega.id} sin existencia_minima "
                                    f"configurada para producto {producto.id}; requiere revisión."
                                ),
                            )
                        )
                    else:
                        if nivel.existencia_seguridad is None:
                            stock_seguridad = 0
                            alertas.append(
                                AlertaAbastecimiento(
                                    codigo=CodigoAlerta.NIVEL_NO_CONFIGURADO,
                                    mensaje=(
                                        f"existencia_seguridad nula en bodega de distribución "
                                        f"{bodega.id} para producto {producto.id}; se usa 0."
                                    ),
                                )
                            )
                        else:
                            stock_seguridad = nivel.existencia_seguridad

                        objetivo_bruto = nivel.existencia_minima + stock_seguridad
                        if nivel.existencia_maxima is not None:
                            objetivo_tope = min(objetivo_bruto, nivel.existencia_maxima)
                        else:
                            objetivo_tope = objetivo_bruto
                        stock_objetivo = float(objetivo_tope)

                        assert disponibilidad_con_transito is not None
                        if disponibilidad_con_transito < nivel.existencia_minima:
                            necesidad_bruta = round(
                                stock_objetivo - disponibilidad_con_transito, 4
                            )
                            necesidad_neta = max(0, math.ceil(round(necesidad_bruta, 6)))
                        else:
                            necesidad_bruta = 0.0
                            necesidad_neta = 0
                else:
                    if dem_res.demanda_estimada is not None:
                        if nivel is not None and nivel.existencia_seguridad is not None:
                            stock_seguridad = nivel.existencia_seguridad
                        else:
                            demanda_diaria = dem_res.demanda_diaria_promedio or 0.0
                            stock_seguridad = math.ceil(
                                round(demanda_diaria * dias_reposicion, 6)
                            )
                            alertas.append(
                                AlertaAbastecimiento(
                                    codigo=CodigoAlerta.NIVEL_NO_CONFIGURADO,
                                    mensaje=(
                                        f"Nivel de existencia_seguridad no configurado para producto "
                                        f"{producto.id} en bodega {bodega.id}; se calculó respaldo "
                                        f"ceil({demanda_diaria:.4f} × {dias_reposicion}) = {stock_seguridad} und."
                                    ),
                                )
                            )

                        stock_objetivo = round(
                            dem_res.demanda_estimada + stock_seguridad, 2
                        )
                        assert disponibilidad_con_transito is not None
                        necesidad_bruta = round(
                            stock_objetivo - disponibilidad_con_transito, 4
                        )
                        necesidad_neta = max(0, math.ceil(round(necesidad_bruta, 6)))

                if necesidad_neta is not None:
                    cantidad_recomendada = _apply_commercial_constraints(
                        necesidad_neta, condicion
                    )
                    assert disponibilidad_con_transito is not None
                    stock_proyectado_post_compra = (
                        disponibilidad_con_transito + cantidad_recomendada
                    )

                    if (
                        cantidad_recomendada > 0
                        and nivel is not None
                        and nivel.existencia_maxima is not None
                        and stock_proyectado_post_compra > nivel.existencia_maxima
                    ):
                        min_txt = condicion.cantidad_minima_compra if condicion else "N/A"
                        mult_txt = condicion.multiplo_compra if condicion else "N/A"
                        if (
                            stock_objetivo is not None
                            and stock_objetivo > nivel.existencia_maxima
                        ):
                            msg_max = (
                                f"El stock objetivo para el horizonte de {horizonte_dias} días "
                                f"({stock_objetivo:.2f} und.) ya supera existencia_maxima "
                                f"({nivel.existencia_maxima} und.) antes del ajuste comercial; "
                                f"con mínimo={min_txt} y múltiplo={mult_txt}, el stock proyectado "
                                f"alcanza {stock_proyectado_post_compra} und."
                            )
                        else:
                            msg_max = (
                                f"Al aplicar las restricciones comerciales (mínimo={min_txt}, "
                                f"múltiplo={mult_txt}), el stock proyectado "
                                f"({stock_proyectado_post_compra} und.) supera existencia_maxima "
                                f"({nivel.existencia_maxima} und.)."
                            )
                        alertas.append(
                            AlertaAbastecimiento(
                                codigo=CodigoAlerta.SUPERA_STOCK_MAXIMO_POR_MULTIPLO,
                                mensaje=msg_max,
                            )
                        )

            costo_unitario = condicion.costo_unitario_cop if condicion is not None else None
            inversion_cop: int | None
            if cantidad_recomendada is None:
                inversion_cop = None
            elif cantidad_recomendada == 0:
                inversion_cop = 0
            elif costo_unitario is None:
                inversion_cop = None
                alertas.append(
                    AlertaAbastecimiento(
                        codigo=CodigoAlerta.COSTO_DESCONOCIDO,
                        mensaje=(
                            f"El producto {producto.id} ({producto.nombre}) tiene costo unitario "
                            "nulo en condiciones_compra; la inversión en COP se reporta como desconocida."
                        ),
                    )
                )
            else:
                inversion_cop = cantidad_recomendada * costo_unitario

            prioridad = _classify_priority(
                disponibilidad_real=inv_res.disponibilidad_real,
                transito_confiable=trn_res.transito_confiable,
                cantidad_recomendada=cantidad_recomendada,
                demanda_estimada=dem_res.demanda_estimada,
                dias_cobertura_actual=dias_cobertura_actual,
                dias_reposicion=dias_reposicion,
                horizonte_dias=horizonte_dias,
                nivel=nivel,
            )

            alertas_tupla = tuple(alertas)
            justificacion = _build_justification(
                bodega=bodega,
                dem_res=dem_res,
                inv_res=inv_res,
                trn_res=trn_res,
                nivel=nivel,
                condicion=condicion,
                stock_seguridad=stock_seguridad,
                stock_objetivo=stock_objetivo,
                necesidad_neta=necesidad_neta,
                cantidad_recomendada=cantidad_recomendada,
                stock_proyectado_post_compra=stock_proyectado_post_compra,
                inversion_cop=inversion_cop,
                prioridad=prioridad,
                alertas=alertas_tupla,
            )

            proveedor_id = condicion.proveedor_id if condicion is not None else None
            proveedor_nombre: str | None = None
            if proveedor_id is not None and proveedor_id in proveedores_por_id:
                tercero_id = proveedores_por_id[proveedor_id].tercero_id
                if tercero_id in terceros_por_id:
                    proveedor_nombre = terceros_por_id[tercero_id].nombre

            desglose = DesgloseNumerico(
                horizonte_dias=horizonte_dias,
                fecha_corte=corte_efectivo,
                fecha_inicio_horizonte=fecha_inicio,
                fecha_fin_horizonte=fecha_fin,
                metodo_demanda=dem_res.metodo,
                dias_observados=dem_res.dias_observados,
                dias_excluidos_sin_cobertura=dem_res.dias_sin_cobertura,
                dias_excluidos_previo_alta=dem_res.dias_previo_alta,
                dias_excluidos_no_aplica=dem_res.dias_no_aplica,
                demanda_diaria_promedio=dem_res.demanda_diaria_promedio,
                demanda_estimada=dem_res.demanda_estimada,
                cantidad_fisica=inv_res.cantidad_fisica,
                cantidad_reservada=inv_res.cantidad_reservada,
                disponibilidad_real=inv_res.disponibilidad_real,
                transito_confiable=trn_res.transito_confiable,
                disponibilidad_con_transito=disponibilidad_con_transito,
                dias_cobertura_actual=dias_cobertura_actual,
                existencia_vital=nivel.existencia_vital if nivel is not None else None,
                existencia_minima=nivel.existencia_minima if nivel is not None else None,
                existencia_seguridad_configurada=(
                    nivel.existencia_seguridad if nivel is not None else None
                ),
                existencia_maxima=nivel.existencia_maxima if nivel is not None else None,
                dias_reposicion=dias_reposicion,
                stock_seguridad_aplicado=stock_seguridad,
                stock_objetivo=stock_objetivo,
                necesidad_bruta=necesidad_bruta,
                necesidad_neta=necesidad_neta,
                cantidad_minima_compra=(
                    condicion.cantidad_minima_compra if condicion is not None else None
                ),
                multiplo_compra=(
                    condicion.multiplo_compra if condicion is not None else None
                ),
                cantidad_recomendada=cantidad_recomendada,
                costo_unitario_cop=costo_unitario,
                inversion_cop=inversion_cop,
                stock_proyectado_post_compra=stock_proyectado_post_compra,
            )

            recomendaciones.append(
                RecomendacionAbastecimiento(
                    sede_id=sede.id,
                    sede_codigo=sede.codigo,
                    sede_nombre=sede.nombre,
                    sede_color_identidad=sede.color_identidad,
                    sede_color_texto=sede.color_texto,
                    bodega_id=bodega.id,
                    bodega_codigo=bodega.codigo,
                    bodega_nombre=bodega.nombre,
                    tipo_bodega=bodega.tipo_bodega,
                    producto_id=producto.id,
                    producto_codigo=producto.codigo,
                    producto_nombre=producto.nombre,
                    grupo_inventario=grupos_por_id[producto.grupo_inventario_id].nombre,
                    marca=marcas_por_id[producto.marca_id].nombre,
                    unidad_etiqueta=producto.unidad_etiqueta,
                    proveedor_id=proveedor_id,
                    proveedor_nombre=proveedor_nombre,
                    prioridad=prioridad,
                    demanda_estimada=dem_res.demanda_estimada,
                    disponibilidad_real=inv_res.disponibilidad_real,
                    transito_confiable=trn_res.transito_confiable,
                    cantidad_recomendada=cantidad_recomendada,
                    costo_unitario_cop=costo_unitario,
                    inversion_cop=inversion_cop,
                    alertas=alertas_tupla,
                    justificacion=justificacion,
                    desglose=desglose,
                )
            )

    recomendaciones.sort(
        key=lambda r: (
            PRIORIDAD_ORDEN[r.prioridad],
            r.desglose.dias_cobertura_actual
            if r.desglose.dias_cobertura_actual is not None
            else float("inf"),
            r.disponibilidad_real if r.disponibilidad_real is not None else -1,
            -(r.cantidad_recomendada or 0),
            r.sede_id,
            r.bodega_id,
            r.producto_id,
        )
    )

    conteo_por_prioridad = {p.value: 0 for p in PrioridadAbastecimiento}
    for rec in recomendaciones:
        conteo_por_prioridad[rec.prioridad.value] += 1

    inversion_total_conocida = sum(
        rec.inversion_cop
        for rec in recomendaciones
        if rec.inversion_cop is not None and (rec.cantidad_recomendada or 0) > 0
    )
    items_costo_desconocido = sum(
        1
        for rec in recomendaciones
        if any(a.codigo == CodigoAlerta.COSTO_DESCONOCIDO for a in rec.alertas)
    )
    total_con_compra = sum(
        1 for rec in recomendaciones if (rec.cantidad_recomendada or 0) > 0
    )
    items_con_alertas = sum(1 for rec in recomendaciones if rec.alertas)

    return ResumenAbastecimiento(
        usuario_id=contexto.usuario.id,
        usuario_nombre=contexto.usuario.nombre,
        fecha_corte=corte_efectivo,
        fecha_inicio_horizonte=fecha_inicio,
        fecha_fin_horizonte=fecha_fin,
        horizonte_dias=horizonte_dias,
        sedes_consultadas=contexto.sedes_consultadas,
        bodegas_consultadas=contexto.bodegas_consultadas,
        total_pares_evaluados=len(recomendaciones),
        total_recomendaciones_compra=total_con_compra,
        conteo_por_prioridad=conteo_por_prioridad,
        inversion_total_conocida_cop=inversion_total_conocida,
        items_con_costo_desconocido=items_costo_desconocido,
        items_con_alertas=items_con_alertas,
        recomendaciones=tuple(recomendaciones),
        productos_excluidos=excluidos,
    )
