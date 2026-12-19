"""Fallo 3: la GUI y LabVIEW compartían el medidor sin un cerrojo por operación.

El cerrojo del transporte solo protegía cada consulta suelta, así que un hilo
podía cambiar la frecuencia en medio de la medida de otro. Aquí un transporte
que registra quién manda cada comando comprueba que cada measure_at() llega al
equipo de una sola pieza, y que cada medida sale a la frecuencia pedida.
"""
import threading
import time

from cntfung.pm6306 import PM6306
from cntfung.simulator import SimulatedPM6306


class TransporteRegistrado(SimulatedPM6306):
    """Simulador lento que apunta (hilo, comando) de cada orden recibida."""

    def __init__(self):
        super().__init__(noise=0)
        self.registro = []
        self._reg_lock = threading.Lock()

    def _apunta(self, command):
        with self._reg_lock:
            self.registro.append((threading.get_ident(), command))
        time.sleep(0.002)               # da ocasión a que otro hilo se cuele

    def write(self, command):
        self._apunta(command)
        super().write(command)

    def query(self, command):
        self._apunta(command)
        with self._lock:
            SimulatedPM6306.write(self, command)
            reply, self._pending = self._pending, ""
            return reply


def _medidor():
    m = PM6306(TransporteRegistrado())
    m.FREQ_BUSY_S = 0.0
    return m


def test_cada_medida_sale_a_su_frecuencia():
    meter = _medidor()
    errores = []

    def trabajador(hz):
        for _ in range(15):
            m = meter.measure_at(hz)
            if m.frequency != hz:
                errores.append((hz, m.frequency))

    hilos = [threading.Thread(target=trabajador, args=(hz,)) for hz in (1000.0, 10000.0)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert errores == []


def test_una_medida_llega_entera_al_equipo():
    meter = _medidor()
    t = meter.transport
    t.registro.clear()

    def trabajador(hz):
        for _ in range(10):
            meter.measure_at(hz)

    hilos = [threading.Thread(target=trabajador, args=(hz,)) for hz in (1000.0, 10000.0)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()

    # Cada measure_at empieza con "FREQ <hz>" y no puede tener órdenes de otro hilo
    # hasta que acaba (justo antes del siguiente "FREQ ")
    tramo_hilo = None
    for hilo, cmd in t.registro:
        if cmd.startswith("FREQ "):
            tramo_hilo = hilo
        assert hilo == tramo_hilo, "otro hilo mandó órdenes en medio de una medida"


def test_el_cerrojo_es_reentrante():
    meter = _medidor()
    with meter.lock:                      # un barrido puede tomarlo y seguir midiendo
        m = meter.measure_at(1000.0)
    assert m.frequency == 1000.0
