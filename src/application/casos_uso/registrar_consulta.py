"""Caso de uso: registrar la consulta enviada desde el formulario de cuatro pasos.

El motor de inferencia de cinco niveles todavía no existe: por eso la consulta se registra sin
nivel ni reglas disparadas (consulta.nivel_resultado queda en NULL).
"""

import logging
from dataclasses import dataclass
from uuid import UUID

from application.ports.catalogo_repository import RegistroConsultaRepository
from domain.catalogo import DatosConsulta

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResultadoRegistro:
    """Id de la consulta registrada, o None si el registro falló por un problema técnico."""

    consulta_id: UUID | None

    @property
    def registrada(self) -> bool:
        """Indica si la consulta quedó guardada."""
        return self.consulta_id is not None


class RegistrarConsulta:
    """Guarda la consulta; un fallo técnico se registra en el log sin detalles sensibles."""

    def __init__(self, repositorio: RegistroConsultaRepository) -> None:
        self._repositorio = repositorio

    def ejecutar(self, datos: DatosConsulta) -> ResultadoRegistro:
        """Registra la consulta y devuelve su id, o un resultado sin id si falló."""
        try:
            consulta_id = self._repositorio.registrar(datos)
        except Exception as error:
            # Solo el tipo: el mensaje original puede contener la cadena de conexión.
            logger.error("No se pudo registrar la consulta (%s).", type(error).__name__)
            return ResultadoRegistro(consulta_id=None)
        return ResultadoRegistro(consulta_id=consulta_id)
