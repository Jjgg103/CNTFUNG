"""Ajuste por mínimos cuadrados complejos (CNLS) de un circuito a un espectro.

Se minimiza la suma de residuos de la parte real **y** la imaginaria de Z a la
vez, con ``scipy.optimize.least_squares`` (método *trust region reflective*,
que admite límites). Las magnitudes que abarcan décadas (R, C, Q, L) se ajustan
en ``log10`` y los exponentes (n del CPE) de forma lineal en [0, 1].

Ponderaciones disponibles:

* ``"modulus"`` (defecto): rᵢ = (Z_modelo − Z_medida)/|Z_medida|. Cada punto
  pesa lo mismo aunque |Z| varíe 4 órdenes de magnitud.
* ``"logpolar"``: residuos en ln|Z| y en fase (rad). Muy parecido al anterior.
* ``"unit"``: residuos absolutos (dominan los puntos de |Z| grande).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import least_squares

from .model import EquivalentCircuit
from .spectrum import ImpedanceSpectrum

WEIGHTINGS = {"modulus": "Relativa a |Z|", "logpolar": "ln|Z| y fase", "unit": "Absoluta"}


@dataclass
class FitResult:
    """Resultado de un ajuste."""

    circuit: EquivalentCircuit
    success: bool
    message: str
    chi2: float                 # suma de residuos al cuadrado
    dof: int                    # grados de libertad
    n_points: int
    n_params: int
    stderr: dict[str, float] = field(default_factory=dict)
    errors: dict[str, float] = field(default_factory=dict)   # errores RMS por magnitud
    correlations: np.ndarray | None = None
    free_names: list[str] = field(default_factory=list)
    fmin: float = 0.0
    fmax: float = np.inf
    weighting: str = "modulus"

    @property
    def reduced_chi2(self) -> float:
        return self.chi2 / self.dof if self.dof > 0 else float("nan")

    @property
    def aic(self) -> float:
        """Criterio de información de Akaike (menor = mejor compromiso ajuste/nº de parámetros)."""
        n = 2 * self.n_points
        return n * np.log(self.chi2 / n) + 2 * self.n_params

    def report(self) -> str:
        """Resumen en texto plano."""
        from .units import eng
        lines = [f"Circuito: {self.circuit.expression}",
                 f"Ajuste: {'OK' if self.success else 'NO CONVERGIÓ'} ({self.message})",
                 f"Puntos: {self.n_points} (f ≥ {eng(self.fmin, 'Hz')}),  parámetros libres: {self.n_params}",
                 f"χ²/gl = {self.reduced_chi2:.3e}   AIC = {self.aic:.1f}",
                 ""]
        for p in self.circuit.parameters:
            err = self.stderr.get(p.name, np.nan)
            at_bound = (p.log_scale and np.isfinite(p.upper) and p.value >= 0.99 * p.upper) or \
                (not p.log_scale and (p.value <= p.lower + 1e-6 or p.value >= p.upper - 1e-6))
            if p.fixed:
                tag = "(fijo)"
            elif at_bound:
                tag = "(en el límite: no determinado por los datos)"
            elif np.isfinite(err) and p.value:
                tag = f"± {eng(err, p.unit)}  ({100 * err / abs(p.value):.2g} %)"
            else:
                tag = ""
            lines.append(f"  {p.name:8s} = {eng(p.value, p.unit):>14s}  {tag}")
        if self.errors:
            lines.append("")
            lines.append("Errores RMS modelo vs. medida:")
            for k, v in self.errors.items():
                lines.append(f"  {k:10s} {v}")
        return "\n".join(lines)


class CircuitFitter:
    """Ajusta los parámetros libres de un :class:`EquivalentCircuit` a un espectro."""

    def __init__(self, circuit: EquivalentCircuit, spectrum: ImpedanceSpectrum,
                 fmin: float = 0.0, fmax: float = np.inf, weighting: str = "modulus"):
        if weighting not in WEIGHTINGS:
            raise ValueError(f"Ponderación desconocida: {weighting}")
        self.circuit = circuit
        self.spectrum = spectrum
        self.fmin, self.fmax = fmin, fmax
        self.weighting = weighting
        self.mask = spectrum.fit_mask(fmin, fmax)
        self.free = [p for p in circuit.parameters if not p.fixed]
        if self.mask.sum() * 2 <= len(self.free):
            raise ValueError("Hay menos puntos válidos que parámetros libres")
        self._omega = spectrum.omega[self.mask]
        self._z = spectrum.z[self.mask]

    # -- transformación de parámetros ---------------------------------------
    def _to_x(self, values) -> np.ndarray:
        return np.array([np.log10(max(v, 1e-300)) if p.log_scale else v
                         for p, v in zip(self.free, values)])

    def _from_x(self, x) -> list[float]:
        return [10.0 ** float(np.clip(xi, -300, 300)) if p.log_scale else float(xi)
                for p, xi in zip(self.free, x)]

    def _bounds(self):
        lo, hi = [], []
        for p in self.free:
            if p.log_scale:
                lo.append(np.log10(p.lower) if p.lower > 0 else -np.inf)
                hi.append(np.log10(p.upper) if np.isfinite(p.upper) else np.inf)
            else:
                lo.append(p.lower)
                hi.append(p.upper)
        return np.array(lo), np.array(hi)

    def _apply(self, x) -> None:
        for p, v in zip(self.free, self._from_x(x)):
            p.value = v

    # -- residuos -------------------------------------------------------------
    def residuals(self, x: np.ndarray) -> np.ndarray:
        self._apply(x)
        z = self._z
        with np.errstate(all="ignore"):
            return self._weighted(self.circuit.impedance(self._omega), z)

    def _weighted(self, zm: np.ndarray, z: np.ndarray) -> np.ndarray:
        if self.weighting == "modulus":
            r = (zm - z) / np.abs(z)
            out = np.concatenate([r.real, r.imag])
        elif self.weighting == "logpolar":
            out = np.concatenate([np.log(np.abs(zm) / np.abs(z)),
                                  np.angle(zm / z)])
        else:
            r = (zm - z) / np.median(np.abs(z))
            out = np.concatenate([r.real, r.imag])
        return np.where(np.isfinite(out), out, 1e6)

    # -- ajuste -----------------------------------------------------------------
    def fit(self, starts: int = 12, seed: int = 0) -> FitResult:
        """Ejecuta el ajuste con varios puntos de partida y devuelve el mejor.

        El primer intento parte de los valores actuales del circuito; el resto
        los perturba al azar (±1 década en magnitudes logarítmicas, ±0.2 en
        exponentes) para no quedar atrapado en un mínimo local.
        """
        if not self.free:
            raise ValueError("Todos los parámetros están fijos")
        lo, hi = self._bounds()
        x0 = self._to_x([p.value for p in self.free])
        eps = 1e-6
        x0 = np.clip(x0, lo + eps, hi - eps)
        rng = np.random.default_rng(seed)
        log_mask = np.array([p.log_scale for p in self.free])

        best = None
        for k in range(max(1, starts)):
            if k == 0:
                xs = x0
            else:
                jitter = np.where(log_mask, rng.uniform(-1, 1, x0.size), rng.uniform(-0.2, 0.2, x0.size))
                xs = np.clip(x0 + jitter, lo + eps, hi - eps)
            try:
                sol = least_squares(self.residuals, xs, bounds=(lo, hi), method="trf",
                                    x_scale="jac", max_nfev=4000)
            except (ValueError, np.linalg.LinAlgError):
                continue
            if best is None or sol.cost < best.cost:
                best = sol
        if best is None:
            raise RuntimeError("El ajuste falló en todos los intentos")

        self._apply(best.x)
        return self._result(best)

    def _result(self, sol) -> FitResult:
        r = sol.fun
        chi2 = float(np.sum(r ** 2))
        n_pts = int(self.mask.sum())
        k = len(self.free)
        dof = 2 * n_pts - k
        stderr, corr = {}, None
        try:
            jac = sol.jac
            cov_x = np.linalg.pinv(jac.T @ jac) * (chi2 / max(dof, 1))
            sx = np.sqrt(np.clip(np.diag(cov_x), 0, None))
            with np.errstate(invalid="ignore", divide="ignore"):
                corr = cov_x / np.outer(sx, sx)
            for p, s in zip(self.free, sx):
                p.stderr = float(p.value * np.log(10) * s if p.log_scale else s)
                stderr[p.name] = p.stderr
        except np.linalg.LinAlgError:
            pass
        for p in self.circuit.parameters:
            if p.fixed:
                p.stderr = float("nan")
        return FitResult(self.circuit, bool(sol.success), sol.message, chi2, dof, n_pts, k,
                         stderr, self.error_summary(), corr, [p.name for p in self.free],
                         self.fmin, self.fmax, self.weighting)

    def error_summary(self) -> dict[str, str]:
        """Errores RMS del modelo frente a la medida en las magnitudes del PM6306."""
        exp = ImpedanceSpectrum(self.spectrum.frequency[self.mask], self._z)
        mod = ImpedanceSpectrum.from_circuit(self.circuit, exp.frequency)

        def rel(q):
            a, b = exp.get(q), mod.get(q)
            return 100 * np.sqrt(np.nanmean(((b - a) / a) ** 2))

        # Rp medida puede ser enorme o negativa cuando la pérdida está por debajo
        # de la resolución del equipo: se usa la mediana, que es robusta.
        rp_e, rp_m = exp.rp, mod.rp
        rp_med = 100 * np.nanmedian(np.abs((rp_m - rp_e) / rp_e))

        return {
            "|Z|": f"{rel('modulus'):.2f} %",
            "fase": f"{np.sqrt(np.mean((mod.phase - exp.phase) ** 2)):.2f}°",
            "Cp": f"{rel('cp'):.2f} %",
            "Rp": f"{rp_med:.2f} % (mediana)",
            "D": f"{np.sqrt(np.mean((mod.dissipation - exp.dissipation) ** 2)):.4f}",
        }


def compare_models(spectrum: ImpedanceSpectrum, expressions: list[str], fmin: float = 0.0,
                   weighting: str = "modulus") -> list[FitResult]:
    """Ajusta varios circuitos candidatos y los ordena por AIC (mejor primero)."""
    results = []
    for expr in expressions:
        c = EquivalentCircuit(expr)
        c.guess_from(spectrum, fmin)
        try:
            results.append(CircuitFitter(c, spectrum, fmin, weighting=weighting).fit())
        except (ValueError, RuntimeError):
            continue
    return sorted(results, key=lambda r: r.aic)
