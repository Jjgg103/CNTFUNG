"""Servidor TCP para controlar el PM6306 desde LabVIEW (sin la GUI de Python).

Protocolo: texto ASCII, un comando por línea terminada en LF ("\\n").
Cada comando devuelve exactamente UNA línea terminada en LF, salvo SWEEP,
que envía una línea por punto en cuanto se mide y termina con la línea "END".
Los errores se devuelven como "ERR <mensaje>"; si un SWEEP falla a mitad, la
línea "ERR <mensaje>" sustituye a "END". Todo lo que se envía es ASCII: las
tildes de los mensajes se quitan ("ejecución" -> "ejecucion").

    IDN?                         -> FLUKE,PM6306,0,V1.6/0000
    FREQ <Hz>                    -> OK <frecuencia aplicada>
    FREQ?                        -> 1000
    LEVEL <V>                    -> OK <nivel aplicado>
    LEVEL?                       -> 1.0
    MODE PAR|SER                 -> OK
    MODE?                        -> PAR
    READ <magnitud>              -> valor  (voltage|current|impedance|phase|
                                            capacitance|resistance|dissipation|quality)
    MEAS?                        -> CSV con todas las columnas (ver HEADER?)
    MEAS? <Hz>                   -> fija frecuencia, espera y mide (CSV)
    HEADER?                      -> nombres de columnas del CSV
    SWEEP <f1> <f2> <n> [LOG|LIN]-> n líneas CSV (una por punto) + "END"
    RAW <comando>                -> envía un comando nativo del PM6306
    RAW? <consulta>              -> respuesta nativa del PM6306
    QUIT                         -> cierra la conexión

En LabVIEW: TCP Open Connection (puerto 5025) -> TCP Write ("MEAS? 1000\\n")
-> TCP Read en modo CRLF -> Scan From String / Spreadsheet String To Array.
"""
from __future__ import annotations

import contextlib
import ipaddress
import logging
import socketserver
import threading
import unicodedata
from typing import Iterator

from .pm6306 import PM6306, Measurement
from .sweep import FrequencySweep

log = logging.getLogger(__name__)


DEFAULT_HOST = "127.0.0.1"   # solo este computador; para la red, --host 0.0.0.0


def _csv(m: Measurement) -> str:
    return ",".join(f"{v:.6g}" for v in m.row())


def to_ascii(text: str) -> str:
    """Quita tildes y cambia por "?" lo que no tenga equivalente ASCII.

    El protocolo es ASCII: un mensaje de error con tilde ("Error de ejecución")
    hacía fallar .encode("ascii") y cortaba la conexión con LabVIEW.
    """
    plain = unicodedata.normalize("NFKD", text)
    plain = "".join(ch for ch in plain if not unicodedata.combining(ch))
    return plain.encode("ascii", errors="replace").decode("ascii")


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class CommandInterpreter:
    """Traduce comandos de texto a llamadas sobre el PM6306."""

    def __init__(self, meter: PM6306):
        self.meter = meter
        self._lock = threading.Lock()   # un cliente a la vez sobre el equipo

    def execute(self, line: str) -> list[str]:
        """Todas las líneas de respuesta de un comando (cómodo para pruebas)."""
        return list(self.execute_iter(line))

    def execute_iter(self, line: str) -> Iterator[str]:
        """Las líneas de respuesta, en cuanto existen (SWEEP: una por punto).

        El cerrojo del intérprete se mantiene mientras se generan, así que un
        SWEEP de un cliente no se mezcla con los comandos de otro cliente.
        """
        line = line.strip()
        if not line:
            return
        head, _, arg = line.partition(" ")
        head, arg = head.upper(), arg.strip()
        handler = getattr(self, "cmd_" + head.replace("?", "_Q").replace("*", ""), None)
        if handler is None:
            yield to_ascii(f"ERR comando desconocido: {head}")
            return
        with self._lock:
            try:
                out = handler(arg)
                if isinstance(out, (str, list)):
                    lines = out if isinstance(out, list) else [out]
                    for item in lines:
                        yield to_ascii(str(item))
                else:                       # generador (SWEEP)
                    for item in out:
                        yield to_ascii(str(item))
            except Exception as exc:  # se informa al cliente, el servidor sigue vivo
                log.exception("Error ejecutando %r", line)
                yield to_ascii(f"ERR {exc}")

    # --- comandos -----------------------------------------------------------
    def cmd_IDN_Q(self, _):        return self.meter.idn()
    def cmd_FREQ_Q(self, _):       return f"{self.meter.frequency:g}"
    def cmd_FREQ(self, a):         return f"OK {self.meter.set_frequency(float(a)):g}"
    def cmd_LEVEL_Q(self, _):      return f"{self.meter.level:g}"
    def cmd_LEVEL(self, a):        return f"OK {self.meter.set_level(float(a)):g}"
    def cmd_MODE_Q(self, _):       return self.meter.mode
    def cmd_HEADER_Q(self, _):     return ",".join(Measurement.header())
    def cmd_READ(self, a):         return f"{self.meter.read(a.lower()):.6g}"
    def cmd_RAW(self, a):          self.meter.write(a); return "OK"
    def cmd_RAW_Q(self, a):        return self.meter.raw_query(a)

    def cmd_MODE(self, a):
        self.meter.set_mode(a)
        return "OK"

    def cmd_MEAS_Q(self, a):
        m = self.meter.measure_at(float(a)) if a else self.meter.measure()
        return _csv(m)

    def cmd_SWEEP(self, a):
        p = a.split()
        if len(p) < 3:
            raise ValueError("uso: SWEEP <f1> <f2> <n> [LOG|LIN]")
        scale = p[3].lower() if len(p) > 3 else "log"
        sweep = FrequencySweep(self.meter, float(p[0]), float(p[1]), int(p[2]), scale)

        def lines():
            for m in sweep.iter_run():
                yield _csv(m)
            yield "END"
        return lines()


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        peer = self.client_address
        log.info("Cliente conectado: %s", peer)
        for raw in self.rfile:
            line = raw.decode("ascii", errors="replace").strip()
            if line.upper() == "QUIT":
                break
            # closing(): si el cliente se va a mitad de un SWEEP, el barrido se detiene
            with contextlib.closing(self.server.interpreter.execute_iter(line)) as replies:
                for out in replies:
                    self.wfile.write((out + "\n").encode("ascii"))
                    self.wfile.flush()
        log.info("Cliente desconectado: %s", peer)


class LabVIEWServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, meter: PM6306, host: str = DEFAULT_HOST, port: int = 5025):
        super().__init__((host, port), _Handler)
        self.interpreter = CommandInterpreter(meter)
        if not is_loopback(host):
            # Sin contraseña y con RAW: cualquiera que llegue al puerto controla el equipo
            log.warning("Servidor LabVIEW abierto a la red en %s:%d, sin autenticación; "
                        "cualquiera que alcance este puerto puede mandar comandos al PM6306",
                        host, port)

    def start_background(self) -> threading.Thread:
        t = threading.Thread(target=self.serve_forever, daemon=True)
        t.start()
        return t
