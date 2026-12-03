"""Puerto del motor de inferencia de cinco niveles.

El dominio y la aplicación solo conocen este contrato: el adaptador CLIPS vive en
infrastructure/inference y nada de aquí importa clipspy.
"""

from typing import Protocol

from domain.catalogo import DatosConsulta
from domain.evaluacion import EvaluacionMotor


class MotorInferencia(Protocol):
    """Razona sobre los datos de una consulta con el conocimiento cargado al arrancar."""

    def evaluar(self, datos: DatosConsulta) -> EvaluacionMotor:
        """Evalúa la consulta en un entorno limpio y devuelve lo que dedujo cada nivel."""
        ...
