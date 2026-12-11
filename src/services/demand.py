"""Cálculo determinístico de demanda estimada a partir de ventas_diarias."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime, timedelta

from src.domain.enums import CodigoAlerta, EstadoDatoVenta, TipoBodega
from src.domain.models import AlertaAbastecimiento, Bodega, VentaDiaria
from src.domain.results import ResultadoDemanda

MIN_DIAS_ESTACIONAL = 28
MAX_HORIZONTE_DIAS = 365

_NOMBRES_DIA_SEMANA: tuple[str, ...] = (
    "lunes",
    "martes",
    "miercoles",
    "jueves",
    "viernes",
    "sabado",
    "domingo",
)


def validate_horizon_and_cutoff(
    fecha_corte: date,
    horizonte_dias: int,
) -> tuple[date, date]:
    """Valida la fecha de corte explícita y el horizonte 1 <= H <= 365, retornando [inicio, fin]."""
    if isinstance(fecha_corte, datetime) or not isinstance(fecha_corte, date):
        raise ValueError("fecha_corte debe ser una fecha explícita (datetime.date).")
    if (
        isinstance(horizonte_dias, bool)
        or not isinstance(horizonte_dias, int)
        or horizonte_dias < 1
        or horizonte_dias > MAX_HORIZONTE_DIAS
    ):
        raise ValueError(
            f"horizonte_dias debe ser un entero entre 1 y {MAX_HORIZONTE_DIAS} "
            f"(recibido: {horizonte_dias!r})."
        )
    fecha_inicio = fecha_corte + timedelta(days=1)
    fecha_fin = fecha_corte + timedelta(days=horizonte_dias)
    return fecha_inicio, fecha_fin


def calculate_demand(
    *,
    producto_id: int,
    bodega: Bodega,
    ventas_par: Sequence[VentaDiaria],
    fecha_corte: date,
    horizonte_dias: int = 14,
) -> ResultadoDemanda:
    """Calcula la demanda proyectada para un par (producto, bodega) en H días.

    Reglas aplicadas:
    - Fuente única: ``ventas_diarias`` con ``fecha <= fecha_corte``.
    - Solo las filas con ``estado_dato == OBSERVADA`` entran al denominador.
    - ``SIN_COBERTURA``, ``PREVIO_ALTA`` y ``NO_APLICA`` se excluyen del denominador
      (no equivalen a cero).
    - En bodegas de distribución (``tipo_bodega == 'distribucion'`` o ``permite_ventas == False``)
      no se proyectan ventas directas y se emite ``BODEGA_DISTRIBUCION_SIN_VENTAS_DIRECTAS``.
    - En sedes comerciales:
      * >= 28 días OBSERVADA: promedio por día de la semana (lunes a domingo) proyectado
        día a día sobre ``[fecha_corte + 1, fecha_corte + H]``.
      * 1 a 27 días OBSERVADA: promedio diario simple * H + alerta ``HISTORIAL_CORTO``.
      * 0 días OBSERVADA: demanda ``None`` + alerta ``SIN_HISTORIAL``.
    """
    fecha_inicio, fecha_fin = validate_horizon_and_cutoff(fecha_corte, horizonte_dias)

    filas_hasta_corte = [v for v in ventas_par if v.fecha <= fecha_corte]

    dias_sin_cobertura = sum(
        1 for v in filas_hasta_corte if v.estado_dato == EstadoDatoVenta.SIN_COBERTURA
    )
    dias_previo_alta = sum(
        1 for v in filas_hasta_corte if v.estado_dato == EstadoDatoVenta.PREVIO_ALTA
    )
    dias_no_aplica = sum(
        1 for v in filas_hasta_corte if v.estado_dato == EstadoDatoVenta.NO_APLICA
    )

    if bodega.tipo_bodega == TipoBodega.DISTRIBUCION or not bodega.permite_ventas:
        alerta = AlertaAbastecimiento(
            codigo=CodigoAlerta.BODEGA_DISTRIBUCION_SIN_VENTAS_DIRECTAS,
            mensaje=(
                f"La bodega {bodega.id} ({bodega.nombre}) es de distribución y no registra "
                "ventas directas; se evalúa por separado contra sus niveles configurados."
            ),
        )
        return ResultadoDemanda(
            producto_id=producto_id,
            bodega_id=bodega.id,
            horizonte_dias=horizonte_dias,
            fecha_inicio_horizonte=fecha_inicio,
            fecha_fin_horizonte=fecha_fin,
            metodo="BODEGA_DISTRIBUCION_SIN_VENTAS",
            dias_observados=0,
            dias_sin_cobertura=dias_sin_cobertura,
            dias_previo_alta=dias_previo_alta,
            dias_no_aplica=dias_no_aplica,
            unidades_observadas_total=0,
            demanda_diaria_promedio=None,
            demanda_estimada=None,
            promedios_por_dia_semana=None,
            alertas=(alerta,),
        )

    observadas = [
        v
        for v in filas_hasta_corte
        if v.estado_dato == EstadoDatoVenta.OBSERVADA and v.unidades_vendidas is not None
    ]
    n_obs = len(observadas)

    if n_obs == 0:
        alerta = AlertaAbastecimiento(
            codigo=CodigoAlerta.SIN_HISTORIAL,
            mensaje=(
                f"No existen días OBSERVADA hasta {fecha_corte.isoformat()} para el producto "
                f"{producto_id} en bodega {bodega.id}; no es posible estimar demanda."
            ),
        )
        return ResultadoDemanda(
            producto_id=producto_id,
            bodega_id=bodega.id,
            horizonte_dias=horizonte_dias,
            fecha_inicio_horizonte=fecha_inicio,
            fecha_fin_horizonte=fecha_fin,
            metodo="SIN_HISTORIAL",
            dias_observados=0,
            dias_sin_cobertura=dias_sin_cobertura,
            dias_previo_alta=dias_previo_alta,
            dias_no_aplica=dias_no_aplica,
            unidades_observadas_total=0,
            demanda_diaria_promedio=None,
            demanda_estimada=None,
            promedios_por_dia_semana=None,
            alertas=(alerta,),
        )

    unidades_total = sum(v.unidades_vendidas for v in observadas if v.unidades_vendidas is not None)
    promedio_diario_global = unidades_total / n_obs

    if n_obs < MIN_DIAS_ESTACIONAL:
        demanda_estimada = round(promedio_diario_global * horizonte_dias, 2)
        alerta = AlertaAbastecimiento(
            codigo=CodigoAlerta.HISTORIAL_CORTO,
            mensaje=(
                f"Historial corto: solo {n_obs} días OBSERVADA (< {MIN_DIAS_ESTACIONAL}) "
                f"(excluidos: {dias_previo_alta} PREVIO_ALTA, {dias_sin_cobertura} SIN_COBERTURA). "
                f"Se aplicó promedio diario simple ({promedio_diario_global:.2f} und/día) × {horizonte_dias} días."
            ),
        )
        return ResultadoDemanda(
            producto_id=producto_id,
            bodega_id=bodega.id,
            horizonte_dias=horizonte_dias,
            fecha_inicio_horizonte=fecha_inicio,
            fecha_fin_horizonte=fecha_fin,
            metodo="PROMEDIO_SIMPLE_CORTO",
            dias_observados=n_obs,
            dias_sin_cobertura=dias_sin_cobertura,
            dias_previo_alta=dias_previo_alta,
            dias_no_aplica=dias_no_aplica,
            unidades_observadas_total=unidades_total,
            demanda_diaria_promedio=round(promedio_diario_global, 4),
            demanda_estimada=demanda_estimada,
            promedios_por_dia_semana=None,
            alertas=(alerta,),
        )

    # >= 28 días OBSERVADA: promedio por día de la semana proyectado sobre los días calendario del horizonte
    sumas_dia: list[int] = [0] * 7
    conteos_dia: list[int] = [0] * 7
    for venta in observadas:
        wd = venta.fecha.weekday()
        sumas_dia[wd] += venta.unidades_vendidas or 0
        conteos_dia[wd] += 1

    promedios_wd: list[float] = [
        (sumas_dia[wd] / conteos_dia[wd]) if conteos_dia[wd] > 0 else promedio_diario_global
        for wd in range(7)
    ]

    demanda_proyectada = 0.0
    for offset in range(horizonte_dias):
        dia_objetivo = fecha_inicio + timedelta(days=offset)
        demanda_proyectada += promedios_wd[dia_objetivo.weekday()]

    promedios_legibles = {
        _NOMBRES_DIA_SEMANA[wd]: round(promedios_wd[wd], 4) for wd in range(7)
    }

    return ResultadoDemanda(
        producto_id=producto_id,
        bodega_id=bodega.id,
        horizonte_dias=horizonte_dias,
        fecha_inicio_horizonte=fecha_inicio,
        fecha_fin_horizonte=fecha_fin,
        metodo="ESTACIONAL_DIA_SEMANA",
        dias_observados=n_obs,
        dias_sin_cobertura=dias_sin_cobertura,
        dias_previo_alta=dias_previo_alta,
        dias_no_aplica=dias_no_aplica,
        unidades_observadas_total=unidades_total,
        demanda_diaria_promedio=round(promedio_diario_global, 4),
        demanda_estimada=round(demanda_proyectada, 2),
        promedios_por_dia_semana=promedios_legibles,
        alertas=(),
    )
