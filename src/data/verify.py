"""Script de verificación por consola para integridad SHA-256 y carga de dataset.json."""

from __future__ import annotations

import sys
from pathlib import Path

from src.data.integrity import verify_dataset_integrity
from src.data.loader import load_dataset, load_metadatos_json


def main(data_dir: Path = Path("data")) -> int:
    print("=" * 78)
    print("VERIFICACIÓN DE INTEGRIDAD Y CARGA DE DATOS — SIRUMBA")
    print("=" * 78)

    # 1. Verificación SHA-256 de data/dataset.json contra data/manifest_sha256.json
    integrity = verify_dataset_integrity(data_dir, raise_on_error=True)
    print("\n[1] Integridad SHA-256 (dataset.json vs manifest_sha256.json)")
    print(f"    Archivo          : {integrity.ruta.as_posix()}")
    print(f"    SHA-256 esperado : {integrity.sha256_esperado}")
    print(f"    SHA-256 calculado: {integrity.sha256_calculado}")
    print(f"    Coincide SHA-256 : {'SI' if integrity.coincide_sha256 else 'NO'}")
    print(
        f"    Tamaño en bytes  : {integrity.bytes_calculados:,} / {integrity.bytes_esperados:,} "
        f"({'OK' if integrity.coincide_bytes else 'ERROR'})"
    )

    # 2. Carga y validación completa exclusivamente desde data/dataset.json
    dataset = load_dataset(data_dir, verify_integrity=False)
    metadatos_archivo = load_metadatos_json(data_dir)

    print("\n[2] Metadatos de corte (validados)")
    print(f"    Proyecto         : {dataset.metadatos.proyecto}")
    print(f"    Fecha de corte   : {dataset.metadatos.fecha_corte.isoformat()}")
    print(
        f"    Rango historial  : {dataset.metadatos.fecha_inicio_ventas.isoformat()} "
        f"a {dataset.metadatos.fecha_fin_ventas.isoformat()} "
        f"({dataset.metadatos.dias_historial} días)"
    )
    print(f"    Zona horaria     : {dataset.metadatos.zona_horaria}")
    print(f"    Moneda           : {dataset.metadatos.moneda}")

    # 3. Relación explícita bodegas -> sedes por sede_id (sin aritmética de IDs)
    print("\n[3] Relación bodegas -> sedes (resuelta explícitamente por bodega.sede_id)")
    for bodega in dataset.bodegas:
        sede = dataset.sede_de_bodega(bodega.id)
        print(
            f"    Bodega {bodega.id} ({bodega.codigo}, tipo={bodega.tipo_bodega.value}) "
            f"-> sede_id={bodega.sede_id} -> Sede {sede.id} ({sede.codigo}: {sede.nombre})"
        )

    # 4. Conteo de registros por tabla comparado contra data/metadatos.json
    cargados = dataset.conteos_cargados()
    esperados = metadatos_archivo.conteos
    todas_las_tablas = list(dict.fromkeys([*esperados.keys(), *cargados.keys()]))

    print("\n[4] Conteo de registros por tabla (dataset.json vs metadatos.json)")
    header = f"    {'Tabla':<38} {'Cargados':>10} {'Metadatos':>10} {'Estado':>8}"
    print(header)
    print("    " + "-" * (len(header) - 4))

    todo_coincide = True
    total_cargados = 0
    total_esperados = 0
    for tabla in todas_las_tablas:
        c = cargados.get(tabla)
        e = esperados.get(tabla)
        coincide = c == e
        if not coincide:
            todo_coincide = False
        total_cargados += c or 0
        total_esperados += e or 0
        c_str = f"{c:,}" if c is not None else "N/A"
        e_str = f"{e:,}" if e is not None else "N/A"
        estado = "OK" if coincide else "ERROR"
        print(f"    {tabla:<38} {c_str:>10} {e_str:>10} {estado:>8}")

    print("    " + "-" * (len(header) - 4))
    estado_total = "OK" if (todo_coincide and total_cargados == total_esperados) else "ERROR"
    print(
        f"    {'TOTAL (' + str(len(todas_las_tablas)) + ' tablas)':<38} "
        f"{total_cargados:>10,} {total_esperados:>10,} {estado_total:>8}"
    )

    print("\n" + "=" * 78)
    if integrity.valido and todo_coincide:
        print("RESULTADO FINAL: OK — SHA-256 verificado, validaciones aprobadas y conteos exactos.")
        print("=" * 78)
        return 0

    print("RESULTADO FINAL: ERROR — Se detectaron discrepancias.")
    print("=" * 78)
    return 1


if __name__ == "__main__":
    sys.exit(main())
