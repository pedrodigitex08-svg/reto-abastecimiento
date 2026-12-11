"""Excepciones del dominio y validación de datos de SIRUMBA."""

from __future__ import annotations


class AbastecimientoError(Exception):
    """Excepción base para errores del sistema de abastecimiento."""


class IntegrityVerificationError(AbastecimientoError):
    """Error al verificar la integridad SHA-256 o tamaño de un archivo de datos."""


class DatasetValidationError(AbastecimientoError):
    """Error de esquema, tipos, fechas o integridad relacional en dataset.json."""

    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        self.errors: tuple[str, ...] = tuple(errors or ())
        if self.errors:
            preview = "; ".join(self.errors[:10])
            extra = (
                f" (+{len(self.errors) - 10} errores adicionales)"
                if len(self.errors) > 10
                else ""
            )
            full_message = f"{message}: {preview}{extra}"
        else:
            full_message = message
        super().__init__(full_message)


class AuthorizationError(AbastecimientoError):
    """Error cuando un actor no tiene permisos para consultar el sistema o una sede."""
