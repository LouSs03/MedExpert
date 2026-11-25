"""Catálogo de prueba con la forma del esquema v2, y repositorios en memoria del formulario.

Los datos imitan la base v2 (Paracetamol y Panadol comparten principio activo, Ibuprofeno 800 mg
tiene intervalo de 8 h, Cetirizina de 12 h). `CATALOGO_FICTICIO` tiene opciones que no existen
en la base: sirve para comprobar que el formulario muestra lo que llega del catálogo y no una
lista escrita a mano.
"""

from decimal import Decimal
from uuid import UUID, uuid4

from domain.catalogo import Catalogo, DatosConsulta, MedicamentoCatalogo, Presentacion, Termino
from domain.evaluacion import Resolucion

MENSAJE_FALLO_SIMULADO = "fallo simulado postgresql://usuario:secreto@host/db"

PARACETAMOL = MedicamentoCatalogo(
    1,
    "PARACETAMOL",
    "Paracetamol",
    (
        Presentacion(1, Decimal("500.00"), 1, 6),
        Presentacion(2, Decimal("500.00"), 2, 6),
        Presentacion(3, Decimal("1000.00"), 1, 6),
    ),
)
PANADOL = MedicamentoCatalogo(
    2,
    "PANADOL",
    "Panadol",
    (Presentacion(4, Decimal("500.00"), 1, 6), Presentacion(5, Decimal("500.00"), 2, 6)),
)
IBUPROFENO = MedicamentoCatalogo(
    3,
    "IBUPROFENO",
    "Ibuprofeno",
    (
        Presentacion(6, Decimal("400.00"), 1, 6),
        Presentacion(7, Decimal("600.00"), 1, 6),
        Presentacion(8, Decimal("800.00"), 1, 8),
    ),
)
CETIRIZINA = MedicamentoCatalogo(
    4, "CETIRIZINA", "Cetirizina", (Presentacion(9, Decimal("10.00"), 1, 12),)
)

TERCERA_EDAD = Termino(1, "TERCERA_EDAD", "Tercera edad")
EMBARAZO = Termino(2, "EMBARAZO", "Embarazo")
ALERGIA_ANALGESICOS = Termino(5, "ALERGIA_ANALGESICOS", "Alergia a analgésicos")
ALERGIA_LACTOSA = Termino(6, "ALERGIA_LACTOSA", "Alergia a la lactosa")
HIPERTENSION = Termino(10, "HIPERTENSION", "Hipertensión")
ENFERMEDAD_RENAL = Termino(11, "ENFERMEDAD_RENAL", "Enfermedad renal")

DOLOR_CABEZA = Termino(1, "DOLOR_CABEZA", "Dolor de cabeza")
FIEBRE = Termino(2, "FIEBRE", "Fiebre")
DIARREA = Termino(10, "DIARREA", "Diarrea")

LOSARTAN = Termino(1, "LOSARTAN", "Losartán")

CATALOGO = Catalogo(
    medicamentos=(PARACETAMOL, PANADOL, IBUPROFENO, CETIRIZINA),
    condiciones=(
        TERCERA_EDAD,
        EMBARAZO,
        ALERGIA_ANALGESICOS,
        ALERGIA_LACTOSA,
        HIPERTENSION,
        ENFERMEDAD_RENAL,
    ),
    sintomas=(DOLOR_CABEZA, FIEBRE, DIARREA),
    tratamientos=(LOSARTAN,),
)

CATALOGO_FICTICIO = Catalogo(
    medicamentos=(
        MedicamentoCatalogo(
            7, "PRUEBAFENO", "Pruebafeno", (Presentacion(70, Decimal("250.50"), 3, 4),)
        ),
    ),
    condiciones=(
        Termino(20, "ALERGIA_PRUEBA", "Alergia de prueba"),
        Termino(21, "CONDICION_PRUEBA", "Condición de prueba"),
    ),
    sintomas=(Termino(30, "SINTOMA_PRUEBA", "Síntoma de prueba"),),
    tratamientos=(),
)


class CatalogoRepositoryEnMemoria:
    """Devuelve el catálogo fijado al construirlo, o falla si se indica."""

    def __init__(
        self, catalogo: Catalogo = CATALOGO, reglas: int = 33, error: Exception | None = None
    ) -> None:
        self.catalogo = catalogo
        self.reglas = reglas
        self.error = error

    def obtener_catalogo(self) -> Catalogo:
        if self.error is not None:
            raise self.error
        return self.catalogo

    def contar_reglas_aprobadas(self) -> int:
        if self.error is not None:
            raise self.error
        return self.reglas


class RegistroConsultaEnMemoria:
    """Guarda las consultas en una lista o, con `fallar=True`, simula un fallo técnico."""

    def __init__(self, fallar: bool = False) -> None:
        self.fallar = fallar
        self.registradas: list[tuple[UUID, DatosConsulta, Resolucion]] = []

    def registrar(self, datos: DatosConsulta, resolucion: Resolucion) -> UUID:
        if self.fallar:
            raise RuntimeError(MENSAJE_FALLO_SIMULADO)
        identificador = uuid4()
        self.registradas.append((identificador, datos, resolucion))
        return identificador
