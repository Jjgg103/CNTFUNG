"""Análisis de espectros de fluorescencia de rayos X (XRF) del Amptek DP5.

Herramienta complementaria de CNTFUNG para los espectros ``.mca`` que guarda el
software DPPMCA de Amptek (procesador digital DP5). Incluye:

* :class:`MCASpectrum`: lectura del archivo (cuentas, tiempos vivo/real,
  configuración del DP5 y estado del equipo).
* :class:`EnergyCalibration`: calibración lineal canal → energía, ya sea con
  patrones conocidos o *autocalibrada* con las líneas K de elementos esperados.
* :func:`snip_background`: fondo continuo por el algoritmo SNIP
  (Ryan et al., 1988), habitual en XRF.
* :class:`XRFPeakFitter`: ajuste del espectro como suma de gaussianas en las
  energías tabuladas (Kα + Kβ por elemento, con cociente Kβ/Kα fijo y
  resolución FWHM(E) = sqrt(a² + b·E)) sobre el fondo SNIP. Devuelve el área
  neta de cada elemento, su incertidumbre de Poisson y las cuentas por
  segundo de tiempo vivo.

Ejemplo::

    from cntfung.xrf import MCASpectrum, EnergyCalibration, XRFPeakFitter
    s = MCASpectrum.from_file("Hongos/Fluorescencia/hongo_muestra_E4.mca")
    cal = EnergyCalibration(gain=0.013, offset=0.0)
    res = XRFPeakFitter(s, cal, ["P", "S", "Cl", "Ar", "K", "Ca", "Fe"]).fit()
    print(res.report())

Autor: Juan José García Gil, con la asistencia de Claude (Anthropic).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares, nnls

# --------------------------------------------------------------------------- #
#  Energías de emisión (keV). Kα1 y Kβ1 (Bearden, 1967; Deslattes et al., 2003)
# --------------------------------------------------------------------------- #
K_LINES: dict[str, tuple[float, float]] = {
    "Na": (1.041, 1.071), "Mg": (1.254, 1.302), "Al": (1.487, 1.557), "Si": (1.740, 1.836),
    "P": (2.013, 2.139), "S": (2.308, 2.464), "Cl": (2.622, 2.816), "Ar": (2.957, 3.190),
    "K": (3.314, 3.590), "Ca": (3.692, 4.013), "Ti": (4.511, 4.932), "V": (4.952, 5.427),
    "Cr": (5.415, 5.947), "Mn": (5.899, 6.490), "Fe": (6.404, 7.058), "Co": (6.930, 7.649),
    "Ni": (7.478, 8.265), "Cu": (8.048, 8.905), "Zn": (8.639, 9.572), "As": (10.544, 11.726),
    "Se": (11.222, 12.496), "Br": (11.924, 13.291), "Rb": (13.395, 14.961), "Sr": (14.165, 15.835),
    "Zr": (15.775, 17.668), "Mo": (17.479, 19.608), "Rh": (20.216, 22.724), "Ag": (22.163, 24.942),
}
#: cociente aproximado de intensidades Kβ/Kα (Scofield, 1974), creciente con Z
KB_KA_RATIO: dict[str, float] = {
    "Na": 0.01, "Mg": 0.02, "Al": 0.03, "Si": 0.03, "P": 0.04, "S": 0.06, "Cl": 0.08, "Ar": 0.10,
    "K": 0.11, "Ca": 0.13, "Ti": 0.135, "V": 0.135, "Cr": 0.135, "Mn": 0.136, "Fe": 0.136,
    "Co": 0.137, "Ni": 0.137, "Cu": 0.137, "Zn": 0.14, "As": 0.15, "Se": 0.16, "Br": 0.17,
    "Rb": 0.18, "Sr": 0.18, "Zr": 0.19, "Mo": 0.20, "Rh": 0.21, "Ag": 0.21,
}


#: líneas L (keV, intensidad relativa a Lα) de elementos pesados que suelen
#: aparecer por blindajes y colimadores (Pb) en equipos de XRF
L_LINES: dict[str, list[tuple[float, float]]] = {
    "Pb": [(10.551, 1.0), (12.614, 0.85), (14.764, 0.12)],
    "W": [(8.398, 1.0), (9.672, 0.75), (11.286, 0.1)],
    "Au": [(9.713, 1.0), (11.443, 0.8), (13.381, 0.1)],
}


def line_set(element: str) -> list[tuple[float, float]]:
    """Líneas (energía keV, intensidad relativa) de un elemento.

    ``"Fe"`` → Kα y Kβ; ``"Pb-L"`` → líneas L. Las intensidades se normalizan
    para que el área del elemento sea la suma de todas sus líneas.
    """
    if element.endswith("-L"):
        return list(L_LINES[element[:-2]])
    ka, kb = K_LINES[element]
    return [(ka, 1.0), (kb, KB_KA_RATIO.get(element, 0.13))]


def principal_energy(element: str) -> float:
    return line_set(element)[0][0]


# coeficiente másico de atenuación del Si (cm²/g, NIST XCOM) para el cálculo
# de los picos de escape del detector; entre nodos se interpola en log-log
_SI_MU_E = np.array([1.84, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 15.0, 20.0])
_SI_MU = np.array([3192., 2777., 1600., 978.4, 452.9, 245.0, 147.0, 64.68, 33.89, 10.34, 4.464])
SI_KA = 1.740          # keV, energía que se lleva el fotón Si Kα que escapa
SI_OMEGA_K = 0.047     # rendimiento de fluorescencia K del Si
SI_JUMP = 10.4         # cociente de salto del borde K del Si
SI_MU_KA = 330.0       # cm²/g, atenuación del Si para su propia Kα (bajo el borde)


def si_escape_fraction(energy_kev: float) -> float:
    """Fracción de escape Si Kα de un detector de Si (Reed y Ware, 1972).

    η = ½ ω_K (1 − 1/r) [1 − (μ_K/μ_I) ln(1 + μ_I/μ_K)], válida para
    incidencia normal y detector grueso. Cero por debajo del borde K (1.839 keV).
    """
    if energy_kev <= 1.839:
        return 0.0
    mu_i = float(np.exp(np.interp(np.log(energy_kev), np.log(_SI_MU_E), np.log(_SI_MU))))
    q = SI_MU_KA / mu_i
    return 0.5 * SI_OMEGA_K * (1 - 1 / SI_JUMP) * (1 - q * np.log(1 + 1 / q))


# --------------------------------------------------------------------------- #
#  Lectura del archivo .mca
# --------------------------------------------------------------------------- #
@dataclass
class MCASpectrum:
    """Espectro de un analizador multicanal Amptek (formato ``<<PMCA SPECTRUM>>``)."""

    counts: np.ndarray
    live_time: float
    real_time: float
    start_time: str = ""
    name: str = ""
    header: dict[str, str] = field(default_factory=dict)
    config: dict[str, str] = field(default_factory=dict)
    status: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_file(cls, path: str | Path, name: str | None = None) -> "MCASpectrum":
        path = Path(path)
        lines = path.read_text(encoding="latin-1").splitlines()
        section, header, config, status, data = None, {}, {}, {}, []
        for raw in lines:
            line = raw.strip()
            if line.startswith("<<") and line.endswith(">>"):
                section = line.strip("<>")
                continue
            if section == "PMCA SPECTRUM" and " - " in line:
                k, v = line.split(" - ", 1)
                header[k.strip()] = v.strip()
            elif section == "DATA" and line:
                data.append(int(line))
            elif section == "DP5 CONFIGURATION" and "=" in line:
                k, v = line.split("=", 1)
                config[k.strip()] = v.split(";")[0].strip()
            elif section == "DPP STATUS" and ":" in line:
                k, v = line.split(":", 1)
                status[k.strip()] = v.strip()
        return cls(np.array(data, dtype=float), float(header.get("LIVE_TIME", "nan")),
                   float(header.get("REAL_TIME", "nan")), header.get("START_TIME", ""),
                   name or path.stem, header, config, status)

    @property
    def channels(self) -> np.ndarray:
        return np.arange(len(self.counts), dtype=float)

    @property
    def total_counts(self) -> float:
        return float(self.counts.sum())

    @property
    def dead_time_fraction(self) -> float:
        return 1.0 - self.live_time / self.real_time if self.real_time > 0 else float("nan")

    @property
    def count_rate(self) -> float:
        """Tasa total de entrada en cuentas por segundo de tiempo vivo."""
        return self.total_counts / self.live_time


# --------------------------------------------------------------------------- #
#  Calibración en energía
# --------------------------------------------------------------------------- #
@dataclass
class EnergyCalibration:
    """E(keV) = gain · canal + offset."""

    gain: float
    offset: float = 0.0
    gain_err: float = float("nan")
    offset_err: float = float("nan")

    def energy(self, channel):
        return self.gain * np.asarray(channel, dtype=float) + self.offset

    def channel(self, energy):
        return (np.asarray(energy, dtype=float) - self.offset) / self.gain

    @classmethod
    def from_pairs(cls, channels, energies) -> "EnergyCalibration":
        """Recta de mínimos cuadrados canal → energía con sus incertidumbres."""
        x, y = np.asarray(channels, float), np.asarray(energies, float)
        A = np.vstack([x, np.ones_like(x)]).T
        coef, res, *_ = np.linalg.lstsq(A, y, rcond=None)
        dof = max(len(x) - 2, 1)
        s2 = float(np.sum((A @ coef - y) ** 2)) / dof
        cov = s2 * np.linalg.inv(A.T @ A)
        return cls(float(coef[0]), float(coef[1]), float(np.sqrt(cov[0, 0])), float(np.sqrt(cov[1, 1])))

    @classmethod
    def auto(cls, spectrum: "MCASpectrum", anchors: dict[str, float], window: float = 12.0,
             line: str = "Ka") -> "EnergyCalibration":
        """Autocalibración: ``anchors`` = {elemento: canal aproximado del pico Kα}.

        Ajusta una gaussiana local alrededor de cada canal aproximado para hallar
        el centroide y luego hace la recta canal → energía tabulada.
        """
        chans, ens = [], []
        for el, ch0 in anchors.items():
            chans.append(gaussian_centroid(spectrum.counts, ch0, window))
            ens.append(K_LINES[el][0 if line == "Ka" else 1])
        return cls.from_pairs(chans, ens)


def gaussian_centroid(counts: np.ndarray, ch0: float, window: float = 12.0) -> float:
    """Centroide de un pico (gaussiana + fondo lineal) cerca del canal ``ch0``."""
    lo, hi = int(max(ch0 - window, 0)), int(min(ch0 + window + 1, len(counts)))
    x, y = np.arange(lo, hi, dtype=float), counts[lo:hi]

    def r(p):
        a, m, s, c0, c1 = p
        return a * np.exp(-0.5 * ((x - m) / s) ** 2) + c0 + c1 * (x - ch0) - y

    p0 = [max(y.max() - y.min(), 1.0), ch0, 4.0, y.min(), 0.0]
    sol = least_squares(r, p0, bounds=([0, lo, 0.5, -np.inf, -np.inf], [np.inf, hi, 30, np.inf, np.inf]))
    return float(sol.x[1])


# --------------------------------------------------------------------------- #
#  Fondo continuo
# --------------------------------------------------------------------------- #
def snip_background(counts: np.ndarray, iterations: int = 24, smooth: int = 3) -> np.ndarray:
    """Fondo por SNIP (*Statistics-sensitive Non-linear Iterative Peak-clipping*).

    Opera sobre v = log(log(sqrt(y+1)+1)+1) (transformación LLS) para que el
    recorte sea casi independiente de la intensidad. ``iterations`` ≈ 1–2 ×
    FWHM de los picos en canales.
    """
    y = np.asarray(counts, float)
    if smooth > 1:
        y = np.convolve(y, np.ones(smooth) / smooth, mode="same")
    v = np.log(np.log(np.sqrt(y + 1) + 1) + 1)
    n = len(v)
    for p in range(1, iterations + 1):
        a = v.copy()
        a[p:n - p] = np.minimum(v[p:n - p], 0.5 * (v[:n - 2 * p] + v[2 * p:]))
        v = a
    return (np.exp(np.exp(v) - 1) - 1) ** 2 - 1


# --------------------------------------------------------------------------- #
#  Dispersión de la radiación primaria
# --------------------------------------------------------------------------- #
@dataclass
class ScatterResult:
    """Picos de dispersión coherente (Rayleigh) e incoherente (Compton)."""

    rayleigh_energy: float
    compton_energy: float
    rayleigh_area: float
    compton_area: float
    compton_fwhm: float

    @property
    def compton_to_rayleigh(self) -> float:
        return self.compton_area / self.rayleigh_area

    @property
    def scattering_angle_deg(self) -> float:
        """Ángulo de dispersión deducido del corrimiento Compton (m_e c² = 511 keV)."""
        e0, e1 = self.rayleigh_energy, self.compton_energy
        return float(np.degrees(np.arccos(1 - 511.0 * (1 / e1 - 1 / e0))))


def fit_scatter_peaks(spectrum: "MCASpectrum", cal: "EnergyCalibration", e_line: float,
                      window: tuple[float, float] = (-2.0, 1.0)) -> ScatterResult:
    """Ajusta Rayleigh (gaussiana estrecha en ``e_line``) + Compton (ancha) + fondo lineal."""
    e = cal.energy(spectrum.channels)
    sel = (e >= e_line + window[0]) & (e <= e_line + window[1])
    x, y = e[sel], spectrum.counts[sel]
    w = 1 / np.sqrt(np.maximum(y, 1))

    def g(x, a, m, s):
        return a * np.exp(-0.5 * ((x - m) / s) ** 2)

    def r(p):
        a1, m1, s1, a2, m2, s2, c0, c1 = p
        return (g(x, a1, m1, s1) + g(x, a2, m2, s2) + c0 + c1 * (x - e_line) - y) * w

    p0 = [y.max() * 0.3, e_line, 0.09, y.max(), e_line - 0.9, 0.25, y.min(), 0]
    lb = [0, e_line - 0.1, 0.05, 0, e_line - 1.6, 0.1, -np.inf, -np.inf]
    ub = [np.inf, e_line + 0.1, 0.2, np.inf, e_line - 0.3, 0.6, np.inf, np.inf]
    p = least_squares(r, p0, bounds=(lb, ub)).x
    step = cal.gain
    area = lambda a, s_: a * s_ * np.sqrt(2 * np.pi) / step   # noqa: E731  (cuentas)
    return ScatterResult(float(p[1]), float(p[4]), float(area(p[0], p[2])), float(area(p[3], p[5])),
                         float(2.3548 * p[5]))


# --------------------------------------------------------------------------- #
#  Ajuste de picos
# --------------------------------------------------------------------------- #
@dataclass
class XRFFitResult:
    spectrum: MCASpectrum
    calibration: EnergyCalibration
    elements: list[str]
    areas: dict[str, float]           # área neta Kα+Kβ (cuentas)
    area_errors: dict[str, float]     # 1σ (Poisson + fondo)
    fwhm_a: float                     # keV
    fwhm_b: float                     # keV
    roi: tuple[float, float]          # keV
    model: np.ndarray                 # modelo total en canales
    background: np.ndarray
    components: dict[str, np.ndarray]
    reduced_chi2: float

    def fwhm(self, energy_kev):
        return np.sqrt(self.fwhm_a ** 2 + self.fwhm_b * np.asarray(energy_kev))

    def rate(self, el: str) -> float:
        """Cuentas netas por segundo de tiempo vivo."""
        return self.areas[el] / self.spectrum.live_time

    def detected(self, el: str, k: float = 3.0) -> bool:
        """Criterio de detección: área > k·σ (k = 3 por defecto, límite de Currie)."""
        return self.areas[el] > k * self.area_errors[el]

    def report(self) -> str:
        s = self.spectrum
        L = [f"{s.name}: {s.total_counts:.0f} cuentas, t_vivo {s.live_time:.1f} s, "
             f"tiempo muerto {100 * s.dead_time_fraction:.1f} %",
             f"Calibración: E = {self.calibration.gain:.5f}·canal + {self.calibration.offset:+.3f} keV",
             f"FWHM(5.9 keV) = {1000 * self.fwhm(5.9):.0f} eV   χ²/gl = {self.reduced_chi2:.2f}"]
        for el in self.elements:
            flag = "" if self.detected(el) else "  (no detectado, < 3σ)"
            L.append(f"  {el:3s} {self.areas[el]:10.0f} ± {self.area_errors[el]:6.0f}   "
                     f"{self.rate(el):8.2f} cps{flag}")
        return "\n".join(L)


class XRFPeakFitter:
    """Ajuste de un espectro XRF con gaussianas en energías tabuladas.

    Parámetros no lineales (por mínimos cuadrados ponderados por Poisson):
    ganancia, desplazamiento (cerca de la calibración inicial), y la
    resolución (a, b). Las áreas por elemento se resuelven en cada paso por
    mínimos cuadrados no negativos (NNLS), lo que hace el ajuste robusto.
    """

    def __init__(self, spectrum: MCASpectrum, calibration: EnergyCalibration, elements: list[str],
                 roi: tuple[float, float] = (1.3, 10.0), snip_iterations: int = 24,
                 refine_calibration: bool = True, escape: bool = True):
        self.s, self.cal0, self.elements = spectrum, calibration, list(elements)
        self.escape = escape
        self.roi, self.refine = roi, refine_calibration
        self.background = snip_background(spectrum.counts, snip_iterations)
        ch = spectrum.channels
        e = calibration.energy(ch)
        self.sel = (e >= roi[0]) & (e <= roi[1])
        self.x = ch[self.sel]
        self.y = spectrum.counts[self.sel]
        self.bg = self.background[self.sel]
        self.w = 1.0 / np.sqrt(np.maximum(self.y, 1.0))

    def _basis(self, gain, offset, fa, fb, x=None):
        x = self.x if x is None else x
        e = gain * x + offset
        cols = []
        for el in self.elements:
            col = np.zeros_like(x)
            base = line_set(el)
            norm = sum(rel for _, rel in base)
            lines = list(base)
            if self.escape:   # picos de escape Si Kα (parte del área detectada del elemento)
                lines += [(en - SI_KA, rel * si_escape_fraction(en)) for en, rel in base]
            for en, rel in lines:
                if rel <= 0:
                    continue
                sig = np.sqrt(fa ** 2 + fb * max(en, 0.1)) / 2.3548        # keV
                # gaussiana normalizada por canal (área unitaria en cuentas)
                col += rel * gain / (np.sqrt(2 * np.pi) * sig) * np.exp(-0.5 * ((e - en) / sig) ** 2)
            cols.append(col / norm)
        return np.array(cols).T

    def _solve(self, p):
        gain, offset, fa, fb = p
        B = self._basis(gain, offset, fa, fb)
        a, _ = nnls(B * self.w[:, None], (self.y - self.bg) * self.w)
        return B, a

    def _res(self, p):
        B, a = self._solve(p)
        return (B @ a + self.bg - self.y) * self.w

    def fit(self) -> XRFFitResult:
        g0, o0 = self.cal0.gain, self.cal0.offset
        p0 = [g0, o0, 0.10, 0.0025]
        if self.refine:
            lb = [g0 * 0.97, o0 - 0.08, 0.03, 0.0]
            ub = [g0 * 1.03, o0 + 0.08, 0.40, 0.02]
            sol = least_squares(self._res, p0, bounds=(lb, ub), x_scale=[g0 * 0.01, 0.01, 0.01, 0.001])
            p = sol.x
        else:
            p = p0
        B, a = self._solve(p)
        dof = max(len(self.y) - len(a) - 4, 1)
        chi2 = float(np.sum(self._res(p) ** 2)) / dof
        # incertidumbre de las áreas: matriz de covarianza lineal ponderada
        Bw = B * self.w[:, None]
        try:
            cov = np.linalg.inv(Bw.T @ Bw) * max(chi2, 1.0)
            err = np.sqrt(np.clip(np.diag(cov), 0, None))
        except np.linalg.LinAlgError:
            err = np.full(len(a), np.nan)
        cal = EnergyCalibration(float(p[0]), float(p[1]), self.cal0.gain_err, self.cal0.offset_err)
        xfull = self.s.channels
        Bfull = self._basis(*p, x=xfull)
        comps = {el: Bfull[:, i] * a[i] for i, el in enumerate(self.elements)}
        model = self.background + Bfull @ a
        return XRFFitResult(self.s, cal, self.elements, dict(zip(self.elements, map(float, a))),
                            dict(zip(self.elements, map(float, err))), float(p[2]), float(p[3]),
                            self.roi, model, self.background, comps, chi2)
