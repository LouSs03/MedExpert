# Motor de inferencia de cinco niveles

El motor razona sobre la consulta del formulario con CLIPS. Cada nivel es un `defmodule` y la pila
de foco los ejecuta en orden. Cada consulta se evalúa en un entorno CLIPS nuevo que se descarta al
terminar, así que no hay estado compartido entre consultas. El adaptador
(`src/infrastructure/inference/motor_clips.py`) implementa el puerto `MotorInferencia`; el dominio
y la aplicación no importan clipspy.

| Nivel | Módulo | Qué hace | Mensajes |
|---|---|---|---|
| 1 | `NIVEL-1` | Abstracción y cálculo: principio activo y familia de cada producto, dosis por toma y al día, dosis diaria **por principio activo**, conteos, umbral e intervalo aplicables, frecuencia insuficiente, falta de indicación | Ninguno: solo hechos |
| 2 | `NIVEL-2` | Reglas de la base con `nivel_motor = 2` (contraindicaciones, interacciones, propiedades) | `regla_mensaje` |
| 3 | `NIVEL-3` | Reglas con `nivel_motor = 3` (dosis, duplicación, frecuencia) | `regla_mensaje` |
| 4 | `NIVEL-4` | Reglas con `nivel_motor = 4` (duración, pertinencia) y la salvaguarda de cobertura por síntoma (regla del sistema) | `regla_mensaje`; FR-020 para la salvaguarda |
| 5 | `NIVEL-5` | Resolución: nivel final, orden de presentación y explicación | Solo los textos del sistema (FR-011 y FR-020) |

## Criterios fijos

- **Gana siempre el valor más restrictivo.** En un techo de dosis gana el más bajo y en un
  intervalo mínimo, el más alto. El umbral de un principio activo es el `mg_max_automedicacion`
  más bajo entre la fila `GENERAL` y los contextos que activan las condiciones de la persona. La
  frecuencia se compara con el intervalo más largo entre el de la presentación y el del contexto.
- **Duplicación.** La dosis diaria se suma por principio activo, no por producto. Así, Paracetamol
  y Panadol se suman en un solo hecho y la duplicación se detecta sin una regla especial.
- **Sin síntomas no hay falta de indicación.** Si la persona no marca ningún síntoma, no se
  afirma que el medicamento no esté indicado.
- **Nivel final.** Es el más restrictivo de los hallazgos (DERIVAR > ADVERTIR > ORIENTAR). Si
  ninguna regla se dispara, el resultado es DERIVAR con el mensaje de combinación no cubierta.
- **Salvaguarda de cobertura por síntoma (FR-020).** Si un síntoma marcado no está indicado para
  NINGUNO de los medicamentos declarados, el nivel sube a ADVERTIR como mínimo y el síntoma se
  nombra con el texto de FR-020, que enumera los medicamentos. Hace falta además de N4-04, que
  solo mira si ningún síntoma está indicado para un producto: con «dolor de cabeza + calambres»
  y paracetamol, N4-04 no se dispara y los calambres quedarían en silencio. Va marcada como
  pendiente de aprobación médica. Si no se disparó ninguna regla, salen los dos mensajes del
  sistema en este orden: primero el de combinación no cubierta (no se evaluó nada) y después el de
  la salvaguarda, que dice qué síntomas quedan fuera de la base. Ejemplo: paracetamol con dolor de
  cabeza y calambres, 1 día y sin condiciones.
- **Orden de los mensajes.** Primero el nivel más severo, luego la especificidad mayor y por
  último el código.

## Traducción de premisas (`traductor_premisas.py`)

- **Combinación.** Las premisas del mismo tipo se combinan con O y las de tipos distintos, con
  Y. Las alternativas de condición, tratamiento y síntoma van en `(exists (or ...))`, para que la
  regla se dispare una sola vez aunque coincidan varias.
- **Sujeto.** `MEDICAMENTO`, `PRINCIPIO_ACTIVO` y `FAMILIA` ligan el sujeto del hallazgo. Las
  premisas numéricas se comparan contra el hecho de ese mismo sujeto. Por ejemplo, la dosis diaria
  de N3-03 es la del paracetamol.
- **Umbral calculado.** `DOSIS_DIARIA` con `LIMITE_AUTOMEDICACION` se compara con el umbral que
  calculó el nivel 1, nunca con un número fijo.
