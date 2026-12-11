"""Interfaz de línea de comandos (CLI) de solo lectura para SIRUMBA."""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from src.data.integrity import verify_dataset_integrity
from src.data.loader import load_dataset
from src.domain.enums import CodigoAlerta, PrioridadAbastecimiento, etiqueta_alerta
from src.domain.exceptions import (
    AuthorizationError,
    DatasetValidationError,
    IntegrityVerificationError,
)
from src.domain.results import RecomendacionAbastecimiento, ResumenAbastecimiento
from src.services.replenishment import generate_replenishment_plan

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


def _configure_utf8_streams() -> None:
    """Asegura salida UTF-8 limpia en consolas Windows sin lanzar error si no aplica."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:  # pragma: no cover - depende del host de consola
                pass


def _parse_prioridad(valor: str) -> PrioridadAbastecimiento:
    normalizado = valor.strip().upper()
    try:
        return PrioridadAbastecimiento(normalizado)
    except ValueError as exc:
        permitidas = ", ".join(p.value for p in PrioridadAbastecimiento)
        raise argparse.ArgumentTypeError(
            f"Prioridad inválida '{valor}'. Valores permitidos: {permitidas}."
        ) from exc


def _parse_positive_int(nombre: str, minimo: int = 1, maximo: int | None = None):
    def _validator(valor: str) -> int:
        try:
            numero = int(valor)
        except ValueError as exc:
            raise argparse.ArgumentTypeError(
                f"{nombre} debe ser un entero válido (recibido: '{valor}')."
            ) from exc
        if numero < minimo or (maximo is not None and numero > maximo):
            rango = f"entre {minimo} y {maximo}" if maximo is not None else f">= {minimo}"
            raise argparse.ArgumentTypeError(
                f"{nombre} debe estar {rango} (recibido: {numero})."
            )
        return numero

    return _validator


def build_parser() -> argparse.ArgumentParser:
    """Construye el parser de argumentos del comando CLI."""
    parser = argparse.ArgumentParser(
        prog="python -m src.cli",
        description=(
            "Motor determinístico de recomendación de abastecimiento SIRUMBA (solo lectura)."
        ),
    )
    parser.add_argument(
        "--usuario-id",
        type=_parse_positive_int("--usuario-id", minimo=1),
        required=True,
        help="ID del actor autenticado (ej. 9001, 9002, 9003, 9004).",
    )
    parser.add_argument(
        "--horizonte",
        type=_parse_positive_int("--horizonte", minimo=1, maximo=365),
        default=14,
        help="Horizonte de proyección en días calendario (1 a 365; por defecto 14).",
    )
    parser.add_argument(
        "--sede-id",
        type=_parse_positive_int("--sede-id", minimo=1),
        default=None,
        help="Filtrar por una sede_id específica autorizada para el usuario.",
    )
    parser.add_argument(
        "--prioridad",
        type=_parse_prioridad,
        default=None,
        help="Filtrar por prioridad (REQUIERE_REVISION, CRITICA, ALTA, MEDIA, BAJA, SIN_COMPRA).",
    )
    parser.add_argument(
        "--solo-con-compra",
        action="store_true",
        help="Mostrar únicamente ítems con cantidad recomendada mayor a 0.",
    )
    parser.add_argument(
        "--solo-alertas",
        action="store_true",
        help="Mostrar únicamente ítems que presenten al menos una alerta.",
    )
    parser.add_argument(
        "--formato",
        choices=("tabla", "json"),
        default="tabla",
        help="Formato de salida en consola: tabla (defecto) o json.",
    )
    parser.add_argument(
        "--exportar-csv",
        type=Path,
        default=None,
        help="Ruta opcional para exportar las recomendaciones filtradas en CSV (UTF-8 con BOM).",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="Directorio que contiene dataset.json y manifest_sha256.json (por defecto: data).",
    )
    return parser


def filter_recommendations(
    recomendaciones: Sequence[RecomendacionAbastecimiento],
    *,
    prioridad: PrioridadAbastecimiento | None = None,
    solo_con_compra: bool = False,
    solo_alertas: bool = False,
) -> list[RecomendacionAbastecimiento]:
    """Filtra recomendaciones ya calculadas por el motor sin alterar reglas de negocio."""
    resultado: list[RecomendacionAbastecimiento] = []
    for rec in recomendaciones:
        if prioridad is not None and rec.prioridad != prioridad:
            continue
        if solo_con_compra and (rec.cantidad_recomendada is None or rec.cantidad_recomendada <= 0):
            continue
        if solo_alertas and not rec.alertas:
            continue
        resultado.append(rec)
    return resultado


def recommendation_to_dict(rec: RecomendacionAbastecimiento) -> dict[str, Any]:
    """Serializa una recomendación de dominio a diccionario JSON-compatible."""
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


def recommendations_to_csv_bytes(
    recomendaciones: Sequence[RecomendacionAbastecimiento],
) -> bytes:
    """Genera contenido CSV UTF-8 con BOM a partir de recomendaciones filtradas."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=CSV_COLUMNS, lineterminator="\n")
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
                    f"{rec.demanda_estimada:.2f}" if rec.demanda_estimada is not None else ""
                ),
                "cantidad_fisica": (
                    d.cantidad_fisica if d.cantidad_fisica is not None else ""
                ),
                "cantidad_reservada": (
                    d.cantidad_reservada if d.cantidad_reservada is not None else ""
                ),
                "disponibilidad_real": (
                    rec.disponibilidad_real if rec.disponibilidad_real is not None else ""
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
                    rec.cantidad_recomendada if rec.cantidad_recomendada is not None else ""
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


def _build_filtered_summary(
    resumen: ResumenAbastecimiento,
    filtradas: Sequence[RecomendacionAbastecimiento],
) -> dict[str, Any]:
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
        "total_pares_autorizados": resumen.total_pares_evaluados,
        "total_mostrados": len(filtradas),
        "total_con_compra": items_con_compra,
        "conteo_por_prioridad": conteo_prio,
        "inversion_total_conocida_cop": inversion_conocida,
        "items_con_costo_desconocido": items_costo_desconocido,
        "items_con_alertas": items_con_alertas,
    }


