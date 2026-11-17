"""Barrido de frecuencia con el PM6306."""
from __future__ import annotations

import csv
import math
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator

import numpy as np

from .pm6306 import PM6306, Measurement


@dataclass
class SweepResult:
    measurements: list[Measurement] = field(default_factory=list)

    def column(self, name: str) -> np.ndarray:
        return np.array([getattr(m, name) for m in self.measurements], dtype=float)

    def save_csv(self, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(Measurement.header())
            for m in self.measurements:
                w.writerow(m.row())
        return path

    def __len__(self) -> int:
        return len(self.measurements)


class FrequencySweep:
    """Barrido de frecuencias lineal o logarítmico."""

    def __init__(self, meter: PM6306, start: float, stop: float, points: int,
                 scale: str = "log", level: float | None = None,
                 quantities: list[str] | None = None):
        if points < 2:
            raise ValueError("Se necesitan al menos 2 puntos")
        self.meter = meter
        # f_start/f_stop: no llamar 'stop' al atributo, taparía al método stop()
        self.f_start, self.f_stop, self.points = start, stop, points
        self.scale = scale
        self.level = level
        self.quantities = quantities
        self._stop_evt = threading.Event()

    def frequencies(self) -> np.ndarray:
        if self.scale == "log":
            f = np.logspace(math.log10(self.f_start), math.log10(self.f_stop), self.points)
        else:
            f = np.linspace(self.f_start, self.f_stop, self.points)
        f[0], f[-1] = self.f_start, self.f_stop   # evita 49.999999 por redondeo
        return f

    def stop(self) -> None:
        self._stop_evt.set()

    @property
    def stopped(self) -> bool:
        return self._stop_evt.is_set()

    def iter_run(self) -> Iterator[Measurement]:
        self._stop_evt.clear()
        if self.level is not None:
            self.meter.set_level(self.level)
        last_f = None
        for f in self.frequencies():
            if self._stop_evt.is_set():
                break
            m = self.meter.measure_at(float(f), self.quantities)
            if m.frequency == last_f:   # el equipo redondeó a la misma frecuencia
                continue
            last_f = m.frequency
            yield m

    def run(self, callback: Callable[[int, Measurement], None] | None = None) -> SweepResult:
        result = SweepResult()
        for i, m in enumerate(self.iter_run()):
            result.measurements.append(m)
            if callback:
                callback(i, m)
        return result
