"""Lo que se instala en el despliegue: archivos de la interfaz y versiones fijadas.

En Render se ejecuta `pip install -r requirements.txt && pip install --no-deps .`. Un archivo que
no esté en `package-data` no llega al servidor, aunque en desarrollo todo funcione.
"""

import re
import tomllib
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
API = RAIZ / "src" / "api"
PROYECTO = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))


def _nombre(requisito: str) -> str:
    return re.split(r"[\[=<>;! ]", requisito, maxsplit=1)[0].lower().replace("_", "-")


def _requirements() -> dict[str, str]:
    """{paquete: versión} de requirements.txt; falla si alguna línea no fija la versión."""
    fijadas = {}
    for linea in (RAIZ / "requirements.txt").read_text(encoding="utf-8").splitlines():
        requisito = linea.split(";")[0].strip()
        if not requisito or requisito.startswith("#"):
            continue
        assert "==" in requisito, f"sin versión fija: {linea}"
        fijadas[_nombre(requisito)] = requisito.split("==")[1]
    return fijadas


def test_toda_la_interfaz_viaja_en_el_paquete() -> None:
    patrones = PROYECTO["tool"]["setuptools"]["package-data"]["api"]
    incluidos = {ruta for patron in patrones for ruta in API.glob(patron) if ruta.is_file()}
    necesarios = {
        ruta
        for carpeta in ("plantillas", "estaticos", "static")
        for ruta in (API / carpeta).rglob("*")
        if ruta.is_file()
    }

    assert sorted(str(r.relative_to(API)) for r in necesarios - incluidos) == []


def test_requirements_incluye_las_dependencias_directas_con_su_version() -> None:
    fijadas = _requirements()

    for requisito in PROYECTO["project"]["dependencies"]:
        assert "==" in requisito, f"pyproject.toml sin versión fija: {requisito}"
        assert fijadas.get(_nombre(requisito)) == requisito.split("==")[1], requisito


def test_requirements_coincide_con_las_versiones_probadas() -> None:
    """uv.lock es el entorno con el que corren las pruebas: Render debe instalar lo mismo."""
    bloqueadas = {
        paquete["name"]: paquete["version"]
        for paquete in tomllib.loads((RAIZ / "uv.lock").read_text(encoding="utf-8"))["package"]
        if "version" in paquete
    }

    distintas = {
        nombre: (version, bloqueadas.get(nombre))
        for nombre, version in _requirements().items()
        if bloqueadas.get(nombre) != version
    }
    assert distintas == {}
