"""Traducción de las reglas de la base (v_reglas_motor) a defrule de los niveles 2 a 5.

Premisas del MISMO tipo → O; de tipos DISTINTOS → Y.

Sujeto del hallazgo. MEDICAMENTO, PRINCIPIO_ACTIVO y FAMILIA ligan una variable (?m, ?pa, ?f);
las premisas que hablan de un producto (PRESENTACION_MG, FRECUENCIA, SIN_INDICACION) usan ?m, y
DOSIS_DIARIA usa ?pa. Si una regla liga a la vez ?m y ?pa (o ?f), un patrón dosis-toma exige que
sean del mismo producto. Las alternativas de un sujeto (?m&A|B) dan un hallazgo por sujeto.

Disparo único. Las alternativas de CONDICION, TRATAMIENTO y SINTOMA van dentro de un
(exists (or ...)): así la regla se dispara UNA sola vez aunque coincidan varias. Sin exists, CLIPS
crearía una instanciación por coincidencia y el mensaje saldría repetido. Los conteos (duplicación)
también van en exists: no son de un producto concreto.

Nivel 5. Sus reglas corren cuando los niveles 2, 3 y 4 ya terminaron (pila de foco) y antes de
resolver el nivel final: prioridad 30, o 25 si usan SIN_CONFLICTO, para que esa premisa vea
también los hallazgos de las demás reglas del nivel 5. resolver-nivel tiene prioridad 20.
VERIFICACION_COMPLETA lee el hecho que afirma el nivel 1; SIN_CONFLICTO exige que no haya ningún
hallazgo ADVERTIR ni DERIVAR ni ninguna salvaguarda del sistema (por síntoma o por medicamento no
verificado); los hallazgos ORIENTAR no son conflicto.

Los códigos se validan antes de interpolarlos y los mensajes se escapan como cadenas CLIPS.
"""

import re
from collections.abc import Iterable
from decimal import Decimal

from domain.regla_motor import Premisa, ReglaMotor, TipoPremisa

PATRON_CODIGO = re.compile(r"^[A-Z][A-Z0-9_]*$")
LIMITE_AUTOMEDICACION = "LIMITE_AUTOMEDICACION"
INTERVALO_MINIMO = "INTERVALO_MINIMO"
SALIENCIA_NIVEL_5 = 30
SALIENCIA_SIN_CONFLICTO = 25
"""Prioridades de las reglas de la base del nivel 5; resolver-nivel corre después, con 20."""

T = TipoPremisa
_SUJETOS = {T.MEDICAMENTO: ("?m", "medicamento"), T.PRINCIPIO_ACTIVO: ("?pa", "principio-activo"),
            T.FAMILIA: ("?f", "familia")}  # fmt: skip
_EXISTENCIA = {T.CONDICION: "condicion", T.TRATAMIENTO: "tratamiento", T.SINTOMA: "sintoma"}
_UNIDADES = {T.PRESENTACION_MG: "mg", T.DOSIS_DIARIA: "mg", T.DIAS: "dias", T.FRECUENCIA: "h"}


class PremisaNoAdmitida(ValueError):
    """La premisa no tiene una traducción definida: la regla no se carga."""


def _codigo(regla: ReglaMotor, premisa: Premisa) -> str:
    if premisa.codigo is None or not PATRON_CODIGO.fullmatch(premisa.codigo):
        raise PremisaNoAdmitida(f"{regla.codigo}: código no admitido en {premisa.tipo.value}.")
    return premisa.codigo


def _numero(valor: Decimal) -> str:
    return format(valor.normalize(), "f") if valor == valor.to_integral() else str(valor)


def _cadena(texto: str) -> str:
    return '"' + texto.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _operador(regla: ReglaMotor, premisa: Premisa) -> str:
    if premisa.operador is None:
        raise PremisaNoAdmitida(f"{regla.codigo}: {premisa.tipo.value} necesita un operador.")
    return premisa.operador


