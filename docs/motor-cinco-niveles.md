# Motor de inferencia de cinco niveles

El motor razona sobre la consulta del formulario con CLIPS. Cada nivel es un `defmodule` y la pila
de foco los ejecuta en orden. Cada consulta se evalúa en un entorno CLIPS nuevo que se descarta al
terminar, así que no hay estado compartido entre consultas. El adaptador
(`src/infrastructure/inference/motor_clips.py`) implementa el puerto `MotorInferencia`; el dominio
y la aplicación no importan clipspy.

| Nivel | Módulo | Qué hace | Mensajes |
|---|---|---|---|
| 1 | `NIVEL-1` | Abstracción y cálculo: principio activo y familia de cada producto, dosis por toma y al día, dosis diaria **por principio activo**, conteos, umbral e intervalo aplicables (y qué condiciones bajaron el umbral), frecuencia insuficiente, falta de indicación, verificación completa | Ninguno: solo hechos |
| 2 | `NIVEL-2` | Reglas de la base con `nivel_motor = 2` (contraindicaciones, interacciones, propiedades) | `regla_mensaje` |
| 3 | `NIVEL-3` | Reglas con `nivel_motor = 3` (dosis, duplicación, frecuencia) | `regla_mensaje` |
| 4 | `NIVEL-4` | Reglas con `nivel_motor = 4` (duración, pertinencia) y la salvaguarda de cobertura por síntoma (regla del sistema) | `regla_mensaje`; FR-020 para la salvaguarda |
| 5 | `NIVEL-5` | Reglas con `nivel_motor = 5` (N5-01: verificado y sin conflicto) y después la resolución: nivel final, orden de presentación y explicación | `regla_mensaje` para N5-01; textos del sistema (FR-011 y FR-020) |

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
  ninguna regla se dispara, ni siquiera N5-01, el resultado es DERIVAR con el mensaje de
  combinación no cubierta.
- **ORIENTAR significa «se verificó y pasó», nunca «no ocurrió nada».** N5-01 (nivel 5,
  ORIENTAR) exige dos premisas:
  - `VERIFICACION_COMPLETA`: el conocimiento permitió verificar lo declarado. Para **todos** los
    medicamentos, su principio activo tiene un máximo diario aplicable (el nivel 3 pudo comparar
    la dosis) y su presentación tiene intervalo mínimo (N3-06 pudo comparar la frecuencia). No
    incluye la cobertura de síntomas, que es trabajo de la salvaguarda.
  - `SIN_CONFLICTO`: ningún hallazgo ADVERTIR ni DERIVAR, ni ninguna salvaguarda del sistema (por
    síntoma o por medicamento no verificado). Los hallazgos ORIENTAR no son conflicto y conviven
    con N5-01: la cetirizina muestra N2-16 (somnolencia) junto a N5-01, y con más de 3 días se ve
    N4-01 junto a N5-01.

  Se evalúa en el nivel 5, en dos etapas por prioridad: primero N5-01, cuando los niveles 2, 3 y
  4 ya terminaron y todos sus hallazgos existen; después se resuelve el nivel final, que ya cuenta
  el hallazgo de N5-01.
