/* Formulario de consulta en cuatro pasos: JavaScript mínimo, sin frameworks.
   Sin JavaScript el formulario sigue funcionando: el servidor valida y vuelve a mostrar el paso. */
(function () {
  "use strict";

  var formulario = document.querySelector(".formulario-paso");
  if (!formulario) return;

  /* Al llegar a un paso, el foco va a su encabezado; si el servidor devolvió errores, al
     primer campo con error. */
  function enfocarAlLlegar() {
    var conError = formulario.querySelector("[aria-invalid='true']");
    var destino = conError || document.getElementById("titulo-paso");
    if (destino) destino.focus();
  }

  enfocarAlLlegar();
})();
