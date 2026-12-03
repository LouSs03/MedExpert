"""Constructos CLIPS del motor de cinco niveles.

MAIN declara y exporta todas las plantillas; cada nivel es un defmodule que las importa y solo
contiene reglas. La pila de foco los ejecuta en orden: NIVEL-1 → NIVEL-2 → … → NIVEL-5.

Hechos de referencia (conocimiento leído de la base al arrancar):
    producto, presentacion, limite-dosis, contexto-condicion, indicacion
Hechos de la consulta:
    toma (una por medicamento declarado), condicion, sintoma, tratamiento, consulta (días)
Hechos que afirma el nivel 1 (abstracción y cálculo; no produce mensajes):
    medicamento, principio-activo, familia, contexto-activo, dosis-toma, dosis-diaria,
    conteo-principio-activo, conteo-familia, umbral, intervalo-aplicable,
    intervalo-exigido, frecuencia-menor-al-intervalo, sin-indicacion, verificacion-completa
Hechos que afirman las reglas de la base (niveles 2 a 5):
    hallazgo
Hechos que afirman las salvaguardas del sistema (nivel 4, reglas del sistema):
    sintoma-no-cubierto, medicamento-no-verificado
Hechos que afirma el nivel 5 (resolución y explicación):
    resolucion, orden-regla, nivel-etapa, subida
"""

MODULOS = ("NIVEL-1", "NIVEL-2", "NIVEL-3", "NIVEL-4", "NIVEL-5")

PLANTILLAS: tuple[str, ...] = (
    "(defmodule MAIN (export ?ALL))",
    # Conocimiento de referencia.
    "(deftemplate MAIN::producto (slot codigo) (slot principio-activo) (slot familia))",
    "(deftemplate MAIN::presentacion"
    " (slot id) (slot medicamento) (slot mg) (slot unidades) (slot intervalo-minimo))",
    "(deftemplate MAIN::limite-dosis (slot principio-activo) (slot contexto)"
    " (slot mg-max-automedicacion (default nil)) (slot intervalo-minimo (default nil)))",
    "(deftemplate MAIN::contexto-condicion (slot contexto) (slot condicion))",
    "(deftemplate MAIN::indicacion (slot medicamento) (slot sintoma))",
    # Consulta.
    "(deftemplate MAIN::toma (slot medicamento) (slot presentacion) (slot frecuencia))",
    "(deftemplate MAIN::condicion (slot codigo))",
    "(deftemplate MAIN::sintoma (slot codigo))",
    "(deftemplate MAIN::tratamiento (slot codigo))",
    "(deftemplate MAIN::consulta (slot dias))",
    # Nivel 1.
    "(deftemplate MAIN::medicamento (slot codigo))",
    "(deftemplate MAIN::principio-activo (slot codigo))",
    "(deftemplate MAIN::familia (slot codigo))",
    "(deftemplate MAIN::contexto-activo (slot contexto) (slot condicion))",
    "(deftemplate MAIN::dosis-toma (slot medicamento) (slot principio-activo) (slot familia)"
    " (slot mg-presentacion) (slot mg-por-toma) (slot tomas-al-dia) (slot mg-al-dia))",
    "(deftemplate MAIN::dosis-diaria (slot principio-activo) (slot mg))",
    "(deftemplate MAIN::conteo-principio-activo (slot codigo) (slot productos))",
    "(deftemplate MAIN::conteo-familia (slot codigo) (slot productos))",
    "(deftemplate MAIN::umbral (slot principio-activo) (slot mg) (multislot condiciones))",
    "(deftemplate MAIN::intervalo-aplicable (slot principio-activo) (slot horas))",
    "(deftemplate MAIN::intervalo-exigido (slot medicamento) (slot horas))",
    "(deftemplate MAIN::frecuencia-menor-al-intervalo (slot medicamento))",
    "(deftemplate MAIN::sin-indicacion (slot medicamento))",
    "(deftemplate MAIN::verificacion-completa)",
    # Niveles 2 a 5: cada regla de la base afirma un hallazgo con su código, nivel, especificidad
    # y mensajes (de regla_mensaje), y el sujeto al que se refiere (si lo tiene).
    "(deftemplate MAIN::hallazgo (slot regla-id) (slot codigo) (slot nivel-motor) (slot nivel)"
    " (slot especificidad) (multislot mensajes) (slot medicamento (default nil))"
    " (slot principio-activo (default nil)) (slot familia (default nil)))",
    # Nivel 5.
    "(deftemplate MAIN::resolucion (slot nivel) (slot sin-regla))",
    "(deftemplate MAIN::orden-regla (slot regla-id) (slot posicion))",
    "(deftemplate MAIN::nivel-etapa (slot nivel-motor) (slot nivel))",
    "(deftemplate MAIN::subida (slot nivel-motor) (slot desde) (slot hasta))",
    # Salvaguardas del sistema (nivel 4, reglas del sistema).
    "(deftemplate MAIN::sintoma-no-cubierto (slot sintoma))",
    "(deftemplate MAIN::medicamento-no-verificado (slot medicamento))",
)

