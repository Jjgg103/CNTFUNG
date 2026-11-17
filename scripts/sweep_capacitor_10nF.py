"""Verificación: barrido de frecuencia de la corriente en un capacitor de 10 nF.

Para un capacitor ideal  I = V·ω·C = 2π·f·C·V  (|I| crece 20 dB/década) y la
fase de Z es -90°. El script:
  1. barre 50 Hz – 1 MHz (log) midiendo V, I, |Z|, fase, C, D,
  2. ajusta C por mínimos cuadrados a partir de I/(ωV),
  3. compara con la teoría para C nominal = 10 nF, guarda CSV y gráfico.

Uso:  python scripts/sweep_capacitor_10nF.py [--sim] [--points 31] [--level 1.0]
"""
import argparse
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cntfung import FrequencySweep, open_meter  # noqa: E402
from cntfung.analysis import CapacitorFit, fit_capacitor  # noqa: E402

C_NOM = 10e-9


class CapacitorSweepTest:
    def __init__(self, meter, start=50.0, stop=1e6, points=31, level=1.0,
                 tolerance=0.10):
        self.meter = meter
        self.sweep = FrequencySweep(meter, start, stop, points, "log", level)
        self.tolerance = tolerance
        self.result = None

    def run(self):
        print(f"{'f [Hz]':>10} {'V [V]':>8} {'I [A]':>11} {'I teo [A]':>11} "
              f"{'|Z| [Ω]':>11} {'fase':>6} {'C [nF]':>8}")

        def show(_, m):
            i_teo = 2 * np.pi * m.frequency * C_NOM * m.voltage
            print(f"{m.frequency:10.4g} {m.voltage:8.4g} {m.current:11.4e} {i_teo:11.4e} "
                  f"{m.impedance:11.4e} {m.phase:6.1f} {m.capacitance * 1e9:8.4f}")
        self.result = self.sweep.run(show)
        return self.result

    def analyse(self) -> CapacitorFit:
        return fit_capacitor(self.result, C_NOM)

    def report(self, fit: CapacitorFit) -> bool:
        print("\n=== Resultado ===")
        print(f"C ajustada               : {fit.c_fit * 1e9:.4f} nF (nominal 10 nF)")
        print(f"Pendiente log(I/V)-log(f): {fit.slope:.4f}  (ideal 1.000)")
        print(f"Fase media               : {fit.phase_mean:.2f}°  (ideal -90°)")
        print(f"Error I vs teoría        : máx {fit.max_rel_err * 100:.2f} %")
        passed = fit.passed(self.tolerance)
        print("VERIFICACIÓN:", "OK ✔" if passed else "FALLÓ ✘",
              f"(tolerancia del capacitor ±{self.tolerance * 100:.0f} %)")
        return passed

    def save(self, stats, outdir: Path):
        stamp = time.strftime("%Y%m%d_%H%M%S")
        csv = self.result.save_csv(outdir / f"barrido_10nF_{stamp}.csv")
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        r = self.result
        f, v = r.column("frequency"), r.column("voltage")
        fig, (a1, a2) = plt.subplots(2, 1, figsize=(8, 7), sharex=True)
        a1.loglog(f, r.column("current"), "o", label="Medida")
        a1.loglog(f, 2 * np.pi * f * C_NOM * v, "-", label="Teoría 10 nF: I = 2πfCV")
        a1.loglog(f, 2 * np.pi * f * stats.c_fit * v, "--",
                  label=f"Ajuste C = {stats.c_fit * 1e9:.3f} nF")
        a1.set_ylabel("Corriente Ix [A]")
        a1.legend()
        a1.grid(True, which="both", alpha=0.3)
        a2.semilogx(f, r.column("phase"), "s-")
        a2.set_ylabel("Fase de Z [°]")
        a2.set_xlabel("Frecuencia [Hz]")
        a2.grid(True, which="both", alpha=0.3)
        fig.suptitle("Barrido de corriente – capacitor 10 nF (Fluke PM6306)")
        fig.tight_layout()
        png = outdir / f"barrido_10nF_{stamp}.png"
        fig.savefig(png, dpi=120)
        print(f"Datos: {csv}\nGráfico: {png}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sim", action="store_true", help="usar simulador")
    ap.add_argument("--port")
    ap.add_argument("--addr", type=int, default=2)
    ap.add_argument("--points", type=int, default=31)
    ap.add_argument("--level", type=float, default=1.0, help="nivel AC [V]")
    a = ap.parse_args()

    meter = open_meter(a.port, a.addr, a.sim)
    previous = (meter.frequency, meter.level)
    print(f"Instrumento: {meter.identity}  ({meter.transport.port})\n")
    try:
        test = CapacitorSweepTest(meter, points=a.points, level=a.level)
        test.run()
        stats = test.analyse()
        passed = test.report(stats)
        test.save(stats, ROOT / "data")
    finally:
        meter.set_level(previous[1])          # deja el equipo como estaba
        meter.set_frequency(previous[0])
        meter.close()
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