- **Salvaguardas del sistema (nivel 4).** Son de seguridad, no de criterio clínico: no se da una
  respuesta tranquilizadora sobre algo que no se revisó. Las dos elevan el nivel como mínimo
  (nunca lo bajan), nombran su objeto y van marcadas como pendientes de aprobación médica. El
  nivel al que suben es distinto porque las situaciones lo son.
  - **Cobertura por síntoma (FR-020), a ADVERTIR.** El medicamento SÍ se verificó; lo que queda
    sin atender es un síntoma. Un síntoma marcado que no está indicado para NINGUNO de los
    medicamentos declarados se nombra con el texto de FR-020, que enumera los medicamentos. Hace
    falta además de N4-04, que solo mira si ningún síntoma está indicado para un producto: con
    «dolor de cabeza + calambres» y paracetamol, N4-04 no se dispara y los calambres quedarían en
    silencio. Si no se disparó ninguna regla, salen primero el mensaje de combinación no cubierta
    (no se evaluó nada) y después el de la salvaguarda. Ejemplo: paracetamol con dolor de cabeza y
    calambres, 1 día y sin condiciones (DERIVAR sin regla, con los dos mensajes).
  - **Verificación por medicamento, a DERIVAR.** Del medicamento NO se pudo verificar nada, ni
    dosis ni intervalo (su principio activo no tiene máximo diario aplicable, o su presentación no
    tiene intervalo mínimo): el sistema no puede valorar su seguridad en absoluto, así que DERIVAR
    es el nivel honesto. Es el complemento exacto de `VERIFICACION_COMPLETA`: si alguno no se
    verifica, N5-01 no se dispara, y esta salvaguarda nombra cuál. Lo que aporta no es bajar el
    nivel, sino **dar un Derivar con una razón concreta en lugar del mensaje genérico de
    combinación no cubierta**: por eso **impide «sin regla»**. Hoy no se da con los datos cargados
    (los tres principios activos tienen límite GENERAL), pero ocurrirá en cuanto entre un
    medicamento sin límites. Que termine en ORIENTAR porque otra regla lo disparó no es criterio
    clínico, es criterio de seguridad.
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
- **Nivel 5.** Sus reglas corren antes que `resolver-nivel` (prioridad 20): con prioridad 30, o 25
  si usan `SIN_CONFLICTO`, para que esa premisa vea también los hallazgos de las demás reglas del
  nivel 5. `VERIFICACION_COMPLETA` lee el hecho `verificacion-completa` del nivel 1;
  `SIN_CONFLICTO` se traduce como `(not (hallazgo (nivel ADVERTIR|DERIVAR)))`,
  `(not (sintoma-no-cubierto))` y `(not (medicamento-no-verificado))`. Las dos solo se admiten en
  el nivel 5 y sin código, operador ni valor.
- **Premisas sin traducción.** Una premisa sin traducción definida impide arrancar el motor; la
  regla no se ignora en silencio. Por ejemplo, `DOSIS_DIARIA` que mezcla umbral y valor fijo, o
  `FRECUENCIA` con un código distinto de `INTERVALO_MINIMO`. Así pasó el 25/11/2026 con N5-01:
  entró a la base antes de que el motor supiera interpretar sus premisas, y el motor se negó a
  arrancar hasta tener su semántica definida.

## Página de resultado

La página es para quien consulta: no muestra códigos de regla, niveles del motor ni qué regla
subió el resultado. En orden:

- **Veredicto**: un titular en lenguaje llano («No encontramos ningún problema», «Consulte antes
  de tomarlo» o «No lo tome por su cuenta»), una línea de apoyo y el nombre del nivel.
- **Por qué**: los mensajes literales en dos grupos, «Lo más importante» (su nivel es el final) y
  «Además, tenga en cuenta» (el resto), en el orden del nivel 5. Un grupo vacío no se dibuja. Los
  mensajes del sistema van en el grupo de su nivel. Cada regla sale una vez; con varios
  medicamentos se indica a cuáles se refiere.
- **Lo que va a tomar**, siempre. Por cada medicamento, en frases: lo declarado («2 tabletas de
  500 mg cada 6 horas, durante 5 días»), lo que suma al día, el máximo y por qué es ese («2250 mg
  al día, reducido por tercera edad») y el intervalo mínimo. Si varios productos comparten
  principio activo, la suma y el máximo se dicen una sola vez. En negrita, la cifra que causó el
  veredicto. Son cifras del nivel 1 y de `limite_dosis`, no consejo.
- **Cómo tomarlo**, solo si el nivel final es ORIENTAR. Muestra los textos de
  `medicamento_informacion` de cada medicamento, en orden, con su fuente. No se muestra en
  ADVERTIR ni en DERIVAR: explicar cómo tomar algo que el sistema acaba de desaconsejar es
  contradictorio. Un medicamento sin filas en esa tabla no aparece en el bloque.

**Explicabilidad pendiente.** Los códigos de las reglas, las subidas por nivel y las cifras de cada
hallazgo se conservan en el modelo de la página (`explicabilidad`) y los códigos viajan en
`data-regla`, para una vista aparte que todavía no existe. Mientras no exista, la interfaz no
cumple la parte de «mostrar los códigos» del Principio III de la constitución ni FR-010.

## Huecos conocidos

### De la base de conocimiento: faltaban reglas de orientación para un uso correcto (resuelto con N5-01)

**Hallazgo.** Las 33 reglas aprobadas hasta el 24/11/2026 son advertencias, contraindicaciones,
interacciones, límites de dosis y de duración. Ninguna dice que un uso correcto es adecuado. La
única regla *Orientar* que no exige ninguna condición es N2-16, y solo aplica a cetirizina. Por
eso un uso correcto de paracetamol, Panadol o ibuprofeno no disparaba ninguna regla y terminaba en
*Derivar al médico* con el mensaje de combinación no cubierta.

