"""Servidor LabVIEW: mensajes ASCII, host por defecto y SWEEP punto a punto."""
import socket
import time

import pytest

from cntfung import __main__ as cli
from cntfung.labview_server import (DEFAULT_HOST, CommandInterpreter, LabVIEWServer,
                                    is_loopback, to_ascii)
from cntfung.pm6306 import PM6306, InstrumentError, _atomic


@pytest.fixture
def server(meter):
    srv = LabVIEWServer(meter, port=0)          # puerto libre
    srv.start_background()
    yield srv
    srv.shutdown()
    srv.server_close()


def connect(srv, timeout=5.0):
    sock = socket.create_connection(srv.server_address, timeout=timeout)
    return sock, sock.makefile("r", encoding="ascii", newline="\n")


def ask(sock, rfile, cmd):
    sock.sendall((cmd + "\n").encode("ascii"))
    return rfile.readline().rstrip("\n")


# --- fallo 1: un error con tilde cortaba la conexión --------------------------------

def test_to_ascii_quita_tildes():
    assert to_ascii("Error de ejecución (ESR=16)") == "Error de ejecucion (ESR=16)"
    assert to_ascii("añadir µF") == "anadir ?F"
    assert to_ascii("IDN?") == "IDN?"


def test_error_con_tilde_no_corta_la_conexion(server, meter, monkeypatch):
    def falla(hz):
        raise InstrumentError(f"Error de ejecución (ESR=16) en FREQ {hz:.0f}")
    monkeypatch.setattr(meter, "set_frequency", falla)
    sock, rfile = connect(server)
    with sock:
        assert ask(sock, rfile, "FREQ 1000") == "ERR Error de ejecucion (ESR=16) en FREQ 1000"
        # la conexión sigue viva
        assert ask(sock, rfile, "IDN?") == "FLUKE,PM6306,0,SIMULADO"


def test_todas_las_respuestas_son_ascii(meter):
    interp = CommandInterpreter(meter)
    for cmd in ["IDN?", "HEADER?", "MEAS?", "BADCMD", "READ nada", "SWEEP 100 1000 3"]:
        for line in interp.execute(cmd):
            line.encode("ascii")


# --- fallo 2: el servidor escuchaba en toda la red ----------------------------------

def test_host_por_defecto_es_local(meter):
    assert DEFAULT_HOST == "127.0.0.1"
    srv = LabVIEWServer(meter, port=0)
    try:
        assert srv.server_address[0] == "127.0.0.1"
    finally:
        srv.server_close()


def test_cli_escucha_en_local_por_defecto(monkeypatch):
    capturado = {}

    class Parada(Exception):
        pass

    def open_meter(port, addr, sim):
        raise Parada
    monkeypatch.setattr(cli, "open_meter", open_meter)
    # parse_args() llama a parse_known_args(): así vale use el que use main()
    original = cli.argparse.ArgumentParser.parse_known_args

    def espia(self, *args, **kwargs):
        resultado = original(self, *args, **kwargs)
        capturado["a"] = resultado[0]
        return resultado
    monkeypatch.setattr(cli.argparse.ArgumentParser, "parse_known_args", espia)
    monkeypatch.setattr("sys.argv", ["cntfung", "server"])
    with pytest.raises(Parada):
        cli.main()
    assert capturado["a"].host == "127.0.0.1"


def test_gui_no_abre_el_servidor_a_la_red():
    import pathlib
    gui = pathlib.Path(__file__).parents[1] / "cntfung" / "gui.py"
    assert "0.0.0.0" not in gui.read_text(encoding="utf-8")


def test_aviso_si_se_abre_a_la_red(meter, caplog):
    srv = LabVIEWServer(meter, host="0.0.0.0", port=0)
    srv.server_close()
    assert any("sin autenticación" in r.getMessage() for r in caplog.records)
    assert is_loopback("127.0.0.1") and is_loopback("localhost") and is_loopback("::1")
    assert not is_loopback("0.0.0.0") and not is_loopback("192.168.1.10")


# --- fallo 4: SWEEP no enviaba nada hasta el final -----------------------------------

def test_sweep_envia_cada_punto_al_medirlo(server, meter, monkeypatch):
    original = PM6306.measure_at.__wrapped__    # sin el cerrojo, para envolverlo
    pausa = 0.4

    def lenta(self, hz, quantities=None):
        time.sleep(pausa)                       # como el equipo real, que tarda en cada punto
        return original(self, hz, quantities)
    monkeypatch.setattr(PM6306, "measure_at", _atomic(lenta))
    n = 5
    sock, rfile = connect(server, timeout=30)
    with sock:
        t0 = time.monotonic()
        sock.sendall(f"SWEEP 100 100000 {n} LOG\n".encode("ascii"))
        primera = rfile.readline()
        t_primera = time.monotonic() - t0
        resto = [rfile.readline().rstrip("\n") for _ in range(n)]
    assert primera.count(",") == 10                    # una fila CSV completa
    assert t_primera < pausa * 2.5, "la primera fila debe llegar sin esperar el barrido entero"
    assert resto[-1] == "END"
    assert all(r.count(",") == 10 for r in resto[:-1])


def test_sweep_que_falla_a_mitad_termina_en_err(meter, monkeypatch):
    llamadas = {"n": 0}
    original = PM6306.measure_at

    def falla_al_tercero(self, hz, quantities=None):
        llamadas["n"] += 1
        if llamadas["n"] == 3:
            raise InstrumentError("Sin respuesta a 'IMP?' en ejecución")
        return original(self, hz, quantities)
    monkeypatch.setattr(PM6306, "measure_at", falla_al_tercero)
    lines = CommandInterpreter(meter).execute("SWEEP 100 100000 5")
    assert len(lines) == 3
    assert lines[-1].startswith("ERR Sin respuesta")
    assert "END" not in lines


def test_sweep_sin_argumentos_da_err(meter):
    assert CommandInterpreter(meter).execute("SWEEP 100")[0].startswith("ERR uso: SWEEP")
