"""Reglas del motor de cinco niveles (esquema v2: regla + regla_premisa + regla_mensaje).

Las premisas del MISMO tipo se combinan con O; las de tipos DISTINTOS, con Y. Ninguna regla
escribe texto: sus mensajes son los de regla_mensaje, validados por el médico.
"""

import re
from dataclasses import dataclass
from decimal import Decimal
from enum import Enum

from domain.nivel import Nivel

NIVELES_DE_REGLAS = (2, 3, 4, 5)
"""El nivel 1 (abstracción y cálculo) es solo del sistema. El nivel 5 admite reglas de la base
(p. ej. N5-01), que se evalúan cuando los niveles 2 a 4 ya terminaron y antes de resolver el nivel
final."""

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
    VERIFICACION_COMPLETA = "VERIFICACION_COMPLETA"
    """El conocimiento permitió verificar lo declarado: para TODOS los medicamentos, su principio
    activo tiene un máximo diario aplicable (el nivel 3 pudo comparar la dosis) y su presentación
    tiene intervalo mínimo (N3-06 pudo comparar la frecuencia). No incluye la cobertura de
    síntomas: de eso se encarga la salvaguarda, que anula SIN_CONFLICTO."""
    SIN_CONFLICTO = "SIN_CONFLICTO"
    """Ningún hallazgo de nivel ADVERTIR ni DERIVAR, ni la salvaguarda por síntoma (ADVERTIR). Los
    hallazgos de nivel ORIENTAR no son conflicto."""


PREMISAS_DE_RESOLUCION = frozenset({TipoPremisa.VERIFICACION_COMPLETA, TipoPremisa.SIN_CONFLICTO})
"""Premisas que solo tienen sentido con todos los hallazgos ya afirmados: solo en el nivel 5."""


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
                "solo los niveles 2 a 5 tienen reglas de la base."
            )
        de_resolucion = sorted(
            p.tipo.value for p in self.premisas if p.tipo in PREMISAS_DE_RESOLUCION
        )
        if de_resolucion and self.nivel_motor != 5:
            raise ValueError(
                f"La regla {self.codigo} usa {', '.join(de_resolucion)} en el nivel "
                f"{self.nivel_motor}; esas premisas solo se evalúan en el nivel 5."
            )
        if not self.premisas:
            raise ValueError(f"La regla {self.codigo} no tiene premisas.")
        if not self.mensajes:
            raise ValueError(f"La regla {self.codigo} no tiene mensajes.")