DEFMODULOS: tuple[str, ...] = tuple(f"(defmodule {m} (import MAIN ?ALL))" for m in MODULOS)

# Dentro de NIVEL-1 la prioridad ordena las etapas: abstraer (30) → calcular por toma (20) →
# agregar y fijar umbrales (10) → comparar (0) → verificar el conocimiento (-10). Todos los
# hechos de la consulta existen antes de ejecutar, así que cada etapa ve completa la anterior.
REGLAS_NIVEL_1: tuple[str, ...] = (
    # Por cada medicamento declarado, su principio activo y su familia.
    """(defrule NIVEL-1::abstraer-medicamento
  (declare (salience 30))
  (toma (medicamento ?m))
  (producto (codigo ?m) (principio-activo ?pa) (familia ?f))
  =>
  (assert (medicamento (codigo ?m)) (principio-activo (codigo ?pa)) (familia (codigo ?f))))""",
    # Contextos de límite que activan las condiciones de la persona.
    """(defrule NIVEL-1::activar-contexto
  (declare (salience 30))
  (condicion (codigo ?c))
  (contexto-condicion (contexto ?ctx) (condicion ?c))
  =>
  (assert (contexto-activo (contexto ?ctx) (condicion ?c))))""",
    # Dosis por toma (mg por unidades) y tomas al día (24 / frecuencia).
    """(defrule NIVEL-1::calcular-dosis-toma
  (declare (salience 20))
  (toma (medicamento ?m) (presentacion ?p) (frecuencia ?h))
  (presentacion (id ?p) (medicamento ?m) (mg ?mg) (unidades ?u))
  (producto (codigo ?m) (principio-activo ?pa) (familia ?f))
  =>
  (bind ?por-toma (* ?mg ?u))
  (bind ?tomas (/ 24 ?h))
  (assert (dosis-toma (medicamento ?m) (principio-activo ?pa) (familia ?f)
                      (mg-presentacion ?mg) (mg-por-toma ?por-toma) (tomas-al-dia ?tomas)
                      (mg-al-dia (* ?por-toma ?tomas)))))""",
    # Dosis diaria y número de productos POR PRINCIPIO ACTIVO, no por producto: Paracetamol y
    # Panadol se suman en un solo hecho; así se detecta la duplicación sin una regla especial.
    """(defrule NIVEL-1::agregar-por-principio-activo
  (declare (salience 10))
  (principio-activo (codigo ?pa))
  =>
  (bind ?mg 0.0)
  (bind ?productos 0)
  (do-for-all-facts ((?d dosis-toma)) (eq ?d:principio-activo ?pa)
    (bind ?mg (+ ?mg ?d:mg-al-dia))
    (bind ?productos (+ ?productos 1)))
  (assert (dosis-diaria (principio-activo ?pa) (mg ?mg))
          (conteo-principio-activo (codigo ?pa) (productos ?productos))))""",
    """(defrule NIVEL-1::contar-por-familia
  (declare (salience 10))
  (familia (codigo ?f))
  =>
  (bind ?productos 0)
  (do-for-all-facts ((?d dosis-toma)) (eq ?d:familia ?f)
    (bind ?productos (+ ?productos 1)))
  (assert (conteo-familia (codigo ?f) (productos ?productos))))""",
    # Umbral aplicable: el mg_max_automedicacion MÁS BAJO entre la fila GENERAL y las de los
    # contextos activos. Intervalo aplicable: el más largo (más restrictivo) entre esas filas.
    # El umbral guarda además las condiciones declaradas que lo bajaron (las de los contextos que
    # dan ese mínimo); si la fila GENERAL también lo da, no lo bajó ninguna.
    """(defrule NIVEL-1::fijar-umbral-e-intervalo
  (declare (salience 10))
  (principio-activo (codigo ?pa))
  =>
  (bind ?umbral nil)
  (bind ?intervalo nil)
  (do-for-all-facts ((?l limite-dosis))
    (and (eq ?l:principio-activo ?pa)
         (or (eq ?l:contexto GENERAL)
             (any-factp ((?c contexto-activo)) (eq ?c:contexto ?l:contexto))))
    (if (and (neq ?l:mg-max-automedicacion nil)
             (or (eq ?umbral nil) (< ?l:mg-max-automedicacion ?umbral)))
     then (bind ?umbral ?l:mg-max-automedicacion))
    (if (and (neq ?l:intervalo-minimo nil)
             (or (eq ?intervalo nil) (> ?l:intervalo-minimo ?intervalo)))
     then (bind ?intervalo ?l:intervalo-minimo)))
  (if (neq ?umbral nil)
   then
    (bind ?condiciones (create$))
    (bind ?general FALSE)
    (do-for-all-facts ((?l limite-dosis))
      (and (eq ?l:principio-activo ?pa)
           (neq ?l:mg-max-automedicacion nil)
           (= ?l:mg-max-automedicacion ?umbral))
      (if (eq ?l:contexto GENERAL)
       then (bind ?general TRUE)
       else
        (do-for-all-facts ((?c contexto-activo)) (eq ?c:contexto ?l:contexto)
          (if (not (member$ ?c:condicion ?condiciones))
           then (bind ?condiciones (create$ ?condiciones ?c:condicion))))))
    (if ?general then (bind ?condiciones (create$)))
    (assert (umbral (principio-activo ?pa) (mg ?umbral) (condiciones ?condiciones))))
  (if (neq ?intervalo nil)
   then (assert (intervalo-aplicable (principio-activo ?pa) (horas ?intervalo)))))""",
    # Intervalo exigido: el MÁS LARGO entre el de la presentación y el aplicable por contexto
    # (p. ej. 8 h para paracetamol con daño hepático). Gana siempre el valor más restrictivo.
    # Corre después de fijar-umbral-e-intervalo (prioridad 10), que afirma el de contexto.
    """(defrule NIVEL-1::frecuencia-menor-al-intervalo
  (declare (salience 0))
  (toma (medicamento ?m) (presentacion ?p) (frecuencia ?h))
  (presentacion (id ?p) (medicamento ?m) (intervalo-minimo ?ip))
  (producto (codigo ?m) (principio-activo ?pa))
  =>
  (bind ?i ?ip)
  (do-for-all-facts ((?a intervalo-aplicable)) (eq ?a:principio-activo ?pa)
    (if (> ?a:horas ?i) then (bind ?i ?a:horas)))
  (assert (intervalo-exigido (medicamento ?m) (horas ?i)))
  (if (< ?h ?i) then (assert (frecuencia-menor-al-intervalo (medicamento ?m)))))""",
    # Sin indicación: hay síntomas marcados y ninguno está indicado para ese producto. Sin
    # síntomas no se afirma: la ausencia de síntomas no es falta de indicación.
    """(defrule NIVEL-1::sin-indicacion
  (toma (medicamento ?m))
  (exists (sintoma))
  (not (and (sintoma (codigo ?s)) (indicacion (medicamento ?m) (sintoma ?s))))
  =>
  (assert (sin-indicacion (medicamento ?m))))""",
    # Verificación completa (premisa VERIFICACION_COMPLETA): el conocimiento permitió verificar
    # lo declarado. Para TODOS los medicamentos, su principio activo tiene un umbral aplicable
    # (el nivel 3 pudo comparar la dosis) y su presentación tiene intervalo mínimo (N3-06 pudo
    # comparar la frecuencia). Corre al final (-10), cuando ya se afirmaron los umbrales.
    """(defrule NIVEL-1::verificacion-completa
  (declare (salience -10))
  (exists (toma))
  (forall (toma (medicamento ?m) (presentacion ?p))
          (producto (codigo ?m) (principio-activo ?pa))
          (umbral (principio-activo ?pa))
          (presentacion (id ?p) (medicamento ?m) (intervalo-minimo ?i&:(numberp ?i))))
  =>
  (assert (verificacion-completa)))""",
)

