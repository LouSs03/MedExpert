"""Reglas del motor de cinco niveles (esquema v2: regla + regla_premisa + regla_mensaje).

Las premisas del MISMO tipo se combinan con O; las de tipos DISTINTOS, con Y. Ninguna regla
escribe texto: sus mensajes son los de regla_mensaje, validados por el médico.
"""

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from domain.nivel import Nivel

NIVELES_DE_REGLAS = (2, 3, 4)
"""Los niveles 1 (abstracción) y 5 (resolución) son del sistema: no tienen reglas de la base."""

PATRON_CODIGO_REGLA = re.compile(r"^[A-Z][A-Z0-9]*-[0-9]+$")
OPERADORES = ("=", ">", ">=", "<", "<=")


class TipoPremisa(Enum):
    """Tipos de premisa admitidos por regla_premisa."""

    MEDICAMENTO = "MEDICAMENTO"
    FAMILIA = "FAMILIA"
    PRINCIPIO_ACTIVO = "PRINCIPIO_ACTIVO"
    CONDICION = "CONDICION"
    TRATAMIENTO = "TRATAMIENTO"
    SINTOMA = "SINTOMA"
    PRESENTACION_MG = "PRESENTACION_MG"
    DOSIS_DIARIA = "DOSIS_DIARIA"
    DIAS = "DIAS"
    FRECUENCIA = "FRECUENCIA"
    CONTEO_FAMILIA = "CONTEO_FAMILIA"
    CONTEO_PRINCIPIO_ACTIVO = "CONTEO_PRINCIPIO_ACTIVO"
    SIN_INDICACION = "SIN_INDICACION"


@dataclass(frozen=True)
class Premisa:
    """Una fila de regla_premisa."""

    tipo: TipoPremisa
    codigo: str | None = None
    operador: str | None = None
    valor: Decimal | None = None
    unidad: str | None = None

    def __post_init__(self) -> None:
        """Rechaza operadores fuera de los que admite la base."""
        if self.operador is not None and self.operador not in OPERADORES:
            raise ValueError(f"Operador no admitido en una premisa: {self.operador!r}")


@dataclass(frozen=True)
class ReglaMotor:
    """Versión aprobada vigente de una regla, tal como la entrega v_reglas_motor."""

    id: int
    codigo: str
    version: int
    nivel_motor: int
    tipo: str
    nivel: Nivel
    especificidad: int
    premisas: tuple[Premisa, ...]
    mensajes: tuple[str, ...]

    def __post_init__(self) -> None:
        """Comprueba el código, el nivel del motor, y que tenga premisas y mensajes."""
        if not PATRON_CODIGO_REGLA.fullmatch(self.codigo):
            raise ValueError(f"Código de regla con formato inválido: {self.codigo!r}")
        if self.nivel_motor not in NIVELES_DE_REGLAS:
            raise ValueError(
                f"La regla {self.codigo} está en el nivel {self.nivel_motor}; "
                "solo los niveles 2, 3 y 4 tienen reglas de la base."
            )
        if not self.premisas:
            raise ValueError(f"La regla {self.codigo} no tiene premisas.")
        if not self.mensajes:
            raise ValueError(f"La regla {self.codigo} no tiene mensajes.")
