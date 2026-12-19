"""Interfaz gráfica (Tkinter + Matplotlib) para el Fluke PM6306."""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from .analysis import fit_capacitor, theoretical_current
from .labview_server import LabVIEWServer
from .pm6306 import PM6306, Measurement
from .simulator import SimulatedPM6306
from .sweep import FrequencySweep, SweepResult
from .transport import PrologixGPIB

LABELS = {  # magnitud -> (etiqueta, unidad)
    "voltage": ("Tensión Vx", "V"), "current": ("Corriente Ix", "A"),
    "impedance": ("|Z|", "Ω"), "phase": ("Fase", "°"),
    "capacitance": ("Capacidad", "F"), "resistance": ("Resistencia", "Ω"),
    "dissipation": ("D", ""), "quality": ("Q", ""),
}
_PREFIX = [(1e9, "G"), (1e6, "M"), (1e3, "k"), (1, ""), (1e-3, "m"),
           (1e-6, "µ"), (1e-9, "n"), (1e-12, "p")]


def eng(value: float, unit: str) -> str:
    if value != value:  # NaN
        return "---"
    if not unit or unit == "°":
        return f"{value:.4g} {unit}".strip()
    for scale, p in _PREFIX:
        if abs(value) >= scale:
            return f"{value / scale:.5g} {p}{unit}"
    return f"{value:.4g} {unit}"


class ConnectionFrame(ttk.LabelFrame):
    def __init__(self, master, app: "CNTFUNGApp"):
        super().__init__(master, text="Conexión")
        self.app = app
        self.port = tk.StringVar(value=self._default_port())
        self.addr = tk.IntVar(value=2)
        self.sim = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="Desconectado")

        ttk.Label(self, text="Puerto").grid(row=0, column=0, sticky="w")
        self.cb = ttk.Combobox(self, textvariable=self.port, width=16,
                               values=PrologixGPIB.available_ports())
        self.cb.grid(row=0, column=1, sticky="ew")
        ttk.Label(self, text="GPIB").grid(row=1, column=0, sticky="w")
        ttk.Spinbox(self, from_=0, to=30, textvariable=self.addr, width=5).grid(row=1, column=1, sticky="w")
        ttk.Checkbutton(self, text="Simulador", variable=self.sim).grid(row=2, column=0, columnspan=2, sticky="w")
        self.btn = ttk.Button(self, text="Conectar", command=self.toggle)
        self.btn.grid(row=3, column=0, columnspan=2, sticky="ew", pady=2)
        ttk.Label(self, textvariable=self.status, wraplength=200, foreground="gray").grid(
            row=4, column=0, columnspan=2, sticky="w")
        self.columnconfigure(1, weight=1)

    @staticmethod
    def _default_port() -> str:
        try:
            return PrologixGPIB.find_port()
        except Exception:
            return ""

    def toggle(self):
        if self.app.meter:
            self.app.disconnect()
            self.btn.config(text="Conectar")
            self.status.set("Desconectado")
            return
        try:
            transport = (SimulatedPM6306() if self.sim.get()
                         else PrologixGPIB(self.port.get() or None, self.addr.get()))
            self.app.connect(PM6306(transport))
        except Exception as exc:
            messagebox.showerror("Conexión", str(exc))
            return
        self.btn.config(text="Desconectar")
        self.status.set(self.app.meter.identity)


class SettingsFrame(ttk.LabelFrame):
    def __init__(self, master, app: "CNTFUNGApp"):
        super().__init__(master, text="Ajustes de medida")
        self.app = app
        self.freq = tk.DoubleVar(value=1000.0)
        self.level = tk.DoubleVar(value=1.0)
        self.mode = tk.StringVar(value="PAR")
        ttk.Label(self, text="Frecuencia [Hz]").grid(row=0, column=0, sticky="w")
        ttk.Entry(self, textvariable=self.freq, width=10).grid(row=0, column=1)
        ttk.Label(self, text="Nivel AC [V]").grid(row=1, column=0, sticky="w")
        ttk.Spinbox(self, from_=0.05, to=2.0, increment=0.05, textvariable=self.level,
                    width=8).grid(row=1, column=1)
        ttk.Label(self, text="Circuito").grid(row=2, column=0, sticky="w")
        ttk.Combobox(self, textvariable=self.mode, values=PM6306.MODES, width=7,
                     state="readonly").grid(row=2, column=1)
        ttk.Button(self, text="Aplicar", command=self.apply).grid(row=3, column=0, columnspan=2, sticky="ew", pady=2)

    def apply(self):
        f, v, mode = self.freq.get(), self.level.get(), self.mode.get()

        def job(meter: PM6306):
            meter.set_mode(mode)
            lv = meter.set_level(v)
            fr = meter.set_frequency(f)
            return fr, lv
        self.app.run_job(job, lambda r: (self.freq.set(r[0]), self.level.set(r[1]),
                                         self.app.set_status(f"Aplicado: {r[0]:g} Hz, {r[1]:g} V, {mode}")))

    def load(self, meter: PM6306):
        self.freq.set(meter.frequency)
        self.level.set(meter.level)
        self.mode.set(meter.mode)


