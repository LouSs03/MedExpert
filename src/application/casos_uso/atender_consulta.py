"""Caso de uso: evaluar la consulta con el motor de cinco niveles y registrarla."""

import logging
from dataclasses import dataclass
from uuid import UUID

from application.ports.catalogo_repository import RegistroConsultaRepository
from application.ports.motor_inferencia import MotorInferencia
from domain.catalogo import DatosConsulta
from domain.evaluacion import EvaluacionMotor
from domain.mensajes_sistema import (
    ConfiguracionSalvaguarda,
    MensajeSistema,
    mensaje_combinacion_no_cubierta,
    mensaje_sintoma_no_cubierto,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ResultadoConsulta:
    """Lo que dedujo el motor, los mensajes del sistema y el id del registro (None si falló)."""

    evaluacion: EvaluacionMotor
    mensajes_sistema: tuple[MensajeSistema, ...]
    consulta_id: UUID | None

    @property
    def registrada(self) -> bool:
        """Indica si la consulta quedó guardada."""
        return self.consulta_id is not None


class AtenderConsulta:
    """Evalúa la consulta y la registra con su nivel y sus reglas disparadas (Principio III).

    Un fallo técnico del registro no cambia el resultado que se muestra (FR-019): solo se anota
    en el log, sin detalles sensibles.
    """

    def __init__(
        self,
        motor: MotorInferencia,
        registro: RegistroConsultaRepository,
        salvaguarda: ConfiguracionSalvaguarda | None = None,
    ) -> None:
        self._motor = motor
        self._registro = registro
        self._salvaguarda = salvaguarda or ConfiguracionSalvaguarda()

    def ejecutar(self, datos: DatosConsulta) -> ResultadoConsulta:
        """Devuelve el resultado de la consulta y si quedó registrada."""
        evaluacion = self._motor.evaluar(datos)
        resolucion = evaluacion.resolucion
        mensajes = self._mensajes_sistema(datos, evaluacion)
        try:
            consulta_id: UUID | None = self._registro.registrar(datos, resolucion)
        except Exception as error:
            # Solo el tipo: el mensaje original puede contener la cadena de conexión.
            logger.error("No se pudo registrar la consulta (%s).", type(error).__name__)
            consulta_id = None
        return ResultadoConsulta(evaluacion, mensajes, consulta_id)

    def _mensajes_sistema(
        self, datos: DatosConsulta, evaluacion: EvaluacionMotor
    ) -> tuple[MensajeSistema, ...]:
        """FR-011 si ninguna regla se aplicó, y FR-020 por cada síntoma no cubierto.

        Sin regla salen los dos, en este orden: primero el de combinación no cubierta, para que
        quede claro que no se evaluó nada; después la salvaguarda, que dice qué síntomas quedan
        fuera de la base.
        """
        resolucion = evaluacion.resolucion
        nombres = {s.codigo: s.nombre for s in datos.sintomas}
        medicamentos = [t.medicamento.nombre for t in datos.medicamentos]
        combinacion = (mensaje_combinacion_no_cubierta(),) if resolucion.sin_regla else ()
        return combinacion + tuple(
            mensaje_sintoma_no_cubierto(codigo, nombres[codigo], medicamentos, self._salvaguarda)
            for codigo in resolucion.sintomas_no_cubiertos
        )