def _comparacion(regla: ReglaMotor, premisa: Premisa, variable: str) -> str:
    """(op variable valor) para una premisa numérica con valor fijo."""
    if premisa.valor is None:
        raise PremisaNoAdmitida(f"{regla.codigo}: {premisa.tipo.value} necesita un valor.")
    esperada = _UNIDADES.get(premisa.tipo)
    if premisa.unidad is not None and esperada is not None and premisa.unidad != esperada:
        raise PremisaNoAdmitida(
            f"{regla.codigo}: unidad {premisa.unidad!r} en {premisa.tipo.value}; "
            f"se esperaba {esperada!r}."
        )
    return f"({_operador(regla, premisa)} {variable} {_numero(premisa.valor)})"


def _o(pruebas: list[str]) -> str:
    return pruebas[0] if len(pruebas) == 1 else f"(or {' '.join(pruebas)})"


def _alguna(patrones: Iterable[str]) -> str:
    """Un patrón, o varias alternativas dentro de (exists (or ...)) para disparar una sola vez."""
    lista = list(patrones)
    if len(lista) == 1:
        return lista[0]
    return f"(exists (or {' '.join(lista)}))"


def _condiciones(regla: ReglaMotor) -> tuple[list[str], set[str]]:
    """Patrones del lado izquierdo y variables de sujeto que quedan ligadas."""
    por_tipo: dict[TipoPremisa, list[Premisa]] = {}
    for premisa in regla.premisas:
        por_tipo.setdefault(premisa.tipo, []).append(premisa)

    patrones: list[str] = []
    sujetos: set[str] = set()
    for tipo, premisas in por_tipo.items():
        if tipo in _SUJETOS:
            variable, plantilla = _SUJETOS[tipo]
            for p in premisas:
                if p.operador not in (None, "="):
                    raise PremisaNoAdmitida(f"{regla.codigo}: {tipo.value} solo admite '='.")
            codigos = "|".join(_codigo(regla, p) for p in premisas)
            patrones.append(f"({plantilla} (codigo {variable}&{codigos}))")
            sujetos.add(variable)
        elif tipo in _EXISTENCIA:
            plantilla = _EXISTENCIA[tipo]
            patrones.append(
                _alguna(f"({plantilla} (codigo {_codigo(regla, p)}))" for p in premisas)
            )
        elif tipo is T.PRESENTACION_MG:
            pruebas = [_comparacion(regla, p, "?mg") for p in premisas]
            patrones.append(f"(dosis-toma (medicamento ?m) (mg-presentacion ?mg&:{_o(pruebas)}))")
            sujetos.add("?m")
        elif tipo is T.DOSIS_DIARIA:
            limites = [p for p in premisas if p.codigo == LIMITE_AUTOMEDICACION]
            fijas = [p for p in premisas if p.codigo is None]
            if len(limites) + len(fijas) != len(premisas) or (limites and fijas):
                # Mezclar umbral y valor fijo exigiría un O entre patrones con sujeto ligado.
                raise PremisaNoAdmitida(
                    f"{regla.codigo}: DOSIS_DIARIA admite LIMITE_AUTOMEDICACION o valores fijos, "
                    "no ambos ni otros códigos."
                )
            if limites:
                # Contra el umbral que calculó el nivel 1, nunca contra un número fijo. Es un
                # patrón (no una consulta dentro de una restricción) para que Rete lo reevalúe.
                pruebas = [f"({_operador(regla, p)} ?dosis ?umbral)" for p in limites]
                patrones.append("(dosis-diaria (principio-activo ?pa) (mg ?dosis))")
                patrones.append(f"(umbral (principio-activo ?pa) (mg ?umbral&:{_o(pruebas)}))")
            else:
                pruebas = [_comparacion(regla, p, "?dosis") for p in fijas]
                patrones.append(f"(dosis-diaria (principio-activo ?pa) (mg ?dosis&:{_o(pruebas)}))")
            sujetos.add("?pa")
        elif tipo is T.DIAS:
            pruebas = [_comparacion(regla, p, "?dias") for p in premisas]
            patrones.append(f"(consulta (dias ?dias&:{_o(pruebas)}))")
        elif tipo is T.FRECUENCIA:
            for p in premisas:
                if (p.codigo, p.operador, p.valor) != (INTERVALO_MINIMO, "<", None):
                    raise PremisaNoAdmitida(
                        f"{regla.codigo}: FRECUENCIA solo admite INTERVALO_MINIMO con '<'."
                    )
            # El nivel 1 ya comparó con el intervalo más restrictivo.
            patrones.append("(frecuencia-menor-al-intervalo (medicamento ?m))")
            sujetos.add("?m")
        elif tipo in (T.CONTEO_FAMILIA, T.CONTEO_PRINCIPIO_ACTIVO):
            plantilla = "conteo-familia" if tipo is T.CONTEO_FAMILIA else "conteo-principio-activo"
            alternativas = []
            for i, p in enumerate(premisas):
                codigo = _codigo(regla, p) if p.codigo is not None else f"?c{i}"
                alternativas.append(
                    f"({plantilla} (codigo {codigo})"
                    f" (productos ?n{i}&:{_comparacion(regla, p, f'?n{i}')}))"
                )
            patrones.append(f"(exists {_o(alternativas)})")
        elif tipo is T.SIN_INDICACION:
            patrones.append("(sin-indicacion (medicamento ?m))")
            sujetos.add("?m")
        elif tipo in (T.VERIFICACION_COMPLETA, T.SIN_CONFLICTO):
            for p in premisas:
                if (p.codigo, p.operador, p.valor, p.unidad) != (None, None, None, None):
                    raise PremisaNoAdmitida(
                        f"{regla.codigo}: {tipo.value} no admite código, operador ni valor."
                    )
            if tipo is T.VERIFICACION_COMPLETA:
                patrones.append("(verificacion-completa)")
            else:
                patrones.append("(not (hallazgo (nivel ADVERTIR|DERIVAR)))")
                patrones.append("(not (sintoma-no-cubierto))")
                patrones.append("(not (medicamento-no-verificado))")
        else:  # pragma: no cover - todos los tipos del enum tienen traducción
            raise PremisaNoAdmitida(f"{regla.codigo}: tipo de premisa sin traducción {tipo}.")

    # Si la regla liga más de un sujeto, deben ser del mismo producto.
    if "?m" in sujetos and ("?pa" in sujetos or "?f" in sujetos):
        enlace = " (principio-activo ?pa)" if "?pa" in sujetos else ""
        enlace += " (familia ?f)" if "?f" in sujetos else ""
        patrones.append(f"(dosis-toma (medicamento ?m){enlace})")
    elif "?pa" in sujetos and "?f" in sujetos:
        patrones.append("(dosis-toma (principio-activo ?pa) (familia ?f))")
    return patrones, sujetos