- **Premisas sin traducción.** Una premisa sin traducción definida impide arrancar el motor; la
  regla no se ignora en silencio. Por ejemplo, `DOSIS_DIARIA` que mezcla umbral y valor fijo, o
  `FRECUENCIA` con un código distinto de `INTERVALO_MINIMO`.

## Huecos conocidos

### De la base de conocimiento: no hay reglas de orientación para un uso correcto

**Hallazgo.** Las 33 reglas son advertencias, contraindicaciones, interacciones, límites de dosis
y de duración. Ninguna dice que un uso correcto es adecuado. La única regla *Orientar* que no
exige ninguna condición es N2-16, y solo aplica a cetirizina. Por eso un uso correcto de
paracetamol, Panadol o ibuprofeno no dispara ninguna regla y termina en *Derivar al médico* con
el mensaje de combinación no cubierta.

Caso concreto: paracetamol 500 mg cada 8 horas para el dolor de cabeza, 1 día, sin condiciones ni
tratamientos. La dosis está dentro del umbral, la frecuencia respeta el intervalo y el síntoma
está indicado; aun así el resultado es *Derivar al médico*, sin regla.

**Evidencia.** La prueba `tests/integration/test_usos_correctos.py` recorre todos los usos
correctos posibles con un solo medicamento. El uso correcto se define con los datos de la base,
no con el motor:

- cada presentación que no requiere receta;
- cada frecuencia que respeta el intervalo mínimo;
- cada síntoma para el que el producto está indicado;
- de 1 a 3 días;
- sin condiciones ni tratamientos;
- con la dosis diaria dentro del límite GENERAL.

Reporta cuántos terminan en *Derivar* sin regla y el desglose por producto. Se repite con:

```bash
pytest tests/integration/test_usos_correctos.py
```

#### Estado «antes»: 33 reglas, sin reglas de orientación base

Medición del 24/11/2026 en la base de pruebas, con las 33 reglas aprobadas hasta entonces
(N2-01 a N4-04). Es la referencia para medir el efecto de agregar reglas de orientación.

| Producto | Usos correctos | Resultado |
|---|---|---|
| Paracetamol | 120 | 120 *Derivar al médico* sin regla |
| Panadol | 84 | 84 *Derivar al médico* sin regla |
| Ibuprofeno | 60 | 60 *Derivar al médico* sin regla |
| Cetirizina | 6 | 6 *Orientar* (N2-16) |
| **Total** | **270** | **264 sin regla (98 %)**, 6 *Orientar* |

> Corrección: una primera medición, hecha con un script suelto, contó 228 de 234. Ese script
> excluía las presentaciones de 800 mg o más para dejar fuera el ibuprofeno de 800 mg, y con eso
> dejaba fuera también el paracetamol de 1000 mg, que no requiere receta. La prueba versionada
> filtra por `requiere_receta` y da 264 de 270. La conclusión no cambia.

**La distribución de la prueba por pares no muestra este hueco.** En ella salen 66 *Derivar* de
80 casos, pero ninguno es «sin regla»: cada caso dispara entre 1 y 20 reglas. Esos *Derivar* se
deben al muestreo. El generador combina dosis altas y frecuencias de cada 4 horas tan a menudo
como las seguras: N3-01 (dosis diaria sobre el umbral) aparece en 59 de los 66, seguida de N2-10,
N2-11, N3-03, N3-02 y N2-04. La prueba por pares demuestra que el motor aplica bien las reglas;
la evidencia del hueco es el recorrido de usos correctos.

**Qué falta, y quién debe hacerlo.** Una o varias reglas de nivel *Orientar* que cubran el uso
correcto de cada producto. Su texto, sus premisas y su aprobación corresponden al **médico
especialista** (Principios I y II): el sistema no escribe texto clínico ni inventa una
orientación. Cuando se aprueben, entran como reglas nuevas de la base, sin cambiar el código.
Habrá que agregar su caso a la biblioteca de aceptación y repetir este recorrido para compararlo
con el estado «antes».

### De cobertura de reglas: N3-05

| Regla | Por qué no se alcanza hoy | Qué la haría alcanzable |
|---|---|---|
| N3-05 (dos o más productos de la familia `AINE_NO_SELECTIVO`) | Ibuprofeno es el único AINE del catálogo, y el formulario no permite declarar el mismo producto dos veces | Agregar a `medicamento` otro producto de la familia `AINE_NO_SELECTIVO` (por ejemplo, otro ibuprofeno de marca o un naproxeno), con su presentación |

