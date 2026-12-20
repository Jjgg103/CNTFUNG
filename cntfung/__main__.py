"""Punto de entrada:  python -m cntfung {gui,server,info,sim} [opciones]"""
import argparse
import logging

from . import open_meter


def main():
    ap = argparse.ArgumentParser(prog="cntfung", description="Control del Fluke PM6306")
    ap.add_argument("command", nargs="?", default="gui", choices=["gui", "server", "info", "sim"])
    ap.add_argument("--port", help="Puerto serie (por defecto: autodetección del FT232)")
    ap.add_argument("--addr", type=int, default=2, help="Dirección GPIB (por defecto 2)")
    ap.add_argument("--sim", action="store_true", help="Usar el simulador sin hardware")
    ap.add_argument("--host", default="127.0.0.1",
                    help="Interfaz del servidor LabVIEW (por defecto solo este computador; "
                         "0.0.0.0 la abre a toda la red, sin contraseña)")
    ap.add_argument("--tcp-port", type=int, default=5025, help="Puerto TCP del servidor LabVIEW")
    a, rest = ap.parse_known_args()
    if rest and a.command != "sim":
        ap.error(f"argumentos no reconocidos: {' '.join(rest)}")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if a.command == "sim":
        from .circuitsim.gui import main as sim_main
        sim_main(rest)
        return

    if a.command == "gui":
        from .gui import main as gui_main
        gui_main()
        return

    meter = open_meter(a.port, a.addr, a.sim)
    try:
        if a.command == "info":
            print("Instrumento:", meter.identity, "en", meter.transport.port)
            for k, v in meter.settings().items():
                print(f"  {k:11s} {v}")
            m = meter.measure()
            for k, v in zip(m.header(), m.row()):
                print(f"  {k:11s} {v:.6g}")
        else:
            from .labview_server import LabVIEWServer
            with LabVIEWServer(meter, a.host, a.tcp_port) as srv:
                logging.info("Servidor LabVIEW en %s:%d  (Ctrl+C para salir)", a.host, a.tcp_port)
                try:
                    srv.serve_forever()
                except KeyboardInterrupt:
                    pass
    finally:
        meter.close()


if __name__ == "__main__":
    main()