Caso concreto: paracetamol 500 mg cada 8 horas para el dolor de cabeza, 1 día, sin condiciones ni
tratamientos. La dosis está dentro del umbral, la frecuencia respeta el intervalo y el síntoma
está indicado; aun así el resultado era *Derivar al médico*, sin regla.

**Solución.** El 25/11/2026 se aprobó N5-01 (nivel 5, *Orientar*): «se verificó y no hay
conflicto». Su semántica está en los criterios fijos.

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

#### Estado «después»: 34 reglas, con N5-01

Medición del 25/11/2026 en la base de pruebas, con la misma prueba y los mismos 270 usos
correctos.

| Producto | Usos correctos | Resultado |
|---|---|---|
| Paracetamol | 120 | 120 *Orientar* (N5-01) |
| Panadol | 84 | 84 *Orientar* (N5-01) |
| Ibuprofeno | 60 | 60 *Orientar* (N5-01) |
| Cetirizina | 6 | 6 *Orientar* (N2-16 y N5-01) |
| **Total** | **270** | **0 sin regla (0 %)**, 270 *Orientar* |

De 264 de 270 usos correctos derivados sin regla (98 %) se pasó a 0 de 270. N5-01 se dispara en
los 270; en ninguno se dispara una regla de dosis, frecuencia o duración, ni la salvaguarda.

Su texto, sus premisas y su aprobación corresponden al **médico especialista** (Principios I y
II): el sistema no escribe texto clínico. N5-01 entró como regla de la base; el código solo
aprendió a interpretar sus dos tipos de premisa nuevos.

#### Un medicamento sin verificar nunca termina en *Orientar*

El hueco de seguridad que dejaría N5-01 —que un medicamento sin límites verificables terminara en
*Orientar* porque otra regla lo disparó— lo cierra la **salvaguarda de verificación** (ver los
criterios fijos): por cada medicamento declarado sin máximo diario aplicable o sin intervalo
mínimo de presentación, un hallazgo del sistema eleva el nivel a *Derivar* y lo nombra. No se da
una respuesta sobre la seguridad de algo de lo que no se verificó nada; lo que aporta es un
*Derivar* con una razón concreta en vez del mensaje genérico de combinación no cubierta.

`VERIFICACION_COMPLETA` nunca es falsa con los datos cargados: los tres principios activos tienen
fila `GENERAL` en `limite_dosis` y `presentacion.intervalo_minimo_horas` es NOT NULL. Por eso la
prueba por pares no la ejercita en falso; lo hace el caso de aceptación `principio-activo-sin-limite`,
que agrega un producto sin límite en una transacción que se deshace y comprueba que el resultado es
*Derivar* con la salvaguarda de verificación, no *Derivar* «sin regla».

### De cobertura de reglas: N3-05

| Regla | Por qué no se alcanza hoy | Qué la haría alcanzable |
|---|---|---|
| N3-05 (dos o más productos de la familia `AINE_NO_SELECTIVO`) | Ibuprofeno es el único AINE del catálogo, y el formulario no permite declarar el mismo producto dos veces | Agregar a `medicamento` otro producto de la familia `AINE_NO_SELECTIVO` (por ejemplo, otro ibuprofeno de marca o un naproxeno), con su presentación |

La regla está bien traducida. La biblioteca de aceptación la prueba agregando un segundo AINE en
una transacción que se deshace (`tests/integration/aceptacion/casos_motor.yaml`). No es un error:
anticipa un catálogo con más AINE.

## Pruebas

- **Biblioteca de aceptación** (`tests/integration/aceptacion/`). Tiene un caso mínimo por cada
  una de las 34 reglas, con su nivel y el texto literal de `regla_mensaje`. Es la red de
  regresión: si cambia una regla validada por el médico, su caso falla. Incluye además:
  - los usos correctos que antes derivaban sin regla y ahora solo orienta N5-01;
  - la cetirizina con N2-16 y N5-01 juntas;
  - un principio activo sin límite, que deriva con la salvaguarda de verificación en vez de
    «sin regla».
