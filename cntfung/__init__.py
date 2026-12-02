"""CNTFUNG: control del medidor RCL Fluke PM6306 vía Prologix GPIB-USB (FT232)."""
from .pm6306 import PM6306, Measurement, InstrumentError
from .simulator import SimulatedPM6306
from .sweep import FrequencySweep, SweepResult
from .transport import PrologixGPIB, Transport, TransportError

__version__ = "1.0.0"
__author__ = "Juan José García Gil"
__credits__ = ["Juan José García Gil", "Claude (Anthropic), asistente de desarrollo"]
__all__ = ["PM6306", "Measurement", "InstrumentError", "SimulatedPM6306",
           "FrequencySweep", "SweepResult", "PrologixGPIB", "Transport", "TransportError"]


def open_meter(port: str | None = None, address: int = 2, simulate: bool = False) -> PM6306:
    """Atajo: abre el PM6306 real (autodetecta el puerto) o el simulador."""
    transport = SimulatedPM6306() if simulate else PrologixGPIB(port, address)
    return PM6306(transport)
