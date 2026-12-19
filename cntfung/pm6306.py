"""Controlador del medidor RCL Fluke PM6306.

El conjunto de comandos NO es SCPI: son mnemónicos propietarios. Se
determinaron interrogando al instrumento (firmware V1.6):

    Ajustes                       Consultas de medida (respuesta "<tag> <valor>")
    FREQ <Hz>   / FREQ?           CAP?      -> C 9.8317E-9   capacidad [F]
    AC_LEVEL <V>/ AC_LEVEL?       RES?      -> R 13.787E6    resistencia [Ohm]
    MODE SER|PAR/ MODE?           IMP?      -> Z 17.986E3    |Z| [Ohm]
    PARAM AUTO|.../ PARAM?        PHASE?    -> p -89.9       fase [grados]
    AVERAGE?                      DISS?     -> D .001        factor de disipación
    TRIGGER?   (CONTIN)           Q?        -> Q 771         factor de calidad
    RANGE_HOLD?                   CURR?     -> I .111E-3     corriente en el DUT [A]
    DC_BIAS?  BIAS_VOLT?          VOLTAGE?  -> V 2.000       tensión en el DUT [V]
    *IDN?  *ESR?  *STB?

*ESR? bit 5 (32) = error de comando, bit 4 (16) = error de ejecución.
"""
from __future__ import annotations

import logging
import math
import functools
import re
import threading
import time
from dataclasses import asdict, dataclass, field, fields

from .transport import Transport

log = logging.getLogger(__name__)


class InstrumentError(RuntimeError):
    """El instrumento rechazó un comando o no respondió."""


def _atomic(method):
    """Ejecuta el método con el cerrojo del medidor tomado.

    La GUI y el servidor LabVIEW comparten el mismo PM6306 desde hilos
    distintos. El cerrojo del transporte solo protege una consulta suelta; este
    protege la operación entera (cambio de frecuencia + espera + lecturas), para
    que otro hilo no cambie la frecuencia en medio de una medida.
    """
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self.lock:
            return method(self, *args, **kwargs)
    return wrapper


@dataclass
class Measurement:
    """Una medida completa a una frecuencia."""
    frequency: float                 # Hz (valor real aplicado)
    level: float                     # V rms de la fuente
    voltage: float = math.nan        # V en el DUT
    current: float = math.nan        # A en el DUT
    impedance: float = math.nan      # |Z| Ohm
    phase: float = math.nan          # grados
    capacitance: float = math.nan    # F
    resistance: float = math.nan     # Ohm
    dissipation: float = math.nan    # D
    quality: float = math.nan        # Q
    timestamp: float = field(default_factory=time.time)

    @classmethod
    def header(cls) -> list[str]:
        return [f.name for f in fields(cls)]

    def row(self) -> list[float]:
        return list(asdict(self).values())