- **Por pares** (`tests/integration/test_pares.py`, lenta). 80 consultas cubren los 3485 pares de
  valores de 30 factores: dos medicamentos con presentación y frecuencia, días, y cada condición,
  tratamiento y síntoma. Se comparan con un oráculo escrito desde esta semántica, sin usar el
  código del motor. La prueba exige además que aparezcan los tres niveles y que se ejerciten
  todas las reglas alcanzables (33 de 34; falta N3-05).
- **Sensibilidad** (`tests/integration/test_sensibilidad.py`, lenta). Rompe el motor a propósito
  de seis maneras y exige que la prueba por pares detecte cada una.
- **Usos correctos** (`tests/integration/test_usos_correctos.py`, lenta, de medición). Mide
  cuántos usos correctos derivan sin regla; reporta, no exige un número.
- **Niveles 1 y 5 y traducción** (`tests/unit/inference/`). Se prueban con CLIPS real y reglas de
  prueba, incluida la comprobación de que el `exists` dispara la regla una sola vez.

Las tres pruebas de evidencia imprimen sus cifras en un resumen «Evidencia de validación» al
final de la corrida (sin necesidad de `-s`):

```bash
pytest -m lento
```

## Evidencia de validación del motor

Resultados del 25/11/2026 contra la base de pruebas, con las 34 reglas aprobadas vigentes. Se
repiten con `pytest -m lento`. Con las 33 reglas anteriores (24/11/2026) las cifras de esta
sección eran las mismas, salvo las reglas ejercitadas (32 de 33).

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

- **Reglas ejercitadas:** 33 de 34 se disparan en al menos un caso. Falta N3-05, el hueco conocido.
- **N5-01:** se dispara en los 9 casos *Orientar*. Ninguno de los 80 casos es «sin regla», ni
  antes ni después de N5-01: todos disparaban al menos una regla.
- **Reglas por caso:** entre 1 y 20.
- **Salvaguarda por síntoma:** se activa en 34 casos.
- **Salvaguarda de verificación:** 0 casos. Todos los medicamentos del catálogo tienen límites, así
  que no se activa en la prueba por pares; su evidencia está en la biblioteca de aceptación.

La distribución refleja el muestreo, no la frecuencia real de las consultas: por eso no cambió
con N5-01 ni con la salvaguarda de verificación, y la evidencia del efecto de N5-01 es el recorrido
de usos correctos. Lo que importa es que el motor y el oráculo coinciden en todos los casos.

### Análisis de sensibilidad (mutantes)

Una prueba solo vale si detecta errores. Para comprobarlo se rompió el motor a propósito, de seis
maneras, y se volvieron a evaluar los 80 casos de la prueba por pares contra el mismo oráculo:

| Mutante | Cómo se rompió | Casos con discrepancia |
|---|---|---|
| Sin N2-09 | Se quitó la regla N2-09 (ibuprofeno con losartán) del conocimiento | 6 |
| Umbral más alto | En el nivel 1, el umbral toma el `mg_max_automedicacion` MÁS ALTO en vez del más bajo | 27 |
| Intervalo sin contexto | La frecuencia se compara solo con el intervalo de la presentación, ignorando los de contexto | 9 |
| Sin salvaguarda | Se quitó la regla del sistema del nivel 4 (salvaguarda por síntoma) | 34 |
| ORIENTAR cuenta como conflicto | En N5-01, `SIN_CONFLICTO` cuenta también los hallazgos ORIENTAR, así que N5-01 no convive con N2-16 | 9 |
| SIN_CONFLICTO ignora la salvaguarda | En N5-01, `SIN_CONFLICTO` deja de mirar la salvaguarda por síntoma, así que orienta con un síntoma sin cubrir | 1 |
| Motor correcto | — | 0 |

Los seis mutantes se detectan, y cada uno en tantos casos como su efecto alcanza. Por ejemplo,
quitar la salvaguarda se nota en los 34 casos donde estaba activa. Los dos últimos cubren la
semántica de N5-01, que los cuatro primeros no tocaban. La prueba por pares discrimina entre un
motor correcto y uno con errores en cada parte: reglas de la base, cálculo del nivel 1, reglas del
sistema y la resolución del nivel 5.

Los mutantes están en `tests/integration/test_sensibilidad.py`. Se aplican con `monkeypatch`
sobre los constructos CLIPS en memoria, sin cambiar el código del repositorio, y cada uno
comprueba que su modificación se aplicó de verdad. Así, si el motor cambia, la prueba no pasa en
silencio con un mutante que ya no muta nada.