def nombre_regla(regla: ReglaMotor) -> str:
    """Nombre del defrule: «NIVEL-N::<código>-v<versión>»."""
    return f"NIVEL-{regla.nivel_motor}::{regla.codigo}-v{regla.version}"


def traducir(regla: ReglaMotor) -> str:
    """Devuelve el defrule de la regla en el módulo de su nivel; lanza PremisaNoAdmitida."""
    patrones, sujetos = _condiciones(regla)
    slots = [
        f"(regla-id {int(regla.id)})",
        f"(codigo {_cadena(regla.codigo)})",
        f"(nivel-motor {int(regla.nivel_motor)})",
        f"(nivel {regla.nivel.value})",
        f"(especificidad {int(regla.especificidad)})",
        f"(mensajes {' '.join(_cadena(m) for m in regla.mensajes)})",
    ]
    for variable, slot in (("?m", "medicamento"), ("?pa", "principio-activo"), ("?f", "familia")):
        if variable in sujetos:
            slots.append(f"({slot} {variable})")
    lineas = [f"(defrule {nombre_regla(regla)}"]
    if regla.nivel_motor == 5:
        sin_conflicto = any(p.tipo is T.SIN_CONFLICTO for p in regla.premisas)
        saliencia = SALIENCIA_SIN_CONFLICTO if sin_conflicto else SALIENCIA_NIVEL_5
        lineas.append(f"  (declare (salience {saliencia}))")
    lineas += [*(f"  {p}" for p in patrones), "  =>"]
    lineas.append(f"  (assert (hallazgo {' '.join(slots)})))")
    return "\n".join(lineas)