def _truncate(texto: str, max_len: int) -> str:
    if len(texto) <= max_len:
        return texto
    return texto[: max_len - 1] + "…"


_PRIORIDAD_ETIQUETA_CLI: dict[str, str] = {
    PrioridadAbastecimiento.REQUIERE_REVISION.value: "Revisión",
    PrioridadAbastecimiento.CRITICA.value: "Crítica",
    PrioridadAbastecimiento.ALTA.value: "Alta",
    PrioridadAbastecimiento.MEDIA.value: "Media",
    PrioridadAbastecimiento.BAJA.value: "Baja",
    PrioridadAbastecimiento.SIN_COMPRA.value: "Sin compra",
}


def render_table(
    resumen: ResumenAbastecimiento,
    filtradas: Sequence[RecomendacionAbastecimiento],
    sha256_prefix: str,
) -> str:
    """Renderiza una tabla limpia y legible en español para consola."""
    kpis = _build_filtered_summary(resumen, filtradas)
    sedes_txt = ", ".join(f"{s.codigo} ({s.nombre})" for s in resumen.sedes_consultadas)

    resumen_prio = " | ".join(
        f"{_PRIORIDAD_ETIQUETA_CLI.get(k, k)}: {v}"
        for k, v in kpis["conteo_por_prioridad"].items()
    )

    lines: list[str] = [
        "=" * 116,
        "SIRUMBA — PLAN DE ABASTECIMIENTO (SOLO LECTURA)",
        "=" * 116,
        f"Perfil           : {resumen.usuario_id} — {resumen.usuario_nombre}",
        f"Sedes autorizadas: {sedes_txt}",
        f"Corte y período  : {resumen.fecha_corte.isoformat()} | {resumen.horizonte_dias} días "
        f"({resumen.fecha_inicio_horizonte.isoformat()} a {resumen.fecha_fin_horizonte.isoformat()})",
        f"Integridad datos : SHA-256 verificado ({sha256_prefix}...)",
        "-" * 116,
        f"Resumen          : {kpis['total_mostrados']} mostrados (de {kpis['total_pares_autorizados']} evaluados) | "
        f"A comprar: {kpis['total_con_compra']} | Con alertas: {kpis['items_con_alertas']} | "
        f"Inversión conocida: ${kpis['inversion_total_conocida_cop']:,} COP "
        f"({kpis['items_con_costo_desconocido']} sin costo unitario)",
        f"Prioridades      : {resumen_prio}",
        "=" * 116,
    ]

    if not filtradas:
        lines.append("  (Sin registros para los filtros seleccionados.)")
    else:
        header = (
            f"{'Prioridad':<11} {'Sede':<4} {'Bod':>3} {'ID':>3} "
            f"{'Producto':<34} {'Dem.':>7} {'Disp.':>6} {'Trán.':>5} "
            f"{'Comp.':>6} {'Inversión COP':>14}  {'Alertas'}"
        )
        lines.append(header)
        lines.append("-" * 116)

        for rec in filtradas:
            dem_str = (
                f"{rec.demanda_estimada:.1f}"
                if rec.demanda_estimada is not None
                else "Niveles"
            )
            disp_str = (
                str(rec.disponibilidad_real)
                if rec.disponibilidad_real is not None
                else "Rev."
            )
            comp_str = (
                str(rec.cantidad_recomendada)
                if rec.cantidad_recomendada is not None
                else "Rev."
            )
            if rec.cantidad_recomendada is None:
                inv_str = "-"
            elif rec.inversion_cop is None:
                inv_str = "Sin costo"
            else:
                inv_str = f"${rec.inversion_cop:,}"

            alertas_str = (
                ", ".join(dict.fromkeys(etiqueta_alerta(a.codigo) for a in rec.alertas))
                if rec.alertas
                else "-"
            )
            prio_label = _PRIORIDAD_ETIQUETA_CLI.get(
                rec.prioridad.value, rec.prioridad.value
            )
            lines.append(
                f"{prio_label:<11} {rec.sede_codigo:<4} {rec.bodega_id:>3} "
                f"{rec.producto_id:>3} {_truncate(rec.producto_nombre, 34):<34} "
                f"{dem_str:>7} {disp_str:>6} {rec.transito_confiable:>5} "
                f"{comp_str:>6} {inv_str:>14}  {alertas_str}"
            )

    lines.append("-" * 116)
    lines.append(f"Productos fuera del cálculo ({len(resumen.productos_excluidos)}):")
    for ex in resumen.productos_excluidos:
        lines.append(f"  - [{ex.producto_id}] {ex.codigo} — {ex.nombre}: {ex.motivo}")
    lines.append("=" * 116)
    return "\n".join(lines)


