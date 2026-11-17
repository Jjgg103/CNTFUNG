"""Capa de transporte: adaptador Prologix GPIB-USB (chip FTDI FT232).

El FT232 es solo un puente USB-serie; detrás está el controlador Prologix,
que traduce líneas de texto a/desde el bus GPIB (IEEE-488).
Los comandos que empiezan por "++" los interpreta el propio Prologix; el resto
se reenvía al instrumento en la dirección GPIB seleccionada.
"""
from __future__ import annotations

import threading
import time
from abc import ABC, abstractmethod

import serial
from serial.tools import list_ports

FTDI_VID = 0x0403
FT232_PID = 0x6001


class TransportError(IOError):
    """Error de comunicación con el adaptador."""


class Transport(ABC):
    """Interfaz común para cualquier medio de comunicación con el instrumento."""

    @abstractmethod
    def write(self, command: str) -> None: ...

    @abstractmethod
    def query(self, command: str) -> str: ...

    @abstractmethod
    def close(self) -> None: ...

    def clear(self) -> None:
        """Reinicia los búferes de comunicación (opcional)."""

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


class PrologixGPIB(Transport):
    """Controlador Prologix GPIB-USB en modo CONTROLLER.

    Es seguro entre hilos (GUI, barrido y servidor LabVIEW pueden compartirlo).
    """

    _ESCAPE = {b"\r", b"\n", b"\x1b", b"+"}

    def __init__(self, port: str | None = None, gpib_address: int = 2,
                 read_timeout_ms: int = 1000, settle_s: float = 0.03):
        self.port = port or self.find_port()
        self.gpib_address = gpib_address
        self.read_timeout_ms = read_timeout_ms
        self.settle_s = settle_s
        self._lock = threading.RLock()
        try:
            self._ser = serial.Serial(self.port, baudrate=115200,
                                      timeout=read_timeout_ms / 1000 + 0.5)
        except serial.SerialException as exc:
            raise TransportError(f"No se pudo abrir {self.port}: {exc}") from exc
        self._configure()

    # ------------------------------------------------------------------ util
    @staticmethod
    def find_port() -> str:
        """Busca el puerto del Prologix (FTDI 0403:6001)."""
        candidates = [p for p in list_ports.comports()
                      if p.vid == FTDI_VID and p.pid == FT232_PID]
        for p in candidates:  # prioriza el que se anuncia como Prologix
            if "prologix" in f"{p.manufacturer} {p.product}".lower():
                return p.device
        if candidates:
            return candidates[0].device
        raise TransportError("No se encontró ningún FT232/Prologix conectado.")

    @staticmethod
    def available_ports() -> list[str]:
        return [p.device for p in list_ports.comports()]

    def _configure(self) -> None:
        for cmd in ("++savecfg 0",          # no desgastar la EEPROM
                    "++mode 1",             # modo CONTROLLER
                    f"++addr {self.gpib_address}",
                    "++auto 0",             # lectura explícita con ++read
                    "++eoi 1",              # EOI con el último byte
                    "++eos 2",              # terminador LF hacia el instrumento
                    f"++read_tmo_ms {self.read_timeout_ms}"):
            self._raw_write(cmd)
        time.sleep(0.1)
        self._ser.reset_input_buffer()

    def _raw_write(self, line: str) -> None:
        self._ser.write(line.encode("ascii") + b"\n")
        time.sleep(self.settle_s)

    def _escape(self, data: str) -> bytes:
        out = bytearray()
        for ch in data.encode("ascii"):
            b = bytes([ch])
            if b in self._ESCAPE:
                out += b"\x1b"
            out += b
        return bytes(out)

    # --------------------------------------------------------------- público
    def controller_version(self) -> str:
        with self._lock:
            self._raw_write("++ver")
            return self._ser.readline().decode(errors="replace").strip()

    def set_address(self, address: int) -> None:
        with self._lock:
            self.gpib_address = address
            self._raw_write(f"++addr {address}")

    def write(self, command: str) -> None:
        with self._lock:
            self._ser.write(self._escape(command) + b"\n")
            time.sleep(self.settle_s)

    def read(self) -> str:
        with self._lock:
            self._raw_write("++read eoi")
            return self._ser.readline().decode(errors="replace").strip()

    def query(self, command: str) -> str:
        with self._lock:
            self._ser.reset_input_buffer()   # descarta respuestas atrasadas
            self.write(command)
            return self.read()

    def clear(self) -> None:
        """Selected Device Clear (SDC): vacía los búferes del instrumento."""
        with self._lock:
            self._raw_write("++clr")
            time.sleep(0.3)
            self._ser.reset_input_buffer()

    def close(self) -> None:
        with self._lock:
            if self._ser.is_open:
                self._raw_write("++loc")  # devuelve el instrumento a modo local
                self._ser.close()
