"""Comunicación con el motor C++ **Engenie** mediante JSON.

El motor es un ejecutable (``Engenie/cmake-build-release/engenie``) que lee una
petición JSON por *stdin* y escribe la respuesta JSON por *stdout*. El progreso
llega por *stderr*, una línea por evento::

    PROGRESS <etapa>\\t<hechos>\\t<total>

Uso::

    from cntfung.circuitsim import ImpedanceSpectrum
    from cntfung.circuitsim.engine import EngenieClient

    data = ImpedanceSpectrum.from_pm6306_csv("docs/hongo_E4_impedancia.csv")
    result = EngenieClient().identify(data, fmin=100)
    print(result.report())
    circuit = result.best_circuit()        # EquivalentCircuit listo para el simulador

El formato completo de los mensajes está en ``Engenie/docs/PROTOCOLO_JSON.md``.
"""
from __future__ import annotations

import glob
import json
import math
import os
import shutil
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np

from .model import EquivalentCircuit
from .spectrum import ImpedanceSpectrum
from .units import eng

if os.environ.get("CNTFUNG_HOME"):          # paquete de Windows (lo fija CNTFUNG.exe / Simulador.exe)
    PROJECT_ROOT = Path(os.environ["CNTFUNG_HOME"]).resolve()
else:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENGINE_DIR = PROJECT_ROOT / "Engenie"
BUILD_DIRS = ["cmake-build-release", "cmake-build-debug", "build"]
PROTOCOL_VERSION = 1
# En Windows, evita que el motor abra una ventana de consola.
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

ProgressCallback = Callable[[str, int, int], None]
LogCallback = Callable[[str], None]


class EngenieError(RuntimeError):
    """Error del motor (no encontrado, no compila o devolvió status = error)."""


# --------------------------------------------------------------------------- #
#  Resultado
# --------------------------------------------------------------------------- #
@dataclass
class RankedModel:
    """Un circuito candidato evaluado por el motor."""

    rank: int
    expression: str
    parameters: dict
    n_params: int
    aic: float
    bic: float
    delta: float
    reduced_chi2: float
    identifiable: bool
    errors: dict
    warnings: list[str] = field(default_factory=list)

    @classmethod
    def from_json(cls, d: dict) -> "RankedModel":
        return cls(d.get("rank", 0), d["expression"], d["parameters"], d["n_params"],
                   _num(d.get("aic")), _num(d.get("bic")), _num(d.get("delta", 0.0)),
                   _num(d.get("reduced_chi2")), bool(d.get("identifiable", True)),
                   d.get("errors", {}), list(d.get("warnings", [])))

    def circuit(self, name: str = "", description: str = "") -> EquivalentCircuit:
        """Convierte el modelo en un :class:`EquivalentCircuit` del simulador."""
        c = EquivalentCircuit(self.expression, name=name or f"Engenie: {self.expression}",
                              description=description)
        for pname, spec in self.parameters.items():
            try:
                p = c.parameter(pname)
            except KeyError:
                continue
            p.value = float(spec["value"])
            p.stderr = _num(spec.get("stderr"))
            p.fixed = bool(spec.get("fixed", False))
        return c


@dataclass
class EngineResult:
    """Respuesta de la tarea ``identify`` (o ``fit``)."""

    raw: dict

    @property
    def best(self) -> RankedModel:
        return RankedModel.from_json(self.raw["best"])

    @property
    def ranking(self) -> list[RankedModel]:
        return [RankedModel.from_json(r) for r in self.raw.get("ranking", [])]

    @property
    def kk(self) -> dict | None:
        return self.raw.get("kk")

    @property
    def interpretation(self) -> dict:
        return self.raw.get("best", {}).get("interpretation", {})

    @property
    def elapsed_ms(self) -> float:
        return float(self.raw.get("elapsed_ms", 0.0))

    def best_circuit(self) -> EquivalentCircuit:
        roles = self.interpretation.get("roles", [])
        desc = " · ".join(f"{r['element']}: {r['role']}" for r in roles)
        return self.best.circuit(description=desc)

    def report(self) -> str:
        """Informe en texto plano (para la GUI y la consola)."""
        b = self.best
        L = [f"MOTOR ENGENIE {self.raw.get('version', '')}  ·  {self.elapsed_ms / 1000:.2f} s  ·  "
             f"{self.raw.get('evaluated', 0)} circuitos evaluados",
             ""]
        kk = self.kk
        if kk:
            estado = "VÁLIDOS" if kk.get("valid") else "SOSPECHOSOS"
            L.append(f"Kramers-Kronig: datos {estado} (residuo RMS {kk['rms_pct']:.3f} %, "
                     f"máx {kk['max_pct']:.2f} %)")
            if kk.get("suspect_frequencies"):
                L.append("  puntos sospechosos: " + ", ".join(eng(f, "Hz", 3) for f in kk["suspect_frequencies"]))
            L.append("")
        L.append(f"Circuito equivalente: {b.expression}   (puesto {self.raw.get('best_rank', 1)} "
                 f"por {self.raw.get('criterion', 'aic').upper()})")
        L.append(f"χ²/gl = {b.reduced_chi2:.3e}   AIC = {b.aic:.1f}   BIC = {b.bic:.1f}")
        for name, spec in b.parameters.items():
            v, s = float(spec["value"]), _num(spec.get("stderr"))
            unit = spec.get("unit", "")
            err = f"± {100 * s / abs(v):.2g} %" if math.isfinite(s) and v else ""
            L.append(f"  {name:8s} = {eng(v, unit):>14s}  {err}")
        e = b.errors
        if e:
            L.append(f"Error RMS: |Z| {e['modulus_pct']:.2f} %, fase {e['phase_deg']:.2f}°, "
                     f"Cp {e['cp_pct']:.2f} %, D {e['dissipation']:.4f}")
        for w in b.warnings:
            L.append(f"  ⚠ {w}")
        interp = self.interpretation
        if interp.get("roles"):
            L += ["", "Interpretación física:"]
            L += [f"  {r['element']}: {r['role']}" + (f" ({r['detail']})" if r.get("detail") else "")
                  for r in interp["roles"]]
        if interp.get("characteristic_frequencies"):
            L += ["", "Frecuencias características:"]
            L += [f"  {eng(f['frequency_hz'], 'Hz', 3):>10s}  {f['between']}: {f['meaning']}"
                  for f in interp["characteristic_frequencies"]]
        if interp.get("material"):
            L += ["", "Material:"] + [f"  {m}" for m in interp["material"]]
        for line in self.raw.get("log", []):
            if line.startswith("Parsimonia"):
                L += ["", line]
        return "\n".join(L)


