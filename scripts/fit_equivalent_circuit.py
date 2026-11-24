#!/usr/bin/env python3
"""Ajuste de un circuito equivalente desde la consola (sin interfaz gráfica).

Ejemplos::

    # ajuste del circuito propuesto para el hongo E4
    python3 scripts/fit_equivalent_circuit.py docs/hongo_E4_impedancia.csv

    # comparar varios candidatos y guardar figura + circuito
    python3 scripts/fit_equivalent_circuit.py "Hongo E4 res.csv" --compare \\
        --plot data/ajuste.png --save data/circuito.json

    # otro circuito y otro rango
    python3 scripts/fit_equivalent_circuit.py data/OK.csv -c "p(C1,R1)" --fmin 200
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import matplotlib
import numpy as np

matplotlib.use("Agg")
from matplotlib.figure import Figure  # noqa: E402

from cntfung.circuitsim import CircuitFitter, EquivalentCircuit, ImpedanceSpectrum, compare_models  # noqa: E402
from cntfung.circuitsim.gui import CANDIDATES  # noqa: E402
from cntfung.circuitsim.plotting import VIEWS, SpectrumPlotter  # noqa: E402


class EquivalentCircuitReport:
    """Ajusta, compara y exporta resultados de un barrido."""

    def __init__(self, csv_path: str, expression: str, fmin: float, weighting: str):
        self.data = ImpedanceSpectrum.from_pm6306_csv(csv_path)
        self.expression, self.fmin, self.weighting = expression, fmin, weighting
        self.result = None

    def compare(self) -> None:
        print(f"Comparación de modelos ({self.data.name}, f ≥ {self.fmin:g} Hz)")
        print(f"{'circuito':24s} {'k':>2s} {'χ²/gl':>10s} {'AIC':>8s}  {'|Z|':>7s} {'fase':>6s} {'Cp':>7s}")
        for r in compare_models(self.data, CANDIDATES, self.fmin, self.weighting):
            e = r.errors
            print(f"{r.circuit.expression:24s} {r.n_params:2d} {r.reduced_chi2:10.3e} {r.aic:8.1f}  "
                  f"{e['|Z|']:>7s} {e['fase']:>6s} {e['Cp']:>7s}")
        print()

    def fit(self) -> None:
        circuit = EquivalentCircuit(self.expression)
        circuit.guess_from(self.data, self.fmin)
        self.result = CircuitFitter(circuit, self.data, self.fmin, weighting=self.weighting).fit()
        print(self.result.report())

    def plot(self, path: str, view: str) -> None:
        fig = Figure(figsize=(11, 7.5), dpi=120)
        c = self.result.circuit
        f = self.data.frequency
        model = ImpedanceSpectrum.from_circuit(c, np.logspace(np.log10(f.min()), np.log10(f.max()), 400))
        plotter = SpectrumPlotter(fig)
        plotter.set_view(view)
        plotter.draw(self.data, self.data.fit_mask(self.fmin), model,
                     ImpedanceSpectrum.from_circuit(c, self.data.frequency),
                     title=f"{c.expression} · {self.data.name}")
        fig.savefig(path)
        print(f"\nFigura guardada en {path}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", help="CSV de barrido exportado por CNTFUNG")
    ap.add_argument("-c", "--circuit", default="Rs-p(Cinf,Rp,Q1)", help="expresión del circuito")
    ap.add_argument("--fmin", type=float, default=100.0, help="frecuencia mínima del ajuste (Hz)")
    ap.add_argument("--weighting", default="modulus", choices=["modulus", "logpolar", "unit"])
    ap.add_argument("--compare", action="store_true", help="comparar los circuitos candidatos")
    ap.add_argument("--plot", help="guardar figura experimental vs. teórica (PNG/PDF/SVG)")
    ap.add_argument("--view", default=next(iter(VIEWS)), choices=list(VIEWS), help="vista de la figura")
    ap.add_argument("--save", help="guardar el circuito ajustado en JSON (se abre desde la GUI)")
    a = ap.parse_args()

    rep = EquivalentCircuitReport(a.csv, a.circuit, a.fmin, a.weighting)
    if a.compare:
        rep.compare()
    rep.fit()
    if a.plot:
        rep.plot(a.plot, a.view)
    if a.save:
        rep.result.circuit.save(a.save, {"data_file": str(Path(a.csv).resolve()), "fmin": a.fmin})
        print(f"Circuito guardado en {a.save}")


if __name__ == "__main__":
    main()
