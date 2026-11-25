"""Dobles del motor de inferencia sin CLIPS (Principio V)."""

from domain.catalogo import DatosConsulta
from domain.evaluacion import Abstraccion, EvaluacionMotor

EVALUACION_VACIA = EvaluacionMotor(abstraccion=Abstraccion(tomas=(), principios_activos=()))


class MotorEnMemoria:
    """Doble del puerto MotorInferencia: devuelve una evaluación fija y recuerda las consultas."""

    def __init__(self, evaluacion: EvaluacionMotor = EVALUACION_VACIA) -> None:
        self.evaluacion = evaluacion
        self.llamadas: list[DatosConsulta] = []

    def evaluar(self, datos: DatosConsulta) -> EvaluacionMotor:
        self.llamadas.append(datos)
        return self.evaluacion
