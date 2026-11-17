"""Análisis de barridos sobre un capacitor: I = 2π·f·C·V."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .sweep import SweepResult


def theoretical_current(freq, voltage, capacitance: float) -> np.ndarray:
    """Corriente de un capacitor ideal con tensión `voltage` en sus bornes."""
    return 2 * np.pi * np.asarray(freq) * capacitance * np.asarray(voltage)


@dataclass
class CapacitorFit:
    c_fit: float          # capacidad ajustada [F]
    c_nominal: float      # capacidad nominal [F]
    slope: float          # pendiente log(I/V) vs log(f)  (ideal 1)
    phase_mean: float     # fase media [°]  (ideal -90)
    max_rel_err: float    # error relativo máximo frente a la teoría nominal

    def passed(self, tolerance: float = 0.10) -> bool:
        return abs(self.c_fit / self.c_nominal - 1) < tolerance and abs(self.slope - 1) < 0.05

    def summary(self) -> str:
        return (f"C ajustada = {self.c_fit * 1e9:.4f} nF (nominal {self.c_nominal * 1e9:g} nF), "
                f"pendiente = {self.slope:.4f}, fase media = {self.phase_mean:.2f}°, "
                f"error máx = {self.max_rel_err * 100:.2f} %")


def fit_capacitor(result: SweepResult, c_nominal: float = 10e-9) -> CapacitorFit:
    f, v, i = result.column("frequency"), result.column("voltage"), result.column("current")
    ok = np.isfinite(f) & np.isfinite(v) & np.isfinite(i) & (i > 0) & (v > 0)
    if ok.sum() < 2:
        raise ValueError("Se necesitan al menos 2 puntos válidos")
    x = 2 * np.pi * f[ok] * v[ok]                          # I = C·(ωV)
    c_fit = float(np.sum(x * i[ok]) / np.sum(x * x))       # mínimos cuadrados
    rel = (i[ok] - x * c_nominal) / (x * c_nominal)
    slope = float(np.polyfit(np.log10(f[ok]), np.log10(i[ok] / v[ok]), 1)[0])
    return CapacitorFit(c_fit, c_nominal, slope,
                        float(np.nanmean(result.column("phase"))),
                        float(np.max(np.abs(rel))))