def render_json(
    resumen: ResumenAbastecimiento,
    filtradas: Sequence[RecomendacionAbastecimiento],
    sha256_hash: str,
) -> str:
    """Serializa la salida completa del CLI en JSON legible."""
    payload = {
        "metadatos": {
            "fecha_corte": resumen.fecha_corte.isoformat(),
            "fecha_inicio_horizonte": resumen.fecha_inicio_horizonte.isoformat(),
            "fecha_fin_horizonte": resumen.fecha_fin_horizonte.isoformat(),
            "horizonte_dias": resumen.horizonte_dias,
            "sha256_dataset": sha256_hash,
        },
        "actor": {
            "usuario_id": resumen.usuario_id,
            "usuario_nombre": resumen.usuario_nombre,
            "sedes_consultadas": [
                {
                    "id": s.id,
                    "codigo": s.codigo,
                    "nombre": s.nombre,
                    "color_identidad": s.color_identidad,
                    "color_texto": s.color_texto,
                }
                for s in resumen.sedes_consultadas
            ],
        },
        "resumen": _build_filtered_summary(resumen, filtradas),
        "recomendaciones": [recommendation_to_dict(r) for r in filtradas],
        "productos_excluidos": [
            {
                "producto_id": e.producto_id,
                "codigo": e.codigo,
                "nombre": e.nombre,
                "activo": e.activo,
                "controla_inventario": e.controla_inventario,
                "motivo": e.motivo,
            }
            for e in resumen.productos_excluidos
        ],
    }
    return json.dumps(payload, ensure_ascii=False, indent=2)


def run_cli(argv: Sequence[str] | None = None) -> int:
    """Punto de entrada programático y de consola del CLI."""
    _configure_utf8_streams()
    parser = build_parser()

    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2

    try:
        integrity = verify_dataset_integrity(args.data_dir, raise_on_error=True)
        dataset = load_dataset(args.data_dir, verify_integrity=False)
        resumen = generate_replenishment_plan(
            dataset,
            usuario_id=args.usuario_id,
            sede_id=args.sede_id,
            horizonte_dias=args.horizonte,
        )
    except AuthorizationError as exc:
        print(f"ERROR DE AUTORIZACIÓN: {exc}", file=sys.stderr)
        return 3
    except IntegrityVerificationError as exc:
        print(f"ERROR DE INTEGRIDAD SHA-256: {exc}", file=sys.stderr)
        return 4
    except (DatasetValidationError, ValueError) as exc:
        print(f"ERROR DE VALIDACIÓN: {exc}", file=sys.stderr)
        return 2

    filtradas = filter_recommendations(
        resumen.recomendaciones,
        prioridad=args.prioridad,
        solo_con_compra=args.solo_con_compra,
        solo_alertas=args.solo_alertas,
    )

    if args.exportar_csv is not None:
        try:
            csv_path: Path = args.exportar_csv
            csv_path.parent.mkdir(parents=True, exist_ok=True)
            csv_path.write_bytes(recommendations_to_csv_bytes(filtradas))
        except OSError as exc:
            print(f"ERROR AL EXPORTAR CSV: {exc}", file=sys.stderr)
            return 1

    if args.formato == "json":
        print(render_json(resumen, filtradas, integrity.sha256_calculado))
    else:
        print(render_table(resumen, filtradas, integrity.sha256_calculado[:16]))
        if args.exportar_csv is not None:
            print(f"CSV exportado correctamente en: {args.exportar_csv}")

    return 0
