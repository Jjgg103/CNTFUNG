"""Simulador y ajustador de circuitos equivalentes para espectros de impedancia.

Módulos:

* :mod:`.elements`  elementos (R, C, L, CPE, Warburg) y combinaciones serie/paralelo
* :mod:`.parser`    lectura de expresiones como ``Rs-p(Cinf,Rp,Q1)``
* :mod:`.model`     :class:`EquivalentCircuit` (parámetros, JSON, valores iniciales)
* :mod:`.spectrum`  :class:`ImpedanceSpectrum` (CSV del PM6306, Cp, Rp, D, ...)
* :mod:`.fitting`   :class:`CircuitFitter` (CNLS), :func:`compare_models`
* :mod:`.plotting`  vistas de gráfico experimental vs. teórico
* :mod:`.schematic` dibujo del esquema en un ``tk.Canvas``
* :mod:`.gui`       interfaz Tkinter (``python -m cntfung.circuitsim``)

Uso rápido::

    from cntfung.circuitsim import EquivalentCircuit, ImpedanceSpectrum, CircuitFitter
    data = ImpedanceSpectrum.from_pm6306_csv("docs/hongo_E4_impedancia.csv")
    circ = EquivalentCircuit("Rs-p(Cinf,Rp,Q1)")
    circ.guess_from(data, fmin=100)
    print(CircuitFitter(circ, data, fmin=100).fit().report())
"""
from .elements import (CPE, Capacitor, CircuitNode, Element, Inductor, Parallel, Parameter,
                       Resistor, Series, Warburg)
from .fitting import CircuitFitter, FitResult, compare_models
from .model import EquivalentCircuit
from .parser import CircuitParser, CircuitSyntaxError
from .spectrum import ImpedanceSpectrum

__all__ = ["CPE", "Capacitor", "CircuitNode", "Element", "Inductor", "Parallel", "Parameter",
           "Resistor", "Series", "Warburg", "CircuitFitter", "FitResult", "compare_models",
           "EquivalentCircuit", "CircuitParser", "CircuitSyntaxError", "ImpedanceSpectrum"]
