"""Vistas de gráfico: curva experimental frente a curva teórica.

Cada vista es una subclase de :class:`PlotView` (patrón *Strategy*): sabe qué
ejes crear y qué magnitudes dibujar. :class:`SpectrumPlotter` mantiene la
figura y delega el dibujo en la vista activa.
"""
from __future__ import annotations

import warnings
from abc import ABC, abstractmethod

import numpy as np
from matplotlib.figure import Figure
from matplotlib.ticker import EngFormatter

from .spectrum import QUANTITIES, ImpedanceSpectrum

EXP_STYLE = dict(ls="none", marker="o", ms=4.5, color="#1f6fb4", label="Experimental")
OUT_STYLE = dict(ls="none", marker="o", ms=4.5, mfc="none", color="#9a9a9a", label="Descartado")
MOD_STYLE = dict(ls="-", lw=2.0, color="#d1495b", label="Teórico (modelo)")


class PlotView(ABC):
    """Vista de gráfico. Las subclases implementan :meth:`draw`."""

    title: str = ""

    @abstractmethod
    def draw(self, fig: Figure, exp: ImpedanceSpectrum | None, mask: np.ndarray | None,
             model: ImpedanceSpectrum | None, model_at_exp: ImpedanceSpectrum | None,
             show_excluded: bool) -> None:
        ...

    # -- utilidades comunes --------------------------------------------------
    @staticmethod
    def _quantity(ax, q, exp, mask, model, show_excluded, logy=False):
        label, unit = QUANTITIES[q]
        if exp is not None:
            y = exp.get(q)
            ok = mask
            ax.plot(exp.frequency[ok], y[ok], **EXP_STYLE)
            if show_excluded and np.any(~ok):
                bad = ~ok & np.isfinite(y) & ((y > 0) if logy else True)
                ax.plot(exp.frequency[bad], y[bad], **OUT_STYLE)
        if model is not None:
            ax.plot(model.frequency, model.get(q), **MOD_STYLE)
        ax.set_xscale("log")
        if logy:
            ax.set_yscale("log")
        ax.set_xlabel("Frecuencia")
        ax.set_ylabel(f"{label}" + (f" ({unit})" if unit and unit != "°" else (" (°)" if unit else "")))
        ax.xaxis.set_major_formatter(EngFormatter(unit="Hz"))
        if unit and unit != "°":
            ax.yaxis.set_major_formatter(EngFormatter(unit=unit))
        ax.grid(True, which="both", alpha=0.25)

    @staticmethod
    def _limit_to_data(ax, exp, mask, q):
        """Evita que valores extremos del modelo aplasten la escala de los datos."""
        if exp is None or mask is None or not np.any(mask):
            return
        y = exp.get(q)[mask]
        y = y[np.isfinite(y)]
        if y.size:
            lo, hi = y.min(), y.max()
            pad = 0.15 * (hi - lo) if hi > lo else abs(hi) * 0.1 + 1e-30
            ax.set_ylim(lo - pad, hi + pad)


class GridView(PlotView):
    """Varias magnitudes frente a la frecuencia en una rejilla."""

    def __init__(self, title: str, quantities: list[tuple[str, bool]], ncols: int = 2):
        self.title = title
        self.quantities = quantities  # (magnitud, eje y logarítmico)
        self.ncols = ncols

    def draw(self, fig, exp, mask, model, model_at_exp, show_excluded):
        n = len(self.quantities)
        ncols = min(self.ncols, n)
        nrows = int(np.ceil(n / ncols))
        axes = fig.subplots(nrows, ncols, squeeze=False, sharex=True).ravel()
        for ax, (q, logy) in zip(axes, self.quantities):
            self._quantity(ax, q, exp, mask, model, show_excluded, logy)
            if not logy:
                self._limit_to_data(ax, exp, mask, q)
        for ax in axes[n:]:
            ax.set_visible(False)
        for ax in axes[: n - ncols]:
            ax.set_xlabel("")
        axes[0].legend(fontsize=8, loc="best")


