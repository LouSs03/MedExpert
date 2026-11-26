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
    mensaje_medicamento_no_verificado,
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
        """Mensajes del sistema: combinación no cubierta, verificación y cobertura por síntoma.

        FR-011 si ninguna regla se aplicó, la salvaguarda de verificación por cada medicamento sin
        límites verificables, y FR-020 por cada síntoma no cubierto.

        Sin regla sale primero el de combinación no cubierta, para que quede claro que no se
        evaluó nada; después, las salvaguardas: la de verificación (qué medicamento no se pudo
        revisar) y la de cobertura (qué síntomas quedan fuera de la base). La de verificación y la
        de combinación no coinciden nunca: si hay un medicamento sin verificar, el resultado no es
        «sin regla».
        """
        resolucion = evaluacion.resolucion
        nombres = {s.codigo: s.nombre for s in datos.sintomas}
        nombre_medicamento = {
            t.medicamento.codigo: t.medicamento.nombre for t in datos.medicamentos
        }
        medicamentos = [t.medicamento.nombre for t in datos.medicamentos]
        combinacion = (mensaje_combinacion_no_cubierta(),) if resolucion.sin_regla else ()
        verificacion = tuple(
            mensaje_medicamento_no_verificado(codigo, nombre_medicamento[codigo], self._salvaguarda)
            for codigo in resolucion.medicamentos_no_verificados
        )
        sintomas = tuple(
            mensaje_sintoma_no_cubierto(codigo, nombres[codigo], medicamentos, self._salvaguarda)
            for codigo in resolucion.sintomas_no_cubiertos
        )
        return combinacion + verificacion + sintomas
