"""Conocimiento de referencia de prueba con los mismos datos que la base v2, y su repositorio.

Los medicamentos y presentaciones son los de fakes.catalogo. Los límites, contextos e
indicaciones copian las tablas limite_dosis, limite_contexto_condicion e indicacion. La información
de uso tiene textos de prueba (no los de medicamento_informacion), desordenados a propósito.
"""

from decimal import Decimal

from domain.catalogo import DatosConsulta, MedicamentoCatalogo, Termino, TomaMedicamento
from domain.conocimiento import (
    ConocimientoMotor,
    ContextoCondicion,
    Indicacion,
    InformacionUso,
    LimiteDosis,
    MedicamentoFarmacologico,
)
from fakes.catalogo import CETIRIZINA, IBUPROFENO, PANADOL, PARACETAMOL

ANALGESICO = "ANALGESICO_ANTIPIRETICO_NO_AINE"
AINE = "AINE_NO_SELECTIVO"
ANTIHISTAMINICO = "ANTIHISTAMINICO_H1_2G"


NOMBRES = {
    "PARACETAMOL": "Paracetamol",
    "IBUPROFENO": "Ibuprofeno",
    "CETIRIZINA": "Cetirizina",
    ANALGESICO: "Analgésico-antipirético no AINE",
    AINE: "AINE no selectivo",
    ANTIHISTAMINICO: "Antihistamínico H1 de 2.ª generación",
}


def _farmaco(m: MedicamentoCatalogo, pa: str, familia: str) -> MedicamentoFarmacologico:
    return MedicamentoFarmacologico(
        m.codigo, pa, familia, m.presentaciones, NOMBRES[pa], NOMBRES[familia]
    )


CONOCIMIENTO = ConocimientoMotor(
    medicamentos=(
        _farmaco(PARACETAMOL, "PARACETAMOL", ANALGESICO),
        _farmaco(PANADOL, "PARACETAMOL", ANALGESICO),
        _farmaco(IBUPROFENO, "IBUPROFENO", AINE),
        _farmaco(CETIRIZINA, "CETIRIZINA", ANTIHISTAMINICO),
    ),
    limites=(
        LimiteDosis("CETIRIZINA", "AFECCION_RENAL_HEPATICA", Decimal("10.00"), 24),
        LimiteDosis("CETIRIZINA", "GENERAL", Decimal("20.00"), None),
        LimiteDosis("IBUPROFENO", "GENERAL", Decimal("1200.00"), None),
        LimiteDosis("PARACETAMOL", "DANO_HEPATICO", Decimal("2000.00"), 8),
        LimiteDosis("PARACETAMOL", "GENERAL", Decimal("3000.00"), None),
        LimiteDosis("PARACETAMOL", "TERCERA_EDAD", Decimal("2250.00"), None),
    ),
    contextos=(
        ContextoCondicion("AFECCION_RENAL_HEPATICA", "ENFERMEDAD_RENAL"),
        ContextoCondicion("AFECCION_RENAL_HEPATICA", "HEPATOTOXICIDAD"),
        ContextoCondicion("AFECCION_RENAL_HEPATICA", "HIGADO_GRASO"),
        ContextoCondicion("DANO_HEPATICO", "HEPATOTOXICIDAD"),
        ContextoCondicion("DANO_HEPATICO", "HIGADO_GRASO"),
        ContextoCondicion("TERCERA_EDAD", "TERCERA_EDAD"),
    ),
    indicaciones=(
        Indicacion("CETIRIZINA", "CONGESTION"),
        *(
            Indicacion(m, s)
            for m in ("IBUPROFENO", "PANADOL", "PARACETAMOL")
            for s in ("DOLOR_CABEZA", "DOLOR_DENTAL", "DOLOR_MUSCULAR", "FIEBRE")
        ),
    ),
    informacion=(
        InformacionUso("PARACETAMOL", 2, "Uso de prueba 2 de paracetamol.", "Fuente de prueba A"),
        InformacionUso("IBUPROFENO", 1, "Uso de prueba 1 de ibuprofeno.", "Fuente de prueba B"),
        InformacionUso("PARACETAMOL", 1, "Uso de prueba 1 de paracetamol.", "Fuente de prueba A"),
    ),
)

_PRODUCTOS = {m.codigo: m for m in (PARACETAMOL, PANADOL, IBUPROFENO, CETIRIZINA)}


def termino(codigo: str) -> Termino:
    """Término de prueba: para el motor solo cuenta el código."""
    return Termino(0, codigo, codigo.capitalize())


def consulta(
    *tomas: tuple[str, int, int],
    dias: int = 3,
    condiciones: tuple[str, ...] = (),
    sintomas: tuple[str, ...] = (),
    tratamientos: tuple[str, ...] = (),
) -> DatosConsulta:
    """Arma una consulta: cada toma es (código del producto, id de presentación, horas)."""
    return DatosConsulta(
        medicamentos=tuple(_toma(*t) for t in tomas),
        dias_tratamiento=dias,
        condiciones=tuple(termino(c) for c in condiciones),
        sintomas=tuple(termino(s) for s in sintomas),
        tratamientos=tuple(termino(t) for t in tratamientos),
    )


def _toma(codigo: str, presentacion_id: int, horas: int) -> TomaMedicamento:
    producto = _PRODUCTOS[codigo]
    presentacion = producto.presentacion(presentacion_id)
    assert presentacion is not None, (codigo, presentacion_id)
    return TomaMedicamento(producto, presentacion, horas)


class ConocimientoRepositoryEnMemoria:
    """Devuelve el conocimiento fijado al construirlo, o falla si se indica."""

    def __init__(
        self, conocimiento: ConocimientoMotor = CONOCIMIENTO, error: Exception | None = None
    ) -> None:
        self.conocimiento = conocimiento
        self.error = error

    def obtener_conocimiento(self) -> ConocimientoMotor:
        if self.error is not None:
            raise self.error
        return self.conocimiento
