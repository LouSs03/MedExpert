/* Formulario de consulta en cuatro pasos: JavaScript mínimo, sin frameworks.
   Sin JavaScript el formulario sigue funcionando: «Agregar» y «Quitar» son botones de envío, y el
   servidor valida y vuelve a mostrar el paso con los errores junto a cada campo. Los mensajes de
   error llegan del servidor (#datos-formulario): aquí no se escribe ningún texto propio. */
(function () {
  "use strict";

  var formulario = document.querySelector(".formulario-paso");
  if (!formulario) return;

  var datos = leerDatos();
  var mensajes = datos.mensajes || {};
  var ATRIBUTOS_NUMERADOS = ["id", "name", "for", "aria-describedby", "data-para"];
  var CAMPO_NUMERADO = /(medicamento|dosis|frecuencia)_\d+/g;

  function leerDatos() {
    var nodo = document.getElementById("datos-formulario");
    if (!nodo) return {};
    try {
      return JSON.parse(nodo.textContent);
    } catch (e) {
      return {};
    }
  }

  /* ── Errores junto al campo ─────────────────────────────────────────────── */

  function quitarDescrito(elemento, id) {
    var valor = (elemento.getAttribute("aria-describedby") || "")
      .split(/\s+/)
      .filter(function (t) { return t && t !== id; })
      .join(" ");
    if (valor) elemento.setAttribute("aria-describedby", valor);
    else elemento.removeAttribute("aria-describedby");
  }

  function quitarError(id) {
    var elemento = document.getElementById(id);
    var error = document.getElementById(id + "-error");
    if (error) error.parentNode.removeChild(error);
    if (!elemento) return;
    elemento.removeAttribute("aria-invalid");
    quitarDescrito(elemento, id + "-error");
    var contenedor = elemento.closest(".campo") || elemento;
    contenedor.classList.remove("campo-con-error", "grupo-con-error");
  }

  function limpiarErrores() {
    Array.prototype.forEach.call(formulario.querySelectorAll(".campo-error"), function (error) {
      quitarError(error.id.replace(/-error$/, ""));
    });
  }

  function crearError(id, mensaje, para) {
    var p = document.createElement("p");
    var oculto = document.createElement("span");
    p.className = "campo-error";
    p.id = id + "-error";
    p.setAttribute("data-para", para);
    oculto.className = "visualmente-oculto";
    oculto.textContent = "Error: ";
    p.appendChild(oculto);
    p.appendChild(document.createTextNode(mensaje));
    return p;
  }

  /* Un select recibe el error entre su etiqueta y el control; un grupo, tras su leyenda. */
  function marcarError(id, mensaje) {
    var elemento = document.getElementById(id);
    if (!elemento) return;
    quitarError(id);
    var descrito = (elemento.getAttribute("aria-describedby") || "") + " " + id + "-error";
    elemento.setAttribute("aria-describedby", descrito.trim());
    if (elemento.tagName === "FIELDSET") {
      var primera = elemento.querySelector("input[type=checkbox]");
      var leyenda = elemento.querySelector("legend");
      leyenda.parentNode.insertBefore(crearError(id, mensaje, primera.id), leyenda.nextSibling);
      elemento.classList.add("grupo-con-error");
    } else {
      elemento.setAttribute("aria-invalid", "true");
      elemento.parentNode.insertBefore(crearError(id, mensaje, id), elemento);
      elemento.closest(".campo").classList.add("campo-con-error");
    }
  }

  function enfocarPrimerError() {
    var error = formulario.querySelector(".campo-error");
    var control = error && document.getElementById(error.getAttribute("data-para"));
    if (control) control.focus();
    return Boolean(control);
  }

  /* ── Paso 1: tarjetas de medicamentos ──────────────────────────────────── */

  var contenedorTarjetas = formulario.querySelector("[data-tarjetas]");
  var plantilla = document.getElementById("plantilla-tarjeta");
  var botonAgregar = formulario.querySelector("[data-agregar]");
  var anuncio = formulario.querySelector("[data-anuncio]");

  function tarjetas() {
    return contenedorTarjetas ? contenedorTarjetas.querySelectorAll("[data-tarjeta]") : [];
  }

  function campo(tarjeta, nombre) {
    return tarjeta.querySelector("[data-campo=" + nombre + "]");
  }

  function anunciar(texto) {
    if (anuncio) anuncio.textContent = texto;
  }

  function reemplazarOpciones(select, vacia, opciones) {
    select.innerHTML = "";
    select.appendChild(new Option(vacia, ""));
    (opciones || []).forEach(function (par) {
      select.appendChild(new Option(par[1], par[0]));
    });
  }

  /* Dosis y frecuencia se habilitan al elegir el medicamento; la dosis, con las suyas. */
  function actualizarDosis(tarjeta) {
    var codigo = campo(tarjeta, "medicamento").value;
    var dosis = campo(tarjeta, "dosis");
    var frecuencia = campo(tarjeta, "frecuencia");
    var activa = Boolean(codigo);
    reemplazarOpciones(
      dosis,
      dosis.getAttribute(activa ? "data-vacia-activa" : "data-vacia-inactiva"),
      activa ? (datos.presentaciones || {})[codigo] : []
    );
    frecuencia.options[0].textContent = frecuencia.getAttribute(
      activa ? "data-vacia-activa" : "data-vacia-inactiva"
    );
    if (!activa) frecuencia.value = "";
    dosis.disabled = !activa;
    frecuencia.disabled = !activa;
    quitarError(dosis.id);
    quitarError(frecuencia.id);
  }

  function renumerar() {
    var lista = tarjetas();
    Array.prototype.forEach.call(lista, function (tarjeta, indice) {
      var n = indice + 1;
      Array.prototype.forEach.call(tarjeta.querySelectorAll("[data-numero]"), function (s) {
        s.textContent = String(n);
      });
      var quitar = tarjeta.querySelector("[data-quitar]");
      quitar.value = "quitar-" + n;
      quitar.hidden = n === 1;
      Array.prototype.forEach.call(tarjeta.querySelectorAll("*"), function (nodo) {
        ATRIBUTOS_NUMERADOS.forEach(function (atributo) {
          var valor = nodo.getAttribute(atributo);
          if (valor) nodo.setAttribute(atributo, valor.replace(CAMPO_NUMERADO, "$1_" + n));
        });
      });
    });
    if (botonAgregar) botonAgregar.hidden = lista.length >= (datos.maximo || Infinity);
  }

  function agregarTarjeta() {
    contenedorTarjetas.appendChild(plantilla.content.cloneNode(true));
    renumerar();
    var lista = tarjetas();
    var nueva = lista[lista.length - 1];
    anunciar("Se agregó el medicamento " + lista.length + ".");
    campo(nueva, "medicamento").focus();
  }

  function quitarTarjeta(tarjeta) {
    var anterior = tarjeta.previousElementSibling;
    var numero = Array.prototype.indexOf.call(tarjetas(), tarjeta) + 1;
    tarjeta.parentNode.removeChild(tarjeta);
    renumerar();
    anunciar("Se quitó el medicamento " + numero + ".");
    if (anterior) campo(anterior, "medicamento").focus();
  }

  function erroresPaso1() {
    var errores = [];
    var vistos = {};
    Array.prototype.forEach.call(tarjetas(), function (tarjeta) {
      var medicamento = campo(tarjeta, "medicamento");
      var codigo = medicamento.value;
      if (!codigo) {
        errores.push([medicamento.id, mensajes.medicamento]);
        return;
      }
      if (vistos[codigo]) {
        var nombre = (datos.nombres || {})[codigo] || codigo;
        errores.push([medicamento.id, mensajes.medicamento_repetido.replace("{nombre}", nombre)]);
      }
      vistos[codigo] = true;
      if (!campo(tarjeta, "dosis").value) errores.push([campo(tarjeta, "dosis").id, mensajes.dosis]);
      if (!campo(tarjeta, "frecuencia").value) {
        errores.push([campo(tarjeta, "frecuencia").id, mensajes.frecuencia]);
      }
    });
    var dias = document.getElementById("dias");
    if (dias && !dias.value) errores.push(["dias", mensajes.dias]);
    return errores;
  }

  /* ── Paso 2: grupos con casilla excluyente ─────────────────────────────── */

  function grupos() {
    return formulario.querySelectorAll("fieldset[data-grupo]");
  }

  function alCambiarCasilla(casilla) {
    var grupo = casilla.closest("fieldset[data-grupo]");
    if (!grupo || !casilla.checked) return;
    var esNinguna = casilla.hasAttribute("data-ninguna");
    Array.prototype.forEach.call(grupo.querySelectorAll("input[type=checkbox]"), function (otra) {
      if (otra !== casilla && otra.hasAttribute("data-ninguna") !== esNinguna) otra.checked = false;
    });
    quitarError(grupo.id);
  }

  function erroresPaso2() {
    var errores = [];
    Array.prototype.forEach.call(grupos(), function (grupo) {
      if (!grupo.querySelector("input[type=checkbox]:checked")) {
        errores.push([grupo.id, mensajes[grupo.getAttribute("data-grupo")]]);
      }
    });
    return errores;
  }

  /* ── Eventos ───────────────────────────────────────────────────────────── */

  formulario.addEventListener("change", function (evento) {
    var objetivo = evento.target;
    if (objetivo.matches("[data-campo=medicamento]")) {
      actualizarDosis(objetivo.closest("[data-tarjeta]"));
    }
    if (objetivo.matches("select") && objetivo.getAttribute("aria-invalid") === "true") {
      quitarError(objetivo.id);
    }
    if (objetivo.matches("input[type=checkbox]")) alCambiarCasilla(objetivo);
  });

  formulario.addEventListener("click", function (evento) {
    var boton = evento.target.closest("button");
    if (!boton || !contenedorTarjetas) return;
    if (boton.hasAttribute("data-agregar")) {
      evento.preventDefault();
      agregarTarjeta();
    } else if (boton.hasAttribute("data-quitar")) {
      evento.preventDefault();
      quitarTarjeta(boton.closest("[data-tarjeta]"));
    }
  });

  formulario.addEventListener("submit", function (evento) {
    var boton = evento.submitter;
    if (!boton || !boton.hasAttribute("data-principal")) return;
    var paso = formulario.getAttribute("data-paso");
    var errores = paso === "1" ? erroresPaso1() : paso === "2" ? erroresPaso2() : [];
    limpiarErrores();
    if (!errores.length) return;
    evento.preventDefault();
    errores.forEach(function (par) {
      marcarError(par[0], par[1]);
    });
    enfocarPrimerError();
  });

  /* Al llegar a un paso, el foco va a su encabezado; si el servidor devolvió errores, al
     primer campo con error. */
  if (!enfocarPrimerError()) {
    var titulo = document.getElementById("titulo-paso");
    if (titulo) titulo.focus();
  }
})();