class ReadoutFrame(ttk.LabelFrame):
    def __init__(self, master, app: "CNTFUNGApp"):
        super().__init__(master, text="Lectura")
        self.app = app
        self.vars = {}
        for i, (key, (label, _)) in enumerate(LABELS.items()):
            ttk.Label(self, text=label).grid(row=i, column=0, sticky="w")
            var = tk.StringVar(value="---")
            ttk.Label(self, textvariable=var, font=("TkFixedFont", 11, "bold"), width=14,
                      anchor="e").grid(row=i, column=1, sticky="e")
            self.vars[key] = var
        self.auto = tk.BooleanVar(value=False)
        ttk.Button(self, text="Medir", command=self.measure).grid(row=9, column=0, sticky="ew", pady=2)
        ttk.Checkbutton(self, text="Continuo", variable=self.auto,
                        command=self._loop).grid(row=9, column=1, sticky="w")

    def show(self, m: Measurement):
        for key, (_, unit) in LABELS.items():
            self.vars[key].set(eng(getattr(m, key), unit))

    def measure(self):
        self.app.run_job(lambda meter: meter.measure(), self.show)

    def _loop(self):
        if self.auto.get() and self.app.meter and not self.app.sweeping:
            self.measure()
        if self.auto.get():
            self.after(1500, self._loop)