# Nivel 4, reglas del sistema (no de la base). Son salvaguardas de seguridad: no se da una
# respuesta tranquilizadora sobre algo que no se revisó. La de cobertura eleva a ADVERTIR; la de
# verificación, a DERIVAR (ver resolver-nivel).
REGLAS_SISTEMA_NIVEL_4: tuple[str, ...] = (
    # Cobertura POR SÍNTOMA (FR-020): un síntoma marcado que no está indicado para NINGUNO de los
    # medicamentos declarados no puede quedar en silencio. N4-04 solo mira si ningún síntoma está
    # indicado para un producto, y con «dolor de cabeza + calambres» callaría sobre los calambres.
    # El medicamento SÍ se verificó; que un síntoma quede sin atender es ADVERTIR.
    """(defrule NIVEL-4::salvaguarda-sintoma-no-cubierto
  (sintoma (codigo ?s))
  (exists (toma))
  (not (and (toma (medicamento ?m)) (indicacion (medicamento ?m) (sintoma ?s))))
  =>
  (assert (sintoma-no-cubierto (sintoma ?s))))""",
    # Verificación POR MEDICAMENTO: un medicamento declarado del que no se puede obtener un máximo
    # diario aplicable (su principio activo no tiene umbral) o el intervalo mínimo de su
    # presentación (no es un número) no se pudo revisar. El sistema no puede valorar su seguridad
    # en absoluto, así que es DERIVAR; nombrarlo da un Derivar con una razón concreta en lugar del
    # mensaje genérico de combinación no cubierta. Es el complemento exacto de verificacion-completa
    # (nivel 1): si alguno no se verifica, esa no se afirma, y aquí se nombra cuál.
    """(defrule NIVEL-4::salvaguarda-medicamento-no-verificado
  (toma (medicamento ?m) (presentacion ?p))
  (producto (codigo ?m) (principio-activo ?pa))
  (presentacion (id ?p) (intervalo-minimo ?i))
  (or (not (umbral (principio-activo ?pa)))
      (test (not (numberp ?i))))
  =>
  (assert (medicamento-no-verificado (medicamento ?m))))""",
)

