"""Simulador del PM6306 (sin hardware) para probar GUI, servidor y barridos.

Modela un capacitor C en paralelo con una resistencia de fugas Rp, alimentado
por una fuente de nivel AC_LEVEL con resistencia interna Rs.
"""
from __future__ import annotations

import cmath
import math
import random
import threading

from .transport import Transport


def _fmt(x: float) -> str:
    return f"{x:.5G}"


class SimulatedPM6306(Transport):
    def __init__(self, capacitance: float = 10e-9, r_parallel: float = 13.8e6,
                 source_resistance: float = 100.0, noise: float = 1e-4):
        self.c, self.rp, self.rs, self.noise = capacitance, r_parallel, source_resistance, noise
        self.freq, self.level, self.mode = 1000.0, 1.0, "PAR"
        self.esr = 0
        self._pending = ""
        self._lock = threading.RLock()
        self.port = "SIMULADO"

    def _z(self) -> complex:
        w = 2 * math.pi * self.freq
        return 1 / (1 / self.rp + 1j * w * self.c)

    def _n(self, x: float) -> float:
        return x * (1 + random.gauss(0, self.noise))

    def _answer(self, cmd: str) -> str:
        z = self._z()
        i = self.level / abs(z + self.rs)
        w = 2 * math.pi * self.freq
        y = 1 / z
        if self.mode == "PAR":
            c, r = y.imag / w, 1 / y.real
        else:
            c, r = -1 / (w * z.imag), z.real
        d = abs(z.real / z.imag)
        table = {
            "*IDN?": "FLUKE,PM6306,0,SIMULADO",
            "*ESR?": str(self.esr),
            "FREQ?": f"FREQ {_fmt(self.freq)}",
            "AC_LEVEL?": f"AC_LEVEL {self.level:.2f}",
            "MODE?": f"MODE {self.mode}",
            "PARAM?": "PARAM AUTO", "TRIGGER?": "CONTIN",
            "AVERAGE?": "AVERAGE 0", "RANGE_HOLD?": "RNG_HOLD OFF",
            "VOLTAGE?": f"V {self._n(i * abs(z)):.4G}",
            "CURR?": f"I {_fmt(self._n(i))}",
            "IMP?": f"Z {_fmt(self._n(abs(z)))}",
            "PHASE?": f"p {math.degrees(cmath.phase(z)):.1f}",
            "CAP?": f"C {_fmt(self._n(c))}",
            "RES?": f"R {_fmt(self._n(r))}",
            "DISS?": f"D {d:.4f}", "Q?": f"Q {1 / d:.0f}",
        }
        if cmd == "*ESR?":
            reply, self.esr = table[cmd], 0
            return reply
        if cmd in table:
            return table[cmd]
        self.esr |= 32
        return ""

    def write(self, command: str) -> None:
        with self._lock:
            parts = command.strip().upper().split()
            if not parts:
                return
            if parts[0].endswith("?"):
                self._pending = self._answer(parts[0])
                return
            try:
                if parts[0] == "FREQ":
                    f = float(parts[1])
                    if not 50 <= f <= 1e6:
                        raise ValueError
                    self.freq = float(f"{f:.2G}") if f >= 1000 else round(f, -1) or f
                elif parts[0] == "AC_LEVEL":
                    self.level = float(parts[1])
                elif parts[0] == "MODE" and parts[1] in ("PAR", "SER"):
                    self.mode = parts[1]
                else:
                    raise ValueError
            except (ValueError, IndexError):
                self.esr |= 32

    def query(self, command: str) -> str:
        with self._lock:
            self.write(command)
            reply, self._pending = self._pending, ""
            return reply

    def close(self) -> None:
        pass
