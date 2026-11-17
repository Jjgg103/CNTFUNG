"""Servidor TCP para controlar el PM6306 desde LabVIEW (sin la GUI de Python).

Protocolo: texto ASCII, un comando por línea terminada en LF ("\\n").
Cada comando devuelve exactamente UNA línea terminada en LF, salvo SWEEP,
que devuelve una línea por punto y termina con la línea "END".
Los errores se devuelven como "ERR <mensaje>".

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
    SWEEP <f1> <f2> <n> [LOG|LIN]-> n líneas CSV + "END"
    RAW <comando>                -> envía un comando nativo del PM6306
    RAW? <consulta>              -> respuesta nativa del PM6306
    QUIT                         -> cierra la conexión

En LabVIEW: TCP Open Connection (puerto 5025) -> TCP Write ("MEAS? 1000\\n")
-> TCP Read en modo CRLF -> Scan From String / Spreadsheet String To Array.
"""
from __future__ import annotations

import logging
import socketserver
import threading

from .pm6306 import PM6306, Measurement
from .sweep import FrequencySweep

log = logging.getLogger(__name__)


def _csv(m: Measurement) -> str:
    return ",".join(f"{v:.6g}" for v in m.row())


class CommandInterpreter:
    """Traduce comandos de texto a llamadas sobre el PM6306."""

    def __init__(self, meter: PM6306):
        self.meter = meter
        self._lock = threading.Lock()   # un cliente a la vez sobre el equipo

    def execute(self, line: str) -> list[str]:
        line = line.strip()
        if not line:
            return []
        head, _, arg = line.partition(" ")
        head, arg = head.upper(), arg.strip()
        handler = getattr(self, "cmd_" + head.replace("?", "_Q").replace("*", ""), None)
        if handler is None:
            return [f"ERR comando desconocido: {head}"]
        try:
            with self._lock:
                out = handler(arg)
        except Exception as exc:  # se informa al cliente, el servidor sigue vivo
            log.exception("Error ejecutando %r", line)
            return [f"ERR {exc}"]
        return out if isinstance(out, list) else [str(out)]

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
        scale = p[3].lower() if len(p) > 3 else "log"
        sweep = FrequencySweep(self.meter, float(p[0]), float(p[1]), int(p[2]), scale)
        return [_csv(m) for m in sweep.iter_run()] + ["END"]


class _Handler(socketserver.StreamRequestHandler):
    def handle(self):
        peer = self.client_address
        log.info("Cliente conectado: %s", peer)
        for raw in self.rfile:
            line = raw.decode("ascii", errors="replace").strip()
            if line.upper() == "QUIT":
                break
            for out in self.server.interpreter.execute(line):
                self.wfile.write((out + "\n").encode("ascii"))
            self.wfile.flush()
        log.info("Cliente desconectado: %s", peer)


class LabVIEWServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, meter: PM6306, host: str = "127.0.0.1", port: int = 5025):
        super().__init__((host, port), _Handler)
        self.interpreter = CommandInterpreter(meter)

    def start_background(self) -> threading.Thread:
        t = threading.Thread(target=self.serve_forever, daemon=True)
        t.start()
        return t
