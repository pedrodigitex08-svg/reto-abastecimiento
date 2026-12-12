"""API REST segura de solo lectura con FastAPI y servidor de vista web offline."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.api.serializers import (
    build_kpi_summary,
    filter_recommendations,
    serialize_csv_utf8_bom,
    serialize_recommendation,
    serialize_sede,
)
from src.data.integrity import IntegrityCheckResult, verify_dataset_integrity
from src.data.loader import load_dataset
from src.domain.enums import PrioridadAbastecimiento
from src.domain.exceptions import AuthorizationError
from src.domain.models import DatasetSIRUMBA
from src.services.permissions import resolve_authorization
from src.services.replenishment import generate_replenishment_plan

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_WEB_DIR = PROJECT_ROOT / "web"

SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:"
    ),
}


def get_actor_id(
    x_actor_id: str | None = Header(default=None, alias="X-Actor-Id"),
) -> int:
    """Extrae y valida la cabecera de contexto confiable X-Actor-Id."""
    if x_actor_id is None or not x_actor_id.strip():
        raise HTTPException(
            status_code=401,
            detail="Falta la cabecera obligatoria X-Actor-Id para identificar el actor.",
        )

    raw = x_actor_id.strip()
    if not raw.isdigit() or int(raw) < 1:
        raise HTTPException(
            status_code=401,
            detail="La cabecera X-Actor-Id debe contener un identificador entero positivo.",
        )
    return int(raw)


def create_app(
    data_dir: Path | str = DEFAULT_DATA_DIR,
    web_dir: Path | str = DEFAULT_WEB_DIR,
) -> FastAPI:
    """Crea la aplicación FastAPI cargando y verificando SHA-256 del dataset una sola vez."""
    resolved_data_dir = Path(data_dir)
    resolved_web_dir = Path(web_dir)

    # Carga única al iniciar: falla inmediatamente si dataset.json fue alterado o es inválido
    integrity: IntegrityCheckResult = verify_dataset_integrity(
        resolved_data_dir, raise_on_error=True
    )
    dataset: DatasetSIRUMBA = load_dataset(resolved_data_dir, verify_integrity=False)

    application = FastAPI(
        title="SIRUMBA — Motor de Recomendación de Abastecimiento",
        description=(
            "API REST determinística y de solo lectura para recomendaciones de compra "
            "por producto y bodega/sede."
        ),
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
    )

    application.state.dataset = dataset
    application.state.integrity = integrity
    application.state.web_dir = resolved_web_dir

    @application.middleware("http")
    async def add_security_headers(request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        for header_name, header_value in SECURITY_HEADERS.items():
            response.headers[header_name] = header_value
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    # ------------------------------------------------------------------
    # Endpoints de solo lectura (exclusivamente GET)
    # ------------------------------------------------------------------

    @application.get("/health")
    def health() -> dict[str, Any]:
        ds: DatasetSIRUMBA = application.state.dataset
        integ: IntegrityCheckResult = application.state.integrity
        elegibles = sum(1 for p in ds.productos if p.activo and p.controla_inventario)
        excluidos = len(ds.productos) - elegibles
        return {
            "status": "ok",
            "solo_lectura": True,
            "integridad_sha256": {
                "valido": integ.valido,
                "archivo": integ.archivo,
                "sha256": integ.sha256_calculado,
                "bytes": integ.bytes_calculados,
            },
            "fecha_corte": ds.metadatos.fecha_corte.isoformat(),
            "zona_horaria": ds.metadatos.zona_horaria,
            "moneda": ds.metadatos.moneda,
            "horizonte_defecto_dias": ds.metadatos.horizonte_ejemplo_dias,
            "conteos_basicos": {
                "sedes": len(ds.sedes),
                "bodegas": len(ds.bodegas),
                "productos": len(ds.productos),
                "productos_elegibles": elegibles,
                "productos_excluidos": excluidos,
                "ventas_diarias": len(ds.ventas_diarias),
                "producto_existencias": len(ds.producto_existencias),
                "compras_pendientes": len(ds.compras_pendientes),
                "usuarios_prueba": len(ds.usuarios_prueba),
            },
        }

    @application.get("/api/usuarios")
    def listar_usuarios_prueba() -> dict[str, Any]:
        ds: DatasetSIRUMBA = application.state.dataset
        permisos_por_usuario: dict[int, list[int]] = {}
        for perm in ds.usuario_sede_permisos:
            permisos_por_usuario.setdefault(perm.usuario_id, []).append(perm.sede_id)

        usuarios_payload: list[dict[str, Any]] = []
        for usuario in sorted(ds.usuarios_prueba, key=lambda u: u.id):
            sede_ids = sorted(set(permisos_por_usuario.get(usuario.id, [])))
            sedes_aut = [
                serialize_sede(ds.sedes_por_id[sid])
                for sid in sede_ids
                if sid in ds.sedes_por_id
            ]
            usuarios_payload.append(
                {
                    "id": usuario.id,
                    "nombre": usuario.nombre,
                    "permiso_consulta": usuario.permiso_consulta,
                    "sedes_autorizadas": sedes_aut,
                }
            )

        return {"usuarios": usuarios_payload}

    @application.get("/api/sedes")
    def listar_sedes_autorizadas(
        actor_id: int = Depends(get_actor_id),
    ) -> dict[str, Any]:
        ds: DatasetSIRUMBA = application.state.dataset
        try:
            ctx = resolve_authorization(ds, usuario_id=actor_id)
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc

        return {
            "actor": {
                "usuario_id": ctx.usuario.id,
                "usuario_nombre": ctx.usuario.nombre,
            },
            "sedes": [
                serialize_sede(sede, ds.bodegas_por_sede_id.get(sede.id, ()))
                for sede in ctx.sedes_autorizadas
            ],
        }

    @application.get("/api/recomendaciones")
    def obtener_recomendaciones(
        actor_id: int = Depends(get_actor_id),
        horizonte_dias: int = Query(default=14, ge=1, le=365),
        sede_id: int | None = Query(default=None, ge=1),
        prioridad: PrioridadAbastecimiento | None = Query(default=None),
        solo_con_compra: bool = Query(default=False),
        solo_alertas: bool = Query(default=False),
    ) -> dict[str, Any]:
        ds: DatasetSIRUMBA = application.state.dataset
        integ: IntegrityCheckResult = application.state.integrity

        try:
            resumen = generate_replenishment_plan(
                ds,
                usuario_id=actor_id,
                sede_id=sede_id,
                horizonte_dias=horizonte_dias,
            )
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        filtradas = filter_recommendations(
            resumen.recomendaciones,
            prioridad=prioridad,
            solo_con_compra=solo_con_compra,
            solo_alertas=solo_alertas,
        )

        return {
            "metadatos": {
                "proyecto": ds.metadatos.proyecto,
                "fecha_corte": resumen.fecha_corte.isoformat(),
                "fecha_inicio_horizonte": resumen.fecha_inicio_horizonte.isoformat(),
                "fecha_fin_horizonte": resumen.fecha_fin_horizonte.isoformat(),
                "horizonte_dias": resumen.horizonte_dias,
                "zona_horaria": ds.metadatos.zona_horaria,
                "moneda": ds.metadatos.moneda,
                "sha256_dataset": integ.sha256_calculado,
            },
            "actor": {
                "usuario_id": resumen.usuario_id,
                "usuario_nombre": resumen.usuario_nombre,
            },
            "filtros": {
                "horizonte_dias": horizonte_dias,
                "sede_id": sede_id,
                "prioridad": prioridad.value if prioridad is not None else None,
                "solo_con_compra": solo_con_compra,
                "solo_alertas": solo_alertas,
            },
            "sedes_consultadas": [
                serialize_sede(s, ds.bodegas_por_sede_id.get(s.id, ()))
                for s in resumen.sedes_consultadas
            ],
            "resumen": build_kpi_summary(resumen, filtradas),
            "recomendaciones": [serialize_recommendation(r) for r in filtradas],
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

    @application.get("/api/recomendaciones/csv")
    def descargar_recomendaciones_csv(
        actor_id: int = Depends(get_actor_id),
        horizonte_dias: int = Query(default=14, ge=1, le=365),
        sede_id: int | None = Query(default=None, ge=1),
        prioridad: PrioridadAbastecimiento | None = Query(default=None),
        solo_con_compra: bool = Query(default=False),
        solo_alertas: bool = Query(default=False),
        formato_excel: bool = Query(default=False),
    ) -> Response:
        ds: DatasetSIRUMBA = application.state.dataset

        try:
            resumen = generate_replenishment_plan(
                ds,
                usuario_id=actor_id,
                sede_id=sede_id,
                horizonte_dias=horizonte_dias,
            )
        except AuthorizationError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

        filtradas = filter_recommendations(
            resumen.recomendaciones,
            prioridad=prioridad,
            solo_con_compra=solo_con_compra,
            solo_alertas=solo_alertas,
        )
        csv_bytes = serialize_csv_utf8_bom(filtradas, formato_excel=formato_excel)
        sede_sufijo = f"_s{sede_id}" if sede_id is not None else ""
        filename = f"abastecimiento_sirumba_u{actor_id}_h{horizonte_dias}{sede_sufijo}.csv"

        return Response(
            content=csv_bytes,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
            },
        )

    # ------------------------------------------------------------------
    # Vista web 100 % offline y archivos estáticos locales
    # ------------------------------------------------------------------

    @application.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        index_file = resolved_web_dir / "index.html"
        if not index_file.is_file():
            raise HTTPException(
                status_code=404,
                detail="Vista web no encontrada en el directorio web/.",
            )
        return FileResponse(index_file, media_type="text/html; charset=utf-8")

    if resolved_web_dir.is_dir():
        application.mount(
            "/static",
            StaticFiles(directory=str(resolved_web_dir)),
            name="static",
        )

    return application


app = create_app()
