"""Recorrido de todos los usos correctos con un solo medicamento (lenta, de medición).

Mide el hueco conocido de la base de conocimiento (docs/motor-cinco-niveles.md): sin reglas de
orientación para un uso correcto, la mayoría termina en «Derivar al médico» sin regla. Reporta
cuántos usos correctos terminan así y el desglose por producto, para comparar la misma prueba
antes y después de agregar reglas.

No exige un número: ese número debe cambiar cuando el médico apruebe las reglas que faltan. Sí
exige que la definición de «uso correcto» sea coherente: ninguno debe disparar reglas de dosis,
frecuencia o duración, ni la salvaguarda por síntoma.

Un uso correcto (definido con los datos de la base, no con el motor):
- un solo producto, con una presentación que no requiere receta;
- una frecuencia que respeta el intervalo mínimo de la presentación;
- un síntoma para el que el producto está indicado;
- de 1 a 3 días;
- sin condiciones ni tratamientos;
- con la dosis diaria dentro del límite GENERAL de su principio activo.
"""

from collections import Counter
from collections.abc import Callable
from decimal import Decimal

import pytest
from sqlalchemy import Engine, text

from domain.catalogo import DatosConsulta, Termino, TomaMedicamento
from infrastructure.db.postgres_catalogo_repository import PostgresCatalogoRepository
from infrastructure.db.postgres_conocimiento_repository import PostgresConocimientoRepository
from infrastructure.inference.motor_clips import FabricaEntornoMotor, MotorClips

pytestmark = [pytest.mark.integration, pytest.mark.lento]

FRECUENCIAS = (4, 6, 8, 12, 24)
DIAS = (1, 2, 3)
TIPOS_DE_USO_INCORRECTO = ("dosis", "duracion")
"""Tipos de regla que un uso correcto no debe disparar (dosis, frecuencia y días)."""


def usos_correctos(engine: Engine) -> list[tuple[str, int, int, str, int]]:
    """(producto, id de presentación, cada N horas, síntoma, días) de cada uso correcto."""
    with engine.connect() as c:
        presentaciones = c.execute(
            text(
                "select m.codigo, p.id, p.mg, p.unidades_por_toma, p.intervalo_minimo_horas, "
                "l.mg_max_automedicacion from presentacion p "
                "join medicamento m on m.id = p.medicamento_id "
                "left join limite_dosis l on l.principio_activo_id = m.principio_activo_id "
                "and l.contexto = 'GENERAL' "
                "where not p.requiere_receta order by m.id, p.id"
            )
        ).all()
        indicados = c.execute(
            text(
                "select m.codigo, s.codigo from indicacion i "
                "join medicamento m on m.id = i.medicamento_id "
                "join sintoma s on s.id = i.sintoma_id order by m.id, s.id"
            )
        ).all()
    sintomas: dict[str, list[str]] = {}
    for producto, sintoma in indicados:
        sintomas.setdefault(producto, []).append(sintoma)
    usos = []
    for producto, presentacion, mg, unidades, intervalo, limite in presentaciones:
        for horas in FRECUENCIAS:
            dosis_diaria = mg * unidades * Decimal(24) / horas
            if horas < intervalo or (limite is not None and dosis_diaria > limite):
                continue
            for sintoma in sintomas.get(producto, []):
                usos += [(producto, presentacion, horas, sintoma, d) for d in DIAS]
    return usos


def test_recorrido_de_usos_correctos(
    engine_pruebas: Engine, informe: Callable[[str], None]
) -> None:
    conocimiento = PostgresConocimientoRepository(engine_pruebas).obtener_conocimiento()
    catalogo = PostgresCatalogoRepository(engine_pruebas).obtener_catalogo()
    motor = MotorClips(FabricaEntornoMotor(conocimiento))
    tipo = {r.codigo: r.tipo for r in conocimiento.reglas}
    usos = usos_correctos(engine_pruebas)
    assert usos, "no hay usos correctos que recorrer"

    resultados: Counter[str] = Counter()
    por_producto: dict[str, Counter[str]] = {}
    reglas: Counter[str] = Counter()
    incoherentes = []
    for producto, presentacion_id, horas, sintoma, dias in usos:
        medicamento = catalogo.medicamento(producto)
        assert medicamento is not None
        presentacion = medicamento.presentacion(presentacion_id)
        assert presentacion is not None
        termino = catalogo.sintoma(sintoma)
        assert isinstance(termino, Termino)
        evaluacion = motor.evaluar(
            DatosConsulta(
                (TomaMedicamento(medicamento, presentacion, horas),),
                dias_tratamiento=dias,
                sintomas=(termino,),
            )
        )
        resolucion = evaluacion.resolucion
        etiqueta = "Derivar sin regla" if resolucion.sin_regla else resolucion.nivel.etiqueta
        resultados[etiqueta] += 1
        por_producto.setdefault(medicamento.nombre, Counter())[etiqueta] += 1
        codigos = {h.codigo for h in evaluacion.hallazgos}
        reglas.update(codigos)
        if resolucion.sintomas_no_cubiertos or any(
            tipo[c] in TIPOS_DE_USO_INCORRECTO for c in codigos
        ):
            incoherentes.append((producto, horas, sintoma, dias, sorted(codigos)))

    sin_regla = resultados["Derivar sin regla"]
    informe(
        f"Usos correctos: {len(usos)}; terminan en «Derivar sin regla»: {sin_regla} "
        f"({100 * sin_regla / len(usos):.0f} %)"
    )
    for producto, conteo in por_producto.items():
        informe(
            f"  {producto}: {sum(conteo.values())} → "
            + ", ".join(f"{etiqueta} {n}" for etiqueta, n in conteo.most_common())
        )
    informe(
        "  Reglas disparadas: "
        + (", ".join(f"{c} ({n})" for c, n in sorted(reglas.items())) or "ninguna")
    )
    assert incoherentes == [], incoherentes[:3]