def _num(v) -> float:
    return float("nan") if v is None else float(v)


# --------------------------------------------------------------------------- #
#  Cliente
# --------------------------------------------------------------------------- #
class EngenieClient:
    """Localiza, compila y ejecuta el motor; traduce Python <-> JSON."""

    def __init__(self, binary: str | Path | None = None, timeout: float = 900.0):
        self._binary = Path(binary) if binary else None
        self.timeout = timeout

    # -- localización -------------------------------------------------------
    @staticmethod
    def find_binary() -> Path | None:
        env = os.environ.get("ENGENIE_BIN")
        if env and Path(env).is_file():
            return Path(env)
        for name in ("engenie.exe", "engenie"):           # junto al ejecutable empaquetado
            p = PROJECT_ROOT / name
            if p.is_file() and os.access(p, os.X_OK):
                return p
        for d in BUILD_DIRS:
            for name in ("engenie", "engenie.exe"):
                p = ENGINE_DIR / d / name
                if p.is_file() and os.access(p, os.X_OK):
                    return p
        return None

    @staticmethod
    def find_cmake() -> tuple[str | None, str | None]:
        """(cmake, ninja). Prefiere el CMake/Ninja que trae CLion."""
        home = Path.home()
        patterns = [
            str(home / "Descargas" / "clion-*" / "bin"),
            str(home / "Downloads" / "clion-*" / "bin"),
            str(home / ".local" / "share" / "JetBrains" / "Toolbox" / "apps" / "*clion*" / "**" / "bin"),
            "/opt/clion*/bin",
            "/snap/clion/current/bin",
        ]
        for pat in patterns:
            for b in sorted(glob.glob(pat, recursive=True), reverse=True):
                cm = Path(b) / "cmake" / "linux" / "x64" / "bin" / "cmake"
                nj = Path(b) / "ninja" / "linux" / "x64" / "ninja"
                if cm.is_file():
                    return str(cm), (str(nj) if nj.is_file() else None)
        return shutil.which("cmake"), shutil.which("ninja")

    @property
    def binary(self) -> Path:
        if self._binary is None or not self._binary.is_file():
            self._binary = self.find_binary()
        if self._binary is None:
            raise EngenieError("No se encontró el ejecutable del motor. Compílelo con "
                               "EngenieClient().build() o desde CLion (Engenie/).")
        return self._binary

    def is_available(self) -> bool:
        try:
            return self.binary.is_file()
        except EngenieError:
            return False

    # -- compilación -------------------------------------------------------------
    def build(self, log: LogCallback | None = None, build_type: str = "Release") -> Path:
        """Configura y compila el motor con CMake (igual que el botón Build de CLion)."""
        cmake, ninja = self.find_cmake()
        if not cmake:
            raise EngenieError("No se encontró CMake (ni el de CLion ni uno del sistema).")
        bdir = ENGINE_DIR / ("cmake-build-release" if build_type == "Release" else "cmake-build-debug")
        cfg = [cmake, "-S", str(ENGINE_DIR), "-B", str(bdir), f"-DCMAKE_BUILD_TYPE={build_type}"]
        if ninja:
            cfg += ["-G", "Ninja", f"-DCMAKE_MAKE_PROGRAM={ninja}"]
        jobs = str(os.cpu_count() or 2)
        for cmd in (cfg, [cmake, "--build", str(bdir), "--target", "engenie", "-j", jobs]):
            if log:
                log("$ " + " ".join(cmd))
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in proc.stdout:
                if log:
                    log(line.rstrip())
            if proc.wait() != 0:
                raise EngenieError(f"Falló: {' '.join(cmd)}")
        self._binary = None
        return self.binary

    def ensure(self, auto_build: bool = True, log: LogCallback | None = None) -> Path:
        if self.is_available():
            return self.binary
        if not auto_build:
            raise EngenieError("El motor no está compilado.")
        return self.build(log)

    # -- ejecución --------------------------------------------------------------
    def run(self, request: dict, progress: ProgressCallback | None = None) -> dict:
        """Envía una petición y devuelve la respuesta (dict). Lanza EngenieError si falla."""
        payload = json.dumps(request, allow_nan=False, default=_json_default)
        proc = subprocess.Popen([str(self.binary), "--input", "-", "--output", "-"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", creationflags=_NO_WINDOW)
        err_lines: list[str] = []

        def read_stderr():
            for line in proc.stderr:
                if line.startswith("PROGRESS ") and progress:
                    try:
                        stage, done, total = line[9:].rstrip("\n").split("\t")
                        progress(stage, int(done), int(total))
                    except ValueError:
                        pass
                elif not line.startswith("PROGRESS "):
                    err_lines.append(line)

        t = threading.Thread(target=read_stderr, daemon=True)
        t.start()
        try:
            out, _ = proc.communicate(payload, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise EngenieError(f"El motor superó el tiempo límite ({self.timeout:.0f} s)")
        t.join(timeout=2)
        try:
            resp = json.loads(out)
        except json.JSONDecodeError:
            raise EngenieError("Respuesta no válida del motor:\n" + (out[:500] or "".join(err_lines)[:500]))
        if resp.get("status") != "ok":
            raise EngenieError(resp.get("error", "error desconocido del motor"))
        return resp

    # -- peticiones de alto nivel -------------------------------------------------
    @staticmethod
    def data_payload(spectrum: ImpedanceSpectrum) -> dict:
        return {
            "name": spectrum.name,
            "frequency": _finite_list(spectrum.frequency),
            "z_real": _finite_list(spectrum.z.real),
            "z_imag": _finite_list(spectrum.z.imag),
            "valid": [bool(v) for v in spectrum.mask],
        }

    @classmethod
    def identify_request(cls, spectrum: ImpedanceSpectrum, fmin: float = 0.0, fmax: float = math.inf,
                         geometry: dict | None = None, **options) -> dict:
        opts = {"fmin": fmin, "fmax": None if not math.isfinite(fmax) else fmax}
        opts.update(options)
        req = {"protocol": PROTOCOL_VERSION, "task": "identify",
               "data": cls.data_payload(spectrum), "options": opts}
        if geometry:
            req["geometry"] = geometry
        return req

    def identify(self, spectrum: ImpedanceSpectrum, fmin: float = 0.0, fmax: float = math.inf,
                 geometry: dict | None = None, progress: ProgressCallback | None = None,
                 **options) -> EngineResult:
        """Identifica el circuito equivalente (validación KK + búsqueda estructural).

        Opciones (ver PROTOCOLO_JSON.md): ``search_depth``, ``beam_width``,
        ``max_params``, ``criterion`` ("aic"/"bic"), ``weighting``, ``starts``,
        ``library`` (lista de expresiones), ``top``, ``mode`` ("full" o
        "classic": solo circuitos RLC)...
        """
        return EngineResult(self.run(self.identify_request(spectrum, fmin, fmax, geometry, **options), progress))

    def fit(self, spectrum: ImpedanceSpectrum, circuit: EquivalentCircuit, fmin: float = 0.0,
            fmax: float = math.inf, **options) -> EngineResult:
        req = {"protocol": PROTOCOL_VERSION, "task": "fit", "data": self.data_payload(spectrum),
               "circuit": {"expression": circuit.expression,
                           "parameters": {p.name: {"value": p.value, "fixed": p.fixed}
                                          for p in circuit.parameters}},
               "options": {"fmin": fmin, "fmax": None if not math.isfinite(fmax) else fmax, **options}}
        return EngineResult(self.run(req))

    def simulate(self, circuit: EquivalentCircuit, frequency) -> ImpedanceSpectrum:
        req = {"protocol": PROTOCOL_VERSION, "task": "simulate",
               "circuit": {"expression": circuit.expression, "parameters": circuit.values()},
               "frequency": list(map(float, frequency))}
        s = self.run(req)["spectrum"]
        return ImpedanceSpectrum(np.array(s["frequency"]),
                                 np.array(s["z_real"]) + 1j * np.array(s["z_imag"]), circuit.expression)

    def validate(self, spectrum: ImpedanceSpectrum, fmin: float = 0.0) -> dict:
        req = {"protocol": PROTOCOL_VERSION, "task": "validate", "data": self.data_payload(spectrum),
               "options": {"fmin": fmin}}
        return self.run(req)["kk"]

    def info(self) -> dict:
        return self.run({"task": "info"})


def _finite_list(a) -> list:
    """Lista JSON: NaN/Inf -> null (el motor los marca como inválidos)."""
    return [float(x) if math.isfinite(x) else None for x in np.asarray(a, dtype=float)]


def _json_default(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.bool_):
        return bool(o)
    raise TypeError(type(o))
