"""Catálogo del formulario (esquema v2) y datos de una consulta."""

from decimal import Decimal

import pytest

from domain.catalogo import (
    FRECUENCIAS_HORAS,
    DatosConsulta,
    MedicamentoCatalogo,
    Presentacion,
    TomaMedicamento,
)
from fakes.catalogo import (
    ALERGIA_ANALGESICOS,
    ALERGIA_LACTOSA,
    CATALOGO,
    CETIRIZINA,
    IBUPROFENO,
    PANADOL,
    PARACETAMOL,
)


@pytest.mark.parametrize(
    "intervalo, esperadas",
    [
        (1, (4, 6, 8, 12, 24)),
        (4, (4, 6, 8, 12, 24)),
        (6, (6, 8, 12, 24)),
        (8, (8, 12, 24)),
        (12, (12, 24)),
        (24, (24,)),
        (48, ()),
    ],
)
def test_frecuencias_iguales_o_mayores_al_intervalo_minimo(
    intervalo: int, esperadas: tuple[int, ...]
) -> None:
    assert Presentacion(1, Decimal("500"), 1, intervalo).frecuencias == esperadas


def test_las_frecuencias_candidatas_son_las_del_formulario() -> None:
    assert FRECUENCIAS_HORAS == (4, 6, 8, 12, 24)


def test_frecuencias_del_medicamento_antes_de_elegir_la_dosis() -> None:
    # Ibuprofeno: 400 y 600 mg cada 6 h como mínimo, 800 mg cada 8 h.
    assert IBUPROFENO.frecuencias == (6, 8, 12, 24)
    assert CETIRIZINA.frecuencias == (12, 24)


def test_alergias_por_prefijo_y_resto_de_condiciones_en_orden() -> None:
    assert CATALOGO.alergias == (ALERGIA_ANALGESICOS, ALERGIA_LACTOSA)
    assert [c.codigo for c in CATALOGO.otras_condiciones] == [
        "TERCERA_EDAD",
        "EMBARAZO",
        "HIPERTENSION",
        "ENFERMEDAD_RENAL",
    ]


def test_busquedas_por_codigo() -> None:
    assert CATALOGO.medicamento("PANADOL") == PANADOL
    assert CATALOGO.medicamento("ASPIRINA") is None
    assert CATALOGO.condicion("EMBARAZO") is not None
    assert CATALOGO.sintoma("FIEBRE") is not None
    assert CATALOGO.tratamiento("LOSARTAN") is not None
    assert PARACETAMOL.presentacion(3) == PARACETAMOL.presentaciones[2]
    assert PARACETAMOL.presentacion(4) is None  # la 4 es de Panadol


def _toma(
    medicamento: MedicamentoCatalogo = PARACETAMOL, presentacion: int = 1, frecuencia: int = 8
) -> TomaMedicamento:
    elegida = medicamento.presentacion(presentacion)
    assert elegida is not None
    return TomaMedicamento(medicamento, elegida, frecuencia)


def test_toma_valida_con_unidades_de_la_presentacion() -> None:
    toma = _toma(presentacion=2)
    assert toma.unidades == 2


def test_toma_rechaza_dosis_de_otro_medicamento() -> None:
    with pytest.raises(ValueError, match="no corresponde"):
        TomaMedicamento(PARACETAMOL, PANADOL.presentaciones[0], 8)


def test_toma_rechaza_frecuencia_no_ofrecida() -> None:
    with pytest.raises(ValueError, match="frecuencia"):
        _toma(IBUPROFENO, presentacion=8, frecuencia=6)


def test_paracetamol_y_panadol_juntos_si_estan_permitidos() -> None:
    """Son productos distintos con el mismo principio activo: N3-02 debe poder detectarlo."""
    datos = DatosConsulta((_toma(PARACETAMOL, 1), _toma(PANADOL, 4)), dias_tratamiento=3)
    assert len(datos.medicamentos) == 2


def test_el_mismo_producto_dos_veces_no_esta_permitido() -> None:
    with pytest.raises(ValueError, match="más de una vez"):
        DatosConsulta((_toma(PARACETAMOL, 1), _toma(PARACETAMOL, 3)), dias_tratamiento=3)


def test_consulta_sin_medicamentos_no_esta_permitida() -> None:
    with pytest.raises(ValueError, match="al menos un medicamento"):
        DatosConsulta((), dias_tratamiento=3)


def test_los_dias_no_tienen_maximo_clinico() -> None:
    """El formulario solo exige el dato; si es seguro lo decide el motor (N4-01 a N4-03)."""
    assert DatosConsulta((_toma(),), dias_tratamiento=365).dias_tratamiento == 365
    with pytest.raises(ValueError, match="al menos 1"):
        DatosConsulta((_toma(),), dias_tratamiento=0)