class SweepFrame(ttk.LabelFrame):
    def __init__(self, master, app: "CNTFUNGApp"):
        super().__init__(master, text="Barrido de frecuencia")
        self.app = app
        self.start = tk.DoubleVar(value=50)
        self.stop = tk.DoubleVar(value=1e6)
        self.points = tk.IntVar(value=31)
        self.scale = tk.StringVar(value="log")
        self.y = tk.StringVar(value="current")
        self.level = tk.DoubleVar(value=1.0)
        self.c_theory = tk.DoubleVar(value=10.0)      # nF
        self.show_theory = tk.BooleanVar(value=True)
        self.sweep: FrequencySweep | None = None
        rows = [("Inicio [Hz]", ttk.Entry(self, textvariable=self.start, width=10)),
                ("Fin [Hz]", ttk.Entry(self, textvariable=self.stop, width=10)),
                ("Puntos", ttk.Spinbox(self, from_=2, to=500, textvariable=self.points, width=8)),
                ("Escala", ttk.Combobox(self, textvariable=self.scale, values=("log", "lin"),
                                        width=7, state="readonly")),
                ("Nivel AC [V]", ttk.Entry(self, textvariable=self.level, width=10)),
                ("Graficar", ttk.Combobox(self, textvariable=self.y, values=list(LABELS),
                                          width=11, state="readonly")),
                ("C teórica [nF]", ttk.Entry(self, textvariable=self.c_theory, width=10))]
        for i, (txt, w) in enumerate(rows):
            ttk.Label(self, text=txt).grid(row=i, column=0, sticky="w")
            w.grid(row=i, column=1, sticky="w")
        n = len(rows)
        ttk.Checkbutton(self, text="Superponer curva teórica I = 2πfCV", variable=self.show_theory,
                        command=lambda: app.plot.redraw()).grid(row=n, column=0, columnspan=2, sticky="w")
        for v in (self.y, self.c_theory):
            v.trace_add("write", lambda *_: app.plot.redraw())
        self.btn = ttk.Button(self, text="Iniciar barrido", command=self.toggle)
        self.btn.grid(row=n + 1, column=0, columnspan=2, sticky="ew", pady=2)
        ttk.Button(self, text="Prueba capacitor 10 nF", command=self.capacitor_test).grid(
            row=n + 2, column=0, columnspan=2, sticky="ew")
        ttk.Button(self, text="Guardar CSV…", command=self.save).grid(
            row=n + 3, column=0, columnspan=2, sticky="ew", pady=2)
        self.progress = ttk.Progressbar(self, maximum=1)
        self.progress.grid(row=n + 4, column=0, columnspan=2, sticky="ew", pady=2)

    def capacitor_test(self):
        """Caso de prueba: barrido 50 Hz-1 MHz de la corriente en 10 nF."""
        if self.app.sweeping:
            return
        self.start.set(50); self.stop.set(1e6); self.points.set(31)
        self.scale.set("log"); self.level.set(1.0)
        self.c_theory.set(10.0); self.y.set("current"); self.show_theory.set(True)
        self.toggle()

    def toggle(self):
        if self.app.sweeping:
            if self.sweep:
                self.sweep.stop()
            return
        if not self.app.meter:
            messagebox.showwarning("Barrido", "Conecte primero el instrumento.")
            return
        try:
            self.sweep = FrequencySweep(self.app.meter, self.start.get(), self.stop.get(),
                                        self.points.get(), self.scale.get(), self.level.get())
        except Exception as exc:
            messagebox.showerror("Barrido", str(exc))
            return
        self.app.result = SweepResult()
        self.progress.config(maximum=self.points.get(), value=0)
        self.btn.config(text="Detener")
        self.app.sweeping = True
        threading.Thread(target=self._worker, daemon=True).start()

    def _worker(self):
        try:
            for i, m in enumerate(self.sweep.iter_run()):
                self.app.events.put(("point", (i, m)))
        except Exception as exc:
            self.app.events.put(("error", exc))
        self.app.events.put(("sweep_done", None))

    def on_point(self, i: int, m: Measurement):
        self.app.result.measurements.append(m)
        self.progress.config(value=i + 1)
        self.app.readout.show(m)
        self.app.plot.redraw()

    def on_done(self):
        self.app.sweeping = False
        self.btn.config(text="Iniciar barrido")
        self.progress.config(value=self.progress.cget("maximum"))
        settings = self.app.settings
        self.app.run_job(lambda meter: (meter.frequency, meter.level, meter.mode),
                         lambda r: (settings.freq.set(r[0]), settings.level.set(r[1]),
                                    settings.mode.set(r[2])))
        state = "detenido" if self.sweep and self.sweep.stopped else "terminado"
        msg = f"Barrido {state}: {len(self.app.result)} puntos"
        try:
            fit = fit_capacitor(self.app.result, self.c_theory.get() * 1e-9)
            msg += "  |  " + fit.summary()
        except Exception:
            pass
        self.app.set_status(msg)

    def save(self):
        if not self.app.result or not len(self.app.result):
            messagebox.showinfo("Guardar", "No hay datos de barrido.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                            filetypes=[("CSV", "*.csv")])
        if path:
            self.app.result.save_csv(path)
            self.app.set_status(f"Guardado {path}")


class PlotFrame(ttk.Frame):
    def __init__(self, master, app: "CNTFUNGApp"):
        super().__init__(master)
        self.app = app
        self.fig = Figure(figsize=(7, 5), dpi=100)
        self.ax = self.fig.add_subplot(111)
        self.canvas = FigureCanvasTkAgg(self.fig, master=self)
        NavigationToolbar2Tk(self.canvas, self).update()
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        self.redraw()

    def redraw(self):
        key = self.app.sweep_frame.y.get() if hasattr(self.app, "sweep_frame") else "current"
        label, unit = LABELS[key]
        self.ax.clear()
        self.ax.set_xlabel("Frecuencia [Hz]")
        self.ax.set_ylabel(f"{label} [{unit}]" if unit else label)
        self.ax.grid(True, which="both", alpha=0.3)
        self.ax.set_title("Barrido de frecuencia")
        res = self.app.result
        if res and len(res):
            sf = self.app.sweep_frame
            f, y = res.column("frequency"), res.column(key)
            self.ax.plot(f, y, "o", ms=5, label="Medida")
            if key == "current" and sf.show_theory.get():
                v = res.column("voltage")
                try:
                    c_nom = sf.c_theory.get() * 1e-9
                except (tk.TclError, ValueError):
                    c_nom = 10e-9
                self.ax.plot(f, theoretical_current(f, v, c_nom), "-",
                             label=f"Teoría C = {c_nom * 1e9:g} nF")
                if len(res) >= 2:
                    try:
                        fit = fit_capacitor(res, c_nom)
                        self.ax.plot(f, theoretical_current(f, v, fit.c_fit), "--",
                                     label=f"Ajuste C = {fit.c_fit * 1e9:.3f} nF")
                    except ValueError:
                        pass
                self.ax.set_title("Corriente en el capacitor vs frecuencia")
            self.ax.set_xscale("log")
            if key in ("current", "impedance", "capacitance", "resistance") and np.nanmin(y) > 0:
                self.ax.set_yscale("log")
            self.ax.legend(loc="best")
        else:
            self.ax.text(0.5, 0.5, "Sin datos: inicie un barrido\no la «Prueba capacitor 10 nF»",
                         ha="center", va="center", transform=self.ax.transAxes, color="gray")
        self.fig.tight_layout()
        self.canvas.draw_idle()


class CNTFUNGApp(tk.Tk):
    """Ventana principal."""

    def __init__(self):
        super().__init__()
        self.title("CNTFUNG – Fluke PM6306 RCL")
        self.geometry("1320x720")
        self.minsize(1100, 640)
        self.meter: PM6306 | None = None
        self.server: LabVIEWServer | None = None
        self.result: SweepResult | None = None
        self.sweeping = False
        self.events: queue.Queue = queue.Queue()
        self.status = tk.StringVar(value="Listo")

        # Controles en dos columnas a la izquierda; el área de gráfico ocupa el resto.
        left = ttk.Frame(self, padding=6)
        left.pack(side="left", fill="y")
        col1 = ttk.Frame(left)
        col2 = ttk.Frame(left)
        col1.pack(side="left", fill="y", anchor="n", padx=(0, 4))
        col2.pack(side="left", fill="y", anchor="n")
        self.plot = PlotFrame(self, self)
        self.plot.pack(side="right", fill="both", expand=True)
        self.conn = ConnectionFrame(col1, self)
        self.settings = SettingsFrame(col1, self)
        self.readout = ReadoutFrame(col1, self)
        self.sweep_frame = SweepFrame(col2, self)
        for w in (self.conn, self.settings, self.readout, self.sweep_frame):
            w.pack(fill="x", pady=3)
        self.srv_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(col2, text="Servidor LabVIEW (TCP 5025)", variable=self.srv_var,
                        command=self.toggle_server).pack(anchor="w", pady=4)
        ttk.Label(self, textvariable=self.status, relief="sunken", anchor="w").pack(
            side="bottom", fill="x", before=self.plot)
        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self.after(100, self._poll_events)

    # --- conexión ------------------------------------------------------------
    def connect(self, meter: PM6306):
        self.meter = meter
        self.settings.load(meter)
        self.set_status(f"Conectado a {meter.identity} en {meter.transport.port}")

    def disconnect(self):
        if self.sweeping and self.sweep_frame.sweep:
            self.sweep_frame.sweep.stop()
        self.srv_var.set(False)
        self.toggle_server()
        if self.meter:
            self.meter.close()
        self.meter = None

    def toggle_server(self):
        if self.srv_var.get():
            if not self.meter:
                self.srv_var.set(False)
                messagebox.showwarning("LabVIEW", "Conecte primero el instrumento.")
                return
            # Solo este computador: el servidor no tiene contraseña y acepta RAW
            self.server = LabVIEWServer(self.meter, host="127.0.0.1")
            self.server.start_background()
            self.set_status("Servidor LabVIEW escuchando en 127.0.0.1:5025")
        elif self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None
            self.set_status("Servidor LabVIEW detenido")

    # --- trabajos en segundo plano (no bloquear la GUI) -------------------------
    def run_job(self, func, on_result=None):
        if not self.meter:
            messagebox.showwarning("CNTFUNG", "Conecte primero el instrumento.")
            return
        meter = self.meter

        def worker():
            try:
                self.events.put(("result", (on_result, func(meter))))
            except Exception as exc:
                self.events.put(("error", exc))
        threading.Thread(target=worker, daemon=True).start()

    def _poll_events(self):
        try:
            while True:
                kind, data = self.events.get_nowait()
                if kind == "result" and data[0]:
                    data[0](data[1])
                elif kind == "point":
                    self.sweep_frame.on_point(*data)
                elif kind == "sweep_done":
                    self.sweep_frame.on_done()
                elif kind == "error":
                    self.set_status(f"Error: {data}")
                    messagebox.showerror("CNTFUNG", str(data))
        except queue.Empty:
            pass
        self.after(100, self._poll_events)

    def set_status(self, text: str):
        self.status.set(text)

    def on_close(self):
        try:
            self.disconnect()
        finally:
            self.destroy()


def main():
    CNTFUNGApp().mainloop()


if __name__ == "__main__":
    main()