class PM6306:
    """Fluke PM6306 Programmable Automatic RCL Meter."""

    FREQ_MIN, FREQ_MAX = 50.0, 1e6
    LEVEL_MIN, LEVEL_MAX = 0.05, 2.0
    MODES = ("PAR", "SER")

    # nombre del atributo de Measurement -> consulta GPIB
    QUERIES = {
        "voltage": "VOLTAGE?",
        "current": "CURR?",
        "impedance": "IMP?",
        "phase": "PHASE?",
        "capacitance": "CAP?",
        "resistance": "RES?",
        "dissipation": "DISS?",
        "quality": "Q?",
    }

    _REPLY = re.compile(r"^\s*([A-Za-z_]+)\s+(\S+)\s*$")

    # Tras un comando FREQ el equipo ignora durante ~1 s cualquier comando
    # (responde una línea en blanco y marca ESR=32). Medido con firmware V1.6.
    FREQ_BUSY_S = 1.2
    BUSY_COMMANDS = ("FREQ",)

    def __init__(self, transport: Transport, retries: int = 5):
        self.transport = transport
        self.retries = retries
        # Reentrante: measure_at() llama a set_frequency() y measure(), que también lo toman
        self.lock = threading.RLock()
        self._busy_until = 0.0
        self.transport.clear()
        self.identity = self.idn()
        if "PM630" not in self.identity:
            raise InstrumentError(f"Instrumento inesperado: {self.identity!r}")
        self.clear_errors()

    # --------------------------------------------------------------- básicos
    def _wait_ready(self) -> None:
        delay = self._busy_until - time.monotonic()
        if delay > 0:
            time.sleep(delay)

    @_atomic
    def idn(self) -> str:
        return self.raw_query("*IDN?")

    @_atomic
    def clear_errors(self) -> int:
        self._wait_ready()
        reply = self.transport.query("*ESR?")
        return int(reply) if reply.strip().isdigit() else 0

    @_atomic
    def check_errors(self, context: str = "") -> None:
        esr = self.clear_errors()
        if esr & 0b0011_0000:  # error de comando o de ejecución
            kinds = []
            if esr & 32: kinds.append("comando")
            if esr & 16: kinds.append("ejecución")
            raise InstrumentError(
                f"Error de {'/'.join(kinds)} (ESR={esr}) en {context!r}")

    @_atomic
    def write(self, command: str) -> None:
        self._wait_ready()
        self.transport.write(command)
        if command.split()[0].upper() in self.BUSY_COMMANDS:
            self._busy_until = time.monotonic() + self.FREQ_BUSY_S
        self.check_errors(command)

    @_atomic
    def raw_query(self, command: str, retries: int | None = None) -> str:
        """Consulta robusta: si el equipo está ocupado contesta en blanco;
        se espera, se limpia el error generado y se reintenta."""
        retries = self.retries if retries is None else retries
        for attempt in range(retries):
            self._wait_ready()
            reply = self.transport.query(command)
            if reply:
                return reply
            self._busy_until = time.monotonic() + 0.5 * (attempt + 1)
            if attempt == 2:
                self.transport.clear()          # resincroniza el bus
            self.clear_errors()
        raise InstrumentError(f"Sin respuesta a {command!r}")

    def _query_value(self, command: str, retries: int | None = None) -> float:
        reply = self.raw_query(command, retries)
        m = self._REPLY.match(reply)
        text = m.group(2) if m else reply
        try:
            return float(text)
        except ValueError:
            return math.nan  # p.ej. sobre-rango

    def _query_word(self, command: str) -> str:
        reply = self.raw_query(command)
        m = self._REPLY.match(reply)
        return m.group(2) if m else reply

    # --------------------------------------------------------------- ajustes
    @property
    @_atomic
    def frequency(self) -> float:
        return self._query_value("FREQ?")

    @_atomic
    def set_frequency(self, hz: float) -> float:
        """Fija la frecuencia de prueba; devuelve la realmente aplicada
        (el equipo la redondea a 2-3 cifras significativas)."""
        if not self.FREQ_MIN <= hz <= self.FREQ_MAX:
            raise ValueError(f"Frecuencia fuera de rango (50 Hz - 1 MHz): {hz}")
        self._wait_ready()
        self.transport.write(f"FREQ {hz:.0f}")
        self._busy_until = time.monotonic() + self.FREQ_BUSY_S
        esr = self.clear_errors()
        if esr & 16:
            raise InstrumentError(f"Error de ejecución (ESR={esr}) en FREQ {hz:.0f}")
        actual = self.frequency
        if esr & 32:
            # Por debajo de ~400 Hz solo hay pasos discretos (50, 60, 100, 120,
            # 200, 300 Hz...): el equipo aplica el más cercano y marca ESR=32.
            log.info("Frecuencia %.6g Hz no admitida; el equipo aplicó %.6g Hz", hz, actual)
        return actual

    @property
    @_atomic
    def level(self) -> float:
        return self._query_value("AC_LEVEL?")

    @_atomic
    def set_level(self, volts: float) -> float:
        if not self.LEVEL_MIN <= volts <= self.LEVEL_MAX:
            raise ValueError(f"Nivel fuera de rango (0.05 - 2 V): {volts}")
        self.write(f"AC_LEVEL {volts:.2f}")
        return self.level

    @property
    @_atomic
    def mode(self) -> str:
        return self._query_word("MODE?")

    @_atomic
    def set_mode(self, mode: str) -> None:
        mode = mode.upper()
        if mode not in self.MODES:
            raise ValueError(f"Modo debe ser {self.MODES}")
        self.write(f"MODE {mode}")

    @_atomic
    def settings(self) -> dict:
        return {"frequency": self.frequency, "level": self.level,
                "mode": self.mode, "param": self._query_word("PARAM?"),
                "trigger": self.raw_query("TRIGGER?"),
                "average": self._query_word("AVERAGE?"),
                "range_hold": self._query_word("RANGE_HOLD?")}

    # ---------------------------------------------------------------- medida
    @_atomic
    def read(self, quantity: str) -> float:
        """Lee una magnitud: voltage, current, impedance, phase, ..."""
        # Una magnitud fuera de rango (p.ej. R paralela > 10 MOhm a 50 Hz)
        # se contesta siempre en blanco: tras 2 intentos se devuelve NaN.
        try:
            return self._query_value(self.QUERIES[quantity], retries=2)
        except InstrumentError:
            return math.nan

    @_atomic
    def measure(self, quantities=None) -> Measurement:
        quantities = quantities or list(self.QUERIES)
        m = Measurement(frequency=self.frequency, level=self.level)
        for q in quantities:
            setattr(m, q, self.read(q))
        return m

    @_atomic
    def measure_at(self, hz: float, quantities=None) -> Measurement:
        self.set_frequency(hz)          # incluye la espera de ~1 s del equipo
        self.read("impedance")          # descarta la primera lectura tras el cambio
        return self.measure(quantities)

    @_atomic
    def close(self) -> None:
        self.transport.close()