La regla está bien traducida. La biblioteca de aceptación la prueba agregando un segundo AINE en
una transacción que se deshace (`tests/integration/aceptacion/casos_motor.yaml`). No es un error:
anticipa un catálogo con más AINE.

## Pruebas

- **Biblioteca de aceptación** (`tests/integration/aceptacion/`). Tiene un caso mínimo por cada
  una de las 33 reglas, con su nivel y el texto literal de `regla_mensaje`. Es la red de
  regresión: si cambia una regla validada por el médico, su caso falla.
- **Por pares** (`tests/integration/test_pares.py`, lenta). 80 consultas cubren los 3485 pares de
  valores de 30 factores: dos medicamentos con presentación y frecuencia, días, y cada condición,
  tratamiento y síntoma. Se comparan con un oráculo escrito desde esta semántica, sin usar el
  código del motor. La prueba exige además que aparezcan los tres niveles y que se ejerciten
  todas las reglas alcanzables (32 de 33; falta N3-05).
- **Sensibilidad** (`tests/integration/test_sensibilidad.py`, lenta). Rompe el motor a propósito
  de cuatro maneras y exige que la prueba por pares detecte cada una.
- **Usos correctos** (`tests/integration/test_usos_correctos.py`, lenta, de medición). Mide el
  hueco de las reglas de orientación; reporta, no exige un número.
- **Niveles 1 y 5 y traducción** (`tests/unit/inference/`). Se prueban con CLIPS real y reglas de
  prueba, incluida la comprobación de que el `exists` dispara la regla una sola vez.

Las tres pruebas de evidencia imprimen sus cifras en un resumen «Evidencia de validación» al
final de la corrida (sin necesidad de `-s`):

```bash
pytest -m lento
```

## Evidencia de validación del motor

Resultados del 24/11/2026 contra la base de pruebas, con las 33 reglas aprobadas vigentes. Se
repiten con `pytest -m lento`.

### Prueba por pares

- **Cobertura:** 80 casos cubren los **3485** pares válidos de valores de 30 factores.
- **Resultado: 0 discrepancias** con el oráculo.
- **Distribución de niveles:**

  | Nivel | Casos |
  |---|---|
  | *Derivar al médico* | 66 |
  | *Orientar* | 9 |
  | *Advertir* | 5 |
  | sin ninguna regla | 0 |

- **Reglas ejercitadas:** 32 de 33 se disparan en al menos un caso. Falta N3-05, el hueco conocido.
- **Reglas por caso:** entre 1 y 20.
- **Salvaguarda por síntoma:** se activa en 34 casos.

La distribución refleja el muestreo, no la frecuencia real de las consultas (ver el hueco
anterior). Lo que importa es que el motor y el oráculo coinciden en todos los casos.

### Análisis de sensibilidad (mutantes)

Una prueba solo vale si detecta errores. Para comprobarlo se rompió el motor a propósito, de
cuatro maneras, y se volvieron a evaluar los 80 casos de la prueba por pares contra el mismo
oráculo:

| Mutante | Cómo se rompió | Casos con discrepancia |
|---|---|---|
| Sin N2-09 | Se quitó la regla N2-09 (ibuprofeno con losartán) del conocimiento | 6 |
| Umbral más alto | En el nivel 1, el umbral toma el `mg_max_automedicacion` MÁS ALTO en vez del más bajo | 27 |
| Intervalo sin contexto | La frecuencia se compara solo con el intervalo de la presentación, ignorando los de contexto | 9 |
| Sin salvaguarda | Se quitó la regla del sistema del nivel 4 (salvaguarda por síntoma) | 34 |
| Motor correcto | — | 0 |

Los cuatro mutantes se detectan, y cada uno en tantos casos como su efecto alcanza. Por ejemplo,
quitar la salvaguarda se nota en los 34 casos donde estaba activa. La prueba por pares discrimina
entre un motor correcto y uno con errores en cada nivel: reglas de la base, cálculo del nivel 1 y
reglas del sistema.

Los mutantes están en `tests/integration/test_sensibilidad.py`. Se aplican con `monkeypatch`
sobre los constructos CLIPS en memoria, sin cambiar el código del repositorio, y cada uno
comprueba que su modificación se aplicó de verdad. Así, si el motor cambia, la prueba no pasa en
silencio con un mutante que ya no muta nada.