class NyquistView(PlotView):
    """Diagrama de Nyquist: −Z'' frente a Z'."""

    title = "Nyquist (−Z'' vs Z')"

    def draw(self, fig, exp, mask, model, model_at_exp, show_excluded):
        ax = fig.subplots()
        if exp is not None:
            ax.plot(exp.real[mask], exp.imag[mask], **EXP_STYLE)
            if show_excluded and np.any(~mask):
                ax.plot(exp.real[~mask], exp.imag[~mask], **OUT_STYLE)
        if model is not None:
            ax.plot(model.real, model.imag, **MOD_STYLE)
        ax.set_xlabel("Z' (Ω)")
        ax.set_ylabel("−Z'' (Ω)")
        ax.xaxis.set_major_formatter(EngFormatter(unit="Ω"))
        ax.yaxis.set_major_formatter(EngFormatter(unit="Ω"))
        ax.set_aspect("equal", adjustable="datalim")
        ax.grid(True, alpha=0.25)
        ax.legend(fontsize=8)


class ResidualView(PlotView):
    """Residuos relativos (Z_modelo − Z_medida)/|Z_medida| en parte real e imaginaria."""

    title = "Residuos del ajuste"

    def draw(self, fig, exp, mask, model, model_at_exp, show_excluded):
        ax = fig.subplots()
        if exp is not None and model_at_exp is not None:
            r = (model_at_exp.z - exp.z) / np.abs(exp.z) * 100
            f = exp.frequency
            ax.plot(f[mask], r.real[mask], "o-", ms=4, color="#1f6fb4", label="Re (Z' %)")
            ax.plot(f[mask], r.imag[mask], "s-", ms=4, color="#d1495b", label="Im (Z'' %)")
            ax.axhline(0, color="k", lw=0.8)
            ax.legend(fontsize=8)
        else:
            ax.text(0.5, 0.5, "Cargue datos experimentales para ver los residuos",
                    ha="center", va="center", transform=ax.transAxes, color="gray")
        ax.set_xscale("log")
        ax.set_xlabel("Frecuencia")
        ax.set_ylabel("Residuo relativo (%)")
        ax.xaxis.set_major_formatter(EngFormatter(unit="Hz"))
        ax.grid(True, which="both", alpha=0.25)


#: vistas disponibles, en el orden del menú
VIEWS: dict[str, PlotView] = {v.title: v for v in [
    GridView("Resumen: Cp, Rp, |Z| y fase",
             [("cp", False), ("rp", True), ("modulus", True), ("phase", False)]),
    GridView("Capacidad Cp y disipación D", [("cp", False), ("dissipation", False)], ncols=1),
    GridView("Resistencia Rp", [("rp", True)], ncols=1),
    GridView("Bode: |Z| y fase", [("modulus", True), ("phase", False)], ncols=1),
    GridView("Serie: Cs y Rs", [("cs", False), ("rs", True)], ncols=1),
    NyquistView(),
    ResidualView(),
]}


class SpectrumPlotter:
    """Dibuja en una ``Figure`` la vista elegida con los datos y el modelo."""

    def __init__(self, figure: Figure):
        self.figure = figure
        self.figure.set_layout_engine("constrained")
        self.view: PlotView = next(iter(VIEWS.values()))

    def set_view(self, title: str) -> None:
        self.view = VIEWS[title]

    def draw(self, exp: ImpedanceSpectrum | None, mask: np.ndarray | None,
             model: ImpedanceSpectrum | None, model_at_exp: ImpedanceSpectrum | None = None,
             show_excluded: bool = True, title: str = "") -> None:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)   # ejes log compartidos al limpiar
            self.figure.clear()
        if exp is not None and mask is None:
            mask = exp.mask
        self.view.draw(self.figure, exp, mask, model, model_at_exp, show_excluded)
        if title:
            self.figure.suptitle(title, fontsize=10)
