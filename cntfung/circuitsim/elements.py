"""Elementos de circuito y su composición en serie / paralelo.

Un circuito equivalente es un **árbol**: las hojas son elementos
(:class:`Resistor`, :class:`Capacitor`, :class:`Inductor`, :class:`CPE`,
:class:`Warburg`) y los nodos internos son combinaciones :class:`Series` o
:class:`Parallel`. Todos heredan de :class:`CircuitNode` y saben calcular su
impedancia compleja ``Z(ω)`` (patrón *Composite*).

Ejemplo::

    >>> import numpy as np
    >>> c = Parallel([Capacitor("C1", 10e-12), Resistor("R1", 1e8)])
    >>> z = c.impedance(2 * np.pi * np.array([1e3]))
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar, Iterator

import numpy as np


@dataclass
class Parameter:
    """Parámetro numérico de un elemento.

    Atributos:
        name:   nombre completo, p. ej. ``"Q1.n"`` o ``"R1"``.
        value:  valor actual (unidades SI).
        unit:   unidad para mostrar (``"Ω"``, ``"F"``, ``"S·sⁿ"``...).
        fixed:  si es ``True`` el ajuste no lo modifica.
        lower, upper: límites admisibles para el ajuste.
        log_scale: si el ajuste trabaja con ``log10(value)`` (magnitudes que
            abarcan muchas décadas) o con el valor directo (exponentes).
    """

    name: str
    value: float
    unit: str = ""
    fixed: bool = False
    lower: float = 0.0
    upper: float = np.inf
    log_scale: bool = True
    stderr: float = float("nan")      # incertidumbre tras el ajuste

    def clip(self, value: float) -> float:
        lo = self.lower if not self.log_scale else max(self.lower, 1e-300)
        return float(min(max(value, lo), self.upper))


class CircuitNode(ABC):
    """Nodo abstracto del árbol del circuito."""

    @abstractmethod
    def impedance(self, omega: np.ndarray) -> np.ndarray:
        """Impedancia compleja Z(ω) en ohmios para un vector de ω (rad/s)."""

    @abstractmethod
    def parameters(self) -> list[Parameter]:
        """Lista (en orden estable) de todos los parámetros del subárbol."""

    @abstractmethod
    def to_string(self) -> str:
        """Expresión textual (ver :mod:`cntfung.circuitsim.parser`)."""

    def elements(self) -> Iterator["Element"]:
        """Recorre las hojas del subárbol en orden."""
        yield from ()

    def __str__(self) -> str:
        return self.to_string()


# --------------------------------------------------------------------------- #
#  Elementos (hojas)
# --------------------------------------------------------------------------- #
class Element(CircuitNode):
    """Elemento de dos terminales con uno o más parámetros.

    Cada subclase declara:

    * ``prefix``: letra con la que se escribe en la expresión (R, C, L, Q, W).
    * ``kind``: nombre legible.
    * ``_param_specs``: ``(sufijo, valor_defecto, unidad, lower, upper, log)``.
      El sufijo vacío ``""`` significa que el parámetro se llama igual que el
      elemento (``R1``); si no, ``Q1.Q`` / ``Q1.n``.
    """

    prefix: ClassVar[str] = "?"
    kind: ClassVar[str] = "elemento"
    _param_specs: ClassVar[tuple[tuple[str, float, str, float, float, bool], ...]] = ()
    registry: ClassVar[dict[str, type["Element"]]] = {}

    def __init_subclass__(cls, **kw):
        super().__init_subclass__(**kw)
        if cls.prefix != "?":
            Element.registry[cls.prefix] = cls

    def __init__(self, name: str, *values: float):
        if not name or name[0].upper() != self.prefix:
            raise ValueError(f"El nombre de un {self.kind} debe empezar por '{self.prefix}'")
        self.name = name
        self._params: list[Parameter] = []
        for i, (suffix, default, unit, lo, hi, log) in enumerate(self._param_specs):
            value = values[i] if i < len(values) else default
            pname = name if not suffix else f"{name}.{suffix}"
            self._params.append(Parameter(pname, float(value), unit, lower=lo, upper=hi, log_scale=log))

    # -- utilidades ---------------------------------------------------------
    def value(self, i: int = 0) -> float:
        return self._params[i].value

    def parameters(self) -> list[Parameter]:
        return list(self._params)

    def elements(self) -> Iterator["Element"]:
        yield self

    def to_string(self) -> str:
        return self.name

    def __repr__(self) -> str:
        vals = ", ".join(f"{p.name}={p.value:.4g}" for p in self._params)
        return f"{type(self).__name__}({vals})"


class Resistor(Element):
    """Resistencia ideal: Z = R."""

    prefix, kind = "R", "resistencia"
    #: límite superior 1 PΩ: por encima la resistencia no es medible con el PM6306
    _param_specs = (("", 1e3, "Ω", 0.0, 1e15, True),)

    def impedance(self, omega):
        return np.full(np.shape(omega), self.value(), dtype=complex)


class Capacitor(Element):
    """Capacitor ideal: Z = 1 / (jωC)."""

    prefix, kind = "C", "capacitor"
    _param_specs = (("", 1e-9, "F", 0.0, np.inf, True),)

    def impedance(self, omega):
        return 1.0 / (1j * np.asarray(omega) * self.value())


class Inductor(Element):
    """Inductor ideal: Z = jωL."""

    prefix, kind = "L", "inductor"
    _param_specs = (("", 1e-6, "H", 0.0, np.inf, True),)

    def impedance(self, omega):
        return 1j * np.asarray(omega) * self.value()


class CPE(Element):
    """Elemento de fase constante: Z = 1 / (Q·(jω)ⁿ), 0 < n ≤ 1.

    * n = 1 → capacitor ideal de valor Q.
    * n = 0 → resistencia 1/Q.
    * n = 0.5 → difusión tipo Warburg.

    Modela la dispersión dieléctrica de materiales heterogéneos (respuesta
    dieléctrica universal de Jonscher), en los que la capacidad crece y las
    pérdidas aumentan hacia bajas frecuencias.
    """

    prefix, kind = "Q", "CPE"
    _param_specs = (("Q", 1e-10, "S·sⁿ", 0.0, np.inf, True),
                    ("n", 0.8, "", 0.0, 1.0, False))

    def impedance(self, omega):
        q, n = self.value(0), self.value(1)
        return 1.0 / (q * (1j * np.asarray(omega)) ** n)


class Warburg(Element):
    """Impedancia de Warburg semi-infinita: Z = σ·(1 − j)/√ω."""

    prefix, kind = "W", "Warburg"
    _param_specs = (("", 1e5, "Ω·s^-½", 0.0, np.inf, True),)

    def impedance(self, omega):
        return self.value() * (1 - 1j) / np.sqrt(np.asarray(omega))


# --------------------------------------------------------------------------- #
#  Combinaciones (nodos internos)
# --------------------------------------------------------------------------- #
class Composite(CircuitNode):
    """Nodo con hijos. Subclases: :class:`Series` y :class:`Parallel`."""

    def __init__(self, children: list[CircuitNode]):
        if len(children) < 2:
            raise ValueError(f"{type(self).__name__} necesita al menos dos ramas")
        self.children = list(children)

    def parameters(self) -> list[Parameter]:
        return [p for c in self.children for p in c.parameters()]

    def elements(self) -> Iterator[Element]:
        for c in self.children:
            yield from c.elements()


class Series(Composite):
    """Elementos en serie: Z = Σ Zᵢ."""

    def impedance(self, omega):
        return sum(c.impedance(omega) for c in self.children)

    def to_string(self) -> str:
        return "-".join(c.to_string() for c in self.children)


class Parallel(Composite):
    """Elementos en paralelo: 1/Z = Σ 1/Zᵢ."""

    def impedance(self, omega):
        with np.errstate(divide="ignore", invalid="ignore"):
            y = sum(1.0 / c.impedance(omega) for c in self.children)
            return 1.0 / y

    def to_string(self) -> str:
        return "p(" + ",".join(c.to_string() for c in self.children) + ")"
