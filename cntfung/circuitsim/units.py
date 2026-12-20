"""Formato y lectura de números con prefijos SI (1.5 kΩ, 14.2 pF, 2.2M...)."""
from __future__ import annotations

import math
import re

_PREFIXES = [(1e12, "T"), (1e9, "G"), (1e6, "M"), (1e3, "k"), (1.0, ""), (1e-3, "m"),
             (1e-6, "µ"), (1e-9, "n"), (1e-12, "p"), (1e-15, "f")]
_PARSE = {"T": 1e12, "G": 1e9, "M": 1e6, "k": 1e3, "K": 1e3, "m": 1e-3, "u": 1e-6, "µ": 1e-6,
          "n": 1e-9, "p": 1e-12, "f": 1e-15}
#: unidades sin prefijo SI (adimensionales o compuestas)
_NO_PREFIX = {"", "°"}


def eng(value: float, unit: str = "", digits: int = 4, si: bool | None = None) -> str:
    """Formatea con prefijo SI: ``eng(1.42e-11, "F") -> "14.2 pF"``.

    Las magnitudes adimensionales (``unit=""``) y los grados no llevan prefijo
    salvo que se pida con ``si=True``.
    """
    if value is None or not math.isfinite(value):
        return "---" if value is None or math.isnan(value) else ("∞" if value > 0 else "-∞")
    if si is None:
        si = unit not in _NO_PREFIX
    if not si:
        return f"{value:.{digits}g}{(' ' + unit) if unit else ''}"
    if value == 0:
        return f"0 {unit}"
    for scale, p in _PREFIXES:
        if abs(value) >= scale * 0.9995:
            return f"{value / scale:.{digits}g} {p}{unit}".rstrip()
    return f"{value:.{digits}g} {unit}".rstrip()


def parse_value(text: str) -> float:
    """Lee ``"14.2p"``, ``"1.7e8"``, ``"320 Ω"``, ``"2.2M"``... y devuelve el float."""
    s = text.strip().replace(",", ".")
    m = re.fullmatch(r"([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*([TGMkKmuµnpf]?)\s*[^\d\s]*", s)
    if not m:
        raise ValueError(f"Valor no válido: '{text}'")
    num, prefix = m.groups()
    return float(num) * _PARSE.get(prefix, 1.0)
