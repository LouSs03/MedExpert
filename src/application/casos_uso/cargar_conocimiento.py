"""Caso de uso: leer el conocimiento de referencia del motor al arrancar."""

import logging

from application.ports.conocimiento_repository import ConocimientoRepository
from domain.conocimiento import CONTEXTO_GENERAL, ConocimientoMotor
from domain.regla_motor import TipoPremisa

logger = logging.getLogger(__name__)


class ConocimientoNoDisponible(Exception):
    """El conocimiento no se pudo leer; el mensaje nunca contiene secretos."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


class CargarConocimiento:
    """Obtiene el conocimiento y avisa en el log de lo que dejaría un cálculo incompleto."""

    def __init__(self, repositorio: ConocimientoRepository) -> None:
        self._repositorio = repositorio

    def ejecutar(self) -> ConocimientoMotor:
        """Devuelve el conocimiento o lanza ConocimientoNoDisponible."""
        try:
            conocimiento = self._repositorio.obtener_conocimiento()
        except Exception as error:
            # `from None`: el error original puede contener la cadena de conexión.
            raise ConocimientoNoDisponible(
                f"No se pudo leer el conocimiento del motor ({type(error).__name__})."
            ) from None
        if not conocimiento.medicamentos:
            raise ConocimientoNoDisponible("No hay medicamentos en el conocimiento del motor.")
        _verificar_sujetos(conocimiento)
        con_general = {
            limite.principio_activo
            for limite in conocimiento.limites
            if limite.contexto == CONTEXTO_GENERAL
        }
        sin_general = sorted({m.principio_activo for m in conocimiento.medicamentos} - con_general)
        if sin_general:
            # Sin fila GENERAL no hay umbral de automedicación salvo en contextos concretos.
            logger.warning("Principios activos sin límite GENERAL: %s", ", ".join(sin_general))
        return conocimiento


def _verificar_sujetos(conocimiento: ConocimientoMotor) -> None:
    """Una regla que nombra un producto, principio activo o familia inexistente no se carga."""
    conocidos = {
        TipoPremisa.MEDICAMENTO: {m.codigo for m in conocimiento.medicamentos},
        TipoPremisa.PRINCIPIO_ACTIVO: {m.principio_activo for m in conocimiento.medicamentos},
        TipoPremisa.FAMILIA: {m.familia for m in conocimiento.medicamentos},
        TipoPremisa.CONTEO_FAMILIA: {m.familia for m in conocimiento.medicamentos},
        TipoPremisa.CONTEO_PRINCIPIO_ACTIVO: {
            m.principio_activo for m in conocimiento.medicamentos
        },
    }
    for regla in conocimiento.reglas:
        for premisa in regla.premisas:
            validos = conocidos.get(premisa.tipo)
            if validos is not None and premisa.codigo is not None and premisa.codigo not in validos:
                raise ConocimientoNoDisponible(
                    f"La regla {regla.codigo} usa {premisa.tipo.value} {premisa.codigo}, "
                    "que no está en la base."
                )
