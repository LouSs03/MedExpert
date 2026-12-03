"""Puerto de lectura del conocimiento farmacológico de referencia."""

from typing import Protocol

from domain.conocimiento import ConocimientoMotor


class ConocimientoRepository(Protocol):
    """Fuente de solo lectura de productos, límites de dosis, contextos e indicaciones."""

    def obtener_conocimiento(self) -> ConocimientoMotor:
        """Devuelve el conocimiento de referencia con el que razona el motor."""
        ...
