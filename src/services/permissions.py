"""Resolución de autorización y alcance por sede desde contexto confiable."""

from __future__ import annotations

from src.domain.exceptions import AuthorizationError
from src.domain.models import Bodega, DatasetSIRUMBA, Sede, UsuarioPrueba
from src.domain.results import ContextoAutorizacion


def resolve_authorization(
    dataset: DatasetSIRUMBA,
    usuario_id: int,
    sede_id: int | None = None,
) -> ContextoAutorizacion:
    """Valida al actor autenticado y resuelve las sedes y bodegas autorizadas.

    Reglas:
    - El actor se resuelve estrictamente contra ``usuarios_prueba`` y ``usuario_sede_permisos``.
    - Si el usuario no existe o tiene ``permiso_consulta == False``, se rechaza.
    - Si solicita una ``sede_id`` fuera de sus sedes autorizadas, se rechaza.
    - Si no solicita ``sede_id``, retorna únicamente sus sedes autorizadas.
    - Las bodegas se resuelven siempre mediante ``bodega.sede_id`` (nunca por aritmética).
    """
    if isinstance(usuario_id, bool) or not isinstance(usuario_id, int):
        raise AuthorizationError("El identificador de usuario debe ser un entero válido.")

    usuario: UsuarioPrueba | None = next(
        (u for u in dataset.usuarios_prueba if u.id == usuario_id),
        None,
    )
    if usuario is None:
        raise AuthorizationError(
            f"Usuario no autorizado: el usuario_id={usuario_id} no existe en el contexto confiable."
        )

    if not usuario.permiso_consulta:
        raise AuthorizationError(
            f"Acceso denegado: el usuario {usuario.id} ({usuario.nombre}) no tiene permiso de consulta."
        )

    authorized_sede_ids = sorted(
        {
            perm.sede_id
            for perm in dataset.usuario_sede_permisos
            if perm.usuario_id == usuario.id and perm.sede_id in dataset.sedes_por_id
        }
    )
    if not authorized_sede_ids:
        raise AuthorizationError(
            f"Acceso denegado: el usuario {usuario.id} ({usuario.nombre}) no tiene sedes asignadas."
        )

    sedes_autorizadas: tuple[Sede, ...] = tuple(
        dataset.sedes_por_id[sid] for sid in authorized_sede_ids
    )

    if sede_id is not None:
        if isinstance(sede_id, bool) or not isinstance(sede_id, int):
            raise AuthorizationError("El identificador de sede debe ser un entero válido.")
        if sede_id not in authorized_sede_ids:
            raise AuthorizationError(
                f"Acceso denegado: el usuario {usuario.id} ({usuario.nombre}) "
                f"no está autorizado para consultar la sede_id={sede_id}."
            )
        sedes_consultadas: tuple[Sede, ...] = (dataset.sedes_por_id[sede_id],)
    else:
        sedes_consultadas = sedes_autorizadas

    bodegas_lista: list[Bodega] = []
    for sede in sedes_consultadas:
        # Relación estricta mediante el índice derivado de bodega.sede_id
        for bodega in dataset.bodegas_por_sede_id.get(sede.id, ()):
            if bodega.activa:
                bodegas_lista.append(bodega)

    bodegas_lista.sort(key=lambda b: (b.sede_id, b.id))

    return ContextoAutorizacion(
        usuario=usuario,
        sedes_autorizadas=sedes_autorizadas,
        sedes_consultadas=sedes_consultadas,
        bodegas_consultadas=tuple(bodegas_lista),
    )
