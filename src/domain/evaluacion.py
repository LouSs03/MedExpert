"""Resultado del motor de cinco niveles.

Nivel 1: hechos de abstracción y cálculo (sin mensajes). Niveles 2 a 4: hallazgos de las reglas
de la base. Nivel 5: resolución del nivel final, orden de presentación y explicación.

Las cifras de un hallazgo (dosis diaria calculada, umbral superado, etc.) son DATOS del nivel 1,
no texto: el texto de cada hallazgo sale siempre de regla_mensaje, sin cambios.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import Enum

from domain.nivel import Nivel
from domain.regla_motor import ReglaMotor, TipoPremisa

# ── Nivel 1 ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CalculoToma:
    """Lo que el nivel 1 deduce de un medicamento declarado."""

    medicamento: str
    principio_activo: str
    familia: str
    mg_presentacion: Decimal
    mg_por_toma: Decimal
    frecuencia_horas: int
    tomas_al_dia: Decimal
    mg_al_dia: Decimal
    intervalo_exigido_horas: int
    """El más largo entre el intervalo de la presentación y el aplicable por contexto."""
    frecuencia_menor_al_intervalo: bool
    sin_indicacion: bool


@dataclass(frozen=True)
class CalculoPrincipioActivo:
    """Agregado por principio activo: dosis diaria de todos sus productos, umbral e intervalo."""

    codigo: str
    mg_al_dia: Decimal
    productos: int
    umbral_mg: Decimal | None
    """El mg_max_automedicacion más bajo entre GENERAL y los contextos activos."""
    intervalo_minimo_horas: int | None
    """El intervalo más largo (más restrictivo) entre GENERAL y los contextos activos."""
    condiciones_umbral: tuple[str, ...] = ()
    """Condiciones declaradas cuyo contexto dejó el umbral por debajo del GENERAL, en el orden
    declarado. Vacío: el umbral es el GENERAL (también si un contexto lo iguala)."""


@dataclass(frozen=True)
class Abstraccion:
    """Hechos que afirma el nivel 1."""

    tomas: tuple[CalculoToma, ...]
    principios_activos: tuple[CalculoPrincipioActivo, ...]
    productos_por_familia: dict[str, int] = field(default_factory=dict)
    contextos_activos: frozenset[str] = frozenset()
    dias: int = 0
    verificacion_completa: bool = False
    """Todos los medicamentos tienen máximo diario aplicable e intervalo mínimo de presentación."""

    def principio_activo(self, codigo: str) -> CalculoPrincipioActivo | None:
        """Devuelve el agregado de ese principio activo, o None si no se declaró."""
        return next((p for p in self.principios_activos if p.codigo == codigo), None)

    def toma(self, medicamento: str) -> CalculoToma | None:
        """Devuelve el cálculo de ese medicamento, o None si no se declaró."""
        return next((t for t in self.tomas if t.medicamento == medicamento), None)


# ── Niveles 2 a 4 ─────────────────────────────────────────────────────────────


class TipoCifra(Enum):
    """Qué mide una cifra que acompaña a un hallazgo."""

    DOSIS_DIARIA = "DOSIS_DIARIA"
    """mg al día calculados para el principio activo (todos sus productos)."""
    UMBRAL = "UMBRAL"
    """mg al día que la regla compara y que se superaron."""
    PRESENTACION_MG = "PRESENTACION_MG"
    FRECUENCIA = "FRECUENCIA"
    """Horas entre tomas declaradas."""
    INTERVALO_MINIMO = "INTERVALO_MINIMO"
    """Horas mínimas exigidas (el intervalo más restrictivo)."""
    DIAS = "DIAS"
    PRODUCTOS = "PRODUCTOS"
    """Productos declarados con un mismo principio activo o familia."""


@dataclass(frozen=True)
class Cifra:
    """Dato real del nivel 1 que explica por qué se disparó un hallazgo."""

    tipo: TipoCifra
    valor: Decimal
    referente: str | None = None
    """Principio activo o familia al que se refiere, si aplica."""


@dataclass(frozen=True)
class Hallazgo:
    """Una regla de los niveles 2 a 4 que se disparó, para UN medicamento o para la consulta.

    `medicamento` None: el hallazgo no es de un producto concreto (duplicación, días). Si una
    regla se dispara para varios medicamentos, hay un hallazgo por cada uno, con sus cifras.
    """

    regla_id: int
    codigo: str
    nivel_motor: int
    nivel: Nivel
    especificidad: int
    mensajes: tuple[str, ...]
    medicamento: str | None = None
    cifras: tuple[Cifra, ...] = ()


def cifras_del_hallazgo(
    regla: ReglaMotor,
    medicamento: str | None,
    principio_activo: str | None,
    abstraccion: Abstraccion,
) -> tuple[Cifra, ...]:
    """Cifras del nivel 1 según los tipos de premisa de la regla (nunca texto)."""
    tipos = {p.tipo for p in regla.premisas}
    toma = abstraccion.toma(medicamento) if medicamento else None
    pa = principio_activo or (toma.principio_activo if toma else None)
    cifras: list[Cifra] = []
    if TipoPremisa.DOSIS_DIARIA in tipos and pa is not None:
        calculo = abstraccion.principio_activo(pa)
        if calculo is not None:
            cifras.append(Cifra(TipoCifra.DOSIS_DIARIA, calculo.mg_al_dia, pa))
            premisa = next(p for p in regla.premisas if p.tipo is TipoPremisa.DOSIS_DIARIA)
            umbral = calculo.umbral_mg if premisa.valor is None else premisa.valor
            if umbral is not None:
                cifras.append(Cifra(TipoCifra.UMBRAL, umbral, pa))
    if TipoPremisa.PRESENTACION_MG in tipos and toma is not None:
        cifras.append(Cifra(TipoCifra.PRESENTACION_MG, toma.mg_presentacion))
    if TipoPremisa.FRECUENCIA in tipos and toma is not None:
        cifras.append(Cifra(TipoCifra.FRECUENCIA, Decimal(toma.frecuencia_horas)))
        cifras.append(Cifra(TipoCifra.INTERVALO_MINIMO, Decimal(toma.intervalo_exigido_horas)))
    if TipoPremisa.DIAS in tipos:
        cifras.append(Cifra(TipoCifra.DIAS, Decimal(abstraccion.dias)))
    if TipoPremisa.CONTEO_PRINCIPIO_ACTIVO in tipos:
        cifras += [
            Cifra(TipoCifra.PRODUCTOS, Decimal(p.productos), p.codigo)
            for p in abstraccion.principios_activos
            if p.productos > 1
        ]
    if TipoPremisa.CONTEO_FAMILIA in tipos:
        cifras += [
            Cifra(TipoCifra.PRODUCTOS, Decimal(n), familia)
            for familia, n in abstraccion.productos_por_familia.items()
            if n > 1
        ]
    return tuple(cifras)


# ── Nivel 5 ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Subida:
    """El nivel acumulado subió al pasar por un nivel del motor, por esas reglas."""

    nivel_motor: int
    desde: Nivel | None
    hasta: Nivel
    reglas: tuple[str, ...]
    salvaguarda: tuple[str, ...] = ()
    """Síntomas (códigos) de la salvaguarda de cobertura que también subieron el nivel."""
    medicamentos_no_verificados: tuple[str, ...] = ()
    """Medicamentos (códigos) de la salvaguarda de verificación que también subieron el nivel."""


@dataclass(frozen=True)
class Resolucion:
    """Nivel final (el más restrictivo), orden de presentación y cómo se llegó a él."""

    nivel: Nivel
    sin_regla: bool
    reglas_en_orden: tuple[int, ...]
    """Ids de las reglas disparadas: nivel más severo, luego especificidad, luego código."""
    subidas: tuple[Subida, ...] = ()
    sintomas_no_cubiertos: tuple[str, ...] = ()
    """Salvaguarda de cobertura (FR-020): síntomas marcados que no están indicados para ninguno
    de los medicamentos declarados, en el orden en que se marcaron. También sin regla: el nivel
    ya es DERIVAR, pero los síntomas se nombran igual."""
    medicamentos_no_verificados: tuple[str, ...] = ()
    """Salvaguarda de verificación: medicamentos declarados sin un máximo diario aplicable o sin
    el intervalo mínimo de su presentación, en el orden declarado. El nivel sube a DERIVAR: no se
    puede valorar la seguridad de algo de lo que no se verificó nada. No es «sin regla»: da un
    Derivar con una razón concreta en lugar del mensaje genérico de combinación no cubierta."""


SIN_EVALUAR = Resolucion(Nivel.DERIVAR, True, ())


@dataclass(frozen=True)
class EvaluacionMotor:
    """Resultado de evaluar una consulta con los cinco niveles."""

    abstraccion: Abstraccion
    hallazgos: tuple[Hallazgo, ...] = ()
    """En el orden de la resolución; dentro de una regla, en el orden de los medicamentos."""
    resolucion: Resolucion = SIN_EVALUAR

    def hallazgos_de(self, medicamento: str | None) -> tuple[Hallazgo, ...]:
        """Hallazgos de un medicamento, o los de la consulta en conjunto (None)."""
        return tuple(h for h in self.hallazgos if h.medicamento == medicamento)

    def reglas_aplicadas(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """(código, medicamentos a los que corresponde) de cada regla, en orden; () = general."""
        por_regla: dict[str, list[str]] = {}
        for h in self.hallazgos:
            medicamentos = por_regla.setdefault(h.codigo, [])
            if h.medicamento is not None:
                medicamentos.append(h.medicamento)
        return tuple((codigo, tuple(meds)) for codigo, meds in por_regla.items())