# Nivel 5: recoge los hallazgos acumulados. Lo disparan todas las consultas (patrón consulta).
# Las reglas de la base del nivel 5 (p. ej. N5-01) corren antes, con prioridad 30 o 25 (ver
# traductor_premisas): resolver-nivel (20) ya cuenta sus hallazgos.
REGLAS_NIVEL_5: tuple[str, ...] = (
    """(deffunction NIVEL-5::severidad (?nivel)
  (if (eq ?nivel DERIVAR) then (return 3))
  (if (eq ?nivel ADVERTIR) then (return 2))
  (if (eq ?nivel ORIENTAR) then (return 1))
  (return 0))""",
    """(deffunction NIVEL-5::nivel-de (?severidad)
  (if (= ?severidad 3) then (return DERIVAR))
  (if (= ?severidad 2) then (return ADVERTIR))
  (if (= ?severidad 1) then (return ORIENTAR))
  (return nil))""",
    # Para sort: TRUE si ?a va DESPUÉS de ?b. Orden: nivel más severo, luego especificidad
    # mayor, luego código ascendente.
    """(deffunction NIVEL-5::va-despues (?a ?b)
  (bind ?sa (severidad (fact-slot-value ?a nivel)))
  (bind ?sb (severidad (fact-slot-value ?b nivel)))
  (if (neq ?sa ?sb) then (return (< ?sa ?sb)))
  (bind ?ea (fact-slot-value ?a especificidad))
  (bind ?eb (fact-slot-value ?b especificidad))
  (if (neq ?ea ?eb) then (return (< ?ea ?eb)))
  (return (> (str-compare (fact-slot-value ?a codigo) (fact-slot-value ?b codigo)) 0)))""",
    # El nivel final es el MÁS RESTRICTIVO de todos los hallazgos. Sin ninguno: DERIVAR, sin regla.
    """(defrule NIVEL-5::resolver-nivel
  (declare (salience 20))
  (consulta)
  =>
  (bind ?maximo 0)
  (do-for-all-facts ((?h hallazgo)) TRUE
    (bind ?maximo (max ?maximo (severidad ?h:nivel))))
  (bind ?no-verificado (any-factp ((?m medicamento-no-verificado)) TRUE))
  (if (and (= ?maximo 0) (not ?no-verificado))
   then (assert (resolucion (nivel DERIVAR) (sin-regla TRUE)))
   else
    ; Las salvaguardas del sistema elevan el nivel como mínimo (nunca lo bajan): la de cobertura
    ; por síntoma, a ADVERTIR; la de un medicamento sin verificar, a DERIVAR (no se puede valorar
    ; su seguridad). La de verificación, además, impide «sin regla»: da un Derivar con una razón
    ; concreta en lugar del mensaje genérico de combinación no cubierta.
    (if (any-factp ((?s sintoma-no-cubierto)) TRUE) then (bind ?maximo (max ?maximo 2)))
    (if ?no-verificado then (bind ?maximo (max ?maximo 3)))
    (assert (resolucion (nivel (nivel-de ?maximo)) (sin-regla FALSE)))))""",
    # Orden de presentación de las reglas (una posición por regla, aunque tenga varios sujetos).
    """(defrule NIVEL-5::ordenar-hallazgos
  (declare (salience 10))
  (consulta)
  =>
  (bind ?posicion 0)
  (progn$ (?h (sort va-despues (find-all-facts ((?x hallazgo)) TRUE)))
    (bind ?id (fact-slot-value ?h regla-id))
    (if (not (any-factp ((?o orden-regla)) (eq ?o:regla-id ?id)))
     then
      (bind ?posicion (+ ?posicion 1))
      (assert (orden-regla (regla-id ?id) (posicion ?posicion))))))""",
    # Explicación: nivel acumulado tras cada nivel del motor y dónde subió.
    """(defrule NIVEL-5::explicar-subidas
  (declare (salience 10))
  (consulta)
  =>
  (bind ?anterior 0)
  (loop-for-count (?k 2 5) do
    (bind ?maximo ?anterior)
    (do-for-all-facts ((?h hallazgo)) (= ?h:nivel-motor ?k)
      (bind ?maximo (max ?maximo (severidad ?h:nivel))))
    (if (and (= ?k 4) (any-factp ((?h hallazgo)) TRUE)
              (any-factp ((?s sintoma-no-cubierto)) TRUE))
     then (bind ?maximo (max ?maximo 2)))
    (if (and (= ?k 4) (any-factp ((?m medicamento-no-verificado)) TRUE))
     then (bind ?maximo (max ?maximo 3)))
    (assert (nivel-etapa (nivel-motor ?k) (nivel (nivel-de ?maximo))))
    (if (> ?maximo ?anterior)
     then (assert (subida (nivel-motor ?k) (desde (nivel-de ?anterior))
                          (hasta (nivel-de ?maximo)))))
    (bind ?anterior ?maximo)))""",
)
