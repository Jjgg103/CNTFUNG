"""Circuito equivalente: expresión + árbol + parámetros + persistencia JSON."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .elements import (CPE, Capacitor, CircuitNode, Element, Inductor, Parallel, Parameter,
                       Resistor, Warburg)
from .parser import CircuitParser

PRESETS_DIR = Path(__file__).with_name("presets")


class EquivalentCircuit:
    """Circuito equivalente listo para simular y ajustar.

    Ejemplo::

        >>> c = EquivalentCircuit("Rs-p(Cinf,Rp,Q1)",
        ...                       {"Rs": 320, "Cinf": 14e-12, "Rp": 1.7e8,
        ...                        "Q1.Q": 1.8e-10, "Q1.n": 0.6})
        >>> z = c.impedance(2 * np.pi * np.logspace(2, 6, 50))
    """

    def __init__(self, expression: str, values: dict[str, float] | None = None,
                 name: str = "", description: str = ""):
        self.expression = expression.strip()
        self.root: CircuitNode = CircuitParser.parse(self.expression)
        self.name = name or self.expression
        self.description = description
        if values:
            self.set_values(values)

    # -- parámetros -----------------------------------------------------------
    @property
    def parameters(self) -> list[Parameter]:
        return self.root.parameters()

    def parameter(self, name: str) -> Parameter:
        for p in self.parameters:
            if p.name == name:
                return p
        raise KeyError(f"El circuito no tiene el parámetro '{name}'")

    def values(self) -> dict[str, float]:
        return {p.name: p.value for p in self.parameters}

    def set_values(self, values: dict[str, float], strict: bool = False) -> None:
        known = {p.name: p for p in self.parameters}
        for k, v in values.items():
            if k in known:
                known[k].value = float(v)
            elif strict:
                raise KeyError(f"Parámetro desconocido '{k}'")

    def elements(self) -> list[Element]:
        return list(self.root.elements())

    # -- cálculo ----------------------------------------------------------------
    def impedance(self, omega: np.ndarray) -> np.ndarray:
        return self.root.impedance(np.asarray(omega, dtype=float))

    def impedance_at(self, frequency: np.ndarray) -> np.ndarray:
        return self.impedance(2 * np.pi * np.asarray(frequency, dtype=float))

    # -- valores iniciales --------------------------------------------------------
    def guess_from(self, spectrum, fmin: float = 0.0) -> None:
        """Estimaciones iniciales razonables a partir de un espectro medido.

        Heurística sencilla (el ajuste refina después):
        C → Cp a la frecuencia más alta; R → |Z| máxima (fuga) o mínima (serie,
        según esté o no en paralelo con otros); L → 1 µH; Q → a partir de Cp a
        baja frecuencia con n = 0.7; W → |Z|·√ω a baja frecuencia.
        """
        m = spectrum.fit_mask(fmin)
        if not np.any(m):
            return
        f, cp, mod = spectrum.frequency[m], spectrum.cp[m], spectrum.modulus[m]
        w = 2 * np.pi * f
        top_parallel = self._top_level_parallel_names()
        for el in self.elements():
            ps = el.parameters()
            if isinstance(el, Capacitor):
                ps[0].value = float(abs(cp[-1]))
            elif isinstance(el, Resistor):
                ps[0].value = float(10 * mod.max() if el.name in top_parallel else 0.01 * mod.min())
            elif isinstance(el, Inductor):
                ps[0].value = 1e-6
            elif isinstance(el, CPE):
                n = 0.7
                ps[1].value = n
                extra = max(abs(cp[0]) - abs(cp[-1]), 0.1 * abs(cp[0]))
                ps[0].value = float(extra * w[0] ** (1 - n) / np.sin(n * np.pi / 2))
            elif isinstance(el, Warburg):
                ps[0].value = float(mod[0] * np.sqrt(w[0]) / 2)

    def _top_level_parallel_names(self) -> set[str]:
        """Elementos que son rama directa de un paralelo (p. ej. la R de fuga)."""
        names: set[str] = set()

        def visit(node, parent_is_parallel):
            if isinstance(node, Element):
                if parent_is_parallel:
                    names.add(node.name)
            else:
                for c in node.children:
                    visit(c, isinstance(node, Parallel))
        visit(self.root, False)
        return names

    # -- persistencia -------------------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "expression": self.expression,
            "parameters": {p.name: {"value": p.value, "fixed": p.fixed,
                                    **({"stderr": p.stderr} if np.isfinite(p.stderr) else {})}
                           for p in self.parameters},
        }

    @classmethod
    def from_dict(cls, data: dict) -> "EquivalentCircuit":
        c = cls(data["expression"], name=data.get("name", ""),
                description=data.get("description", ""))
        for k, spec in data.get("parameters", {}).items():
            try:
                p = c.parameter(k)
            except KeyError:
                continue
            if isinstance(spec, dict):
                p.value = float(spec["value"])
                p.fixed = bool(spec.get("fixed", False))
                p.stderr = float(spec.get("stderr", np.nan))
            else:
                p.value = float(spec)
        return c

    def save(self, path: str | Path, extra: dict | None = None) -> Path:
        path = Path(path)
        data = self.to_dict()
        if extra:
            data.update(extra)
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return path

    @classmethod
    def load(cls, path: str | Path) -> tuple["EquivalentCircuit", dict]:
        """Carga un circuito JSON. Devuelve (circuito, datos completos del archivo)."""
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data), data

    @staticmethod
    def presets() -> dict[str, Path]:
        """Circuitos predefinidos incluidos con el programa (nombre → ruta)."""
        out = {}
        for p in sorted(PRESETS_DIR.glob("*.json")):
            try:
                out[json.loads(p.read_text(encoding="utf-8")).get("name", p.stem)] = p
            except (OSError, ValueError):
                continue
        return out

    def copy(self) -> "EquivalentCircuit":
        return EquivalentCircuit.from_dict(self.to_dict())

    def __repr__(self) -> str:
        return f"EquivalentCircuit({self.expression!r}, {self.values()})"
