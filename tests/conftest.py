"""Pruebas sin hardware: usan el simulador del PM6306.

transport.py importa pyserial al cargar el paquete. Si no está instalado (por
ejemplo en una máquina de integración continua), se pone un módulo vacío en su
lugar: las pruebas nunca abren un puerto serie.
"""
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import serial  # noqa: F401
    import serial.tools.list_ports  # noqa: F401
except ImportError:
    serial = types.ModuleType("serial")
    serial.Serial = None
    serial.SerialException = OSError
    tools = types.ModuleType("serial.tools")
    list_ports = types.ModuleType("serial.tools.list_ports")
    list_ports.comports = lambda: []
    tools.list_ports = list_ports
    serial.tools = tools
    sys.modules.update({"serial": serial, "serial.tools": tools,
                        "serial.tools.list_ports": list_ports})

import pytest  # noqa: E402

from cntfung.pm6306 import PM6306  # noqa: E402
from cntfung.simulator import SimulatedPM6306  # noqa: E402


@pytest.fixture
def meter():
    m = PM6306(SimulatedPM6306(noise=0))
    m.FREQ_BUSY_S = 0.0          # el simulador no necesita la espera de 1,2 s
    yield m
    m.close()
