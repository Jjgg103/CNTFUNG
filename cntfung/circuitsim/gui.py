"""Interfaz gráfica (Tkinter + Matplotlib) del simulador de circuitos equivalentes.

Distribución de la ventana::

    ┌──────────── panel izquierdo ────────────┬──────── panel derecho ────────┐
    │ [Circuito] [Datos y ajuste] [Simulación] │ Vista: [Resumen ▾]            │
    │  preset, expresión, esquema,             │                               │
    │  tabla de parámetros con deslizadores    │  curva experimental (puntos)  │
    │  ...                                     │  + curva teórica (línea)      │
    └──────────────────────────────────────────┴───────────────────────────────┘
    barra de estado

Clases:

* :class:`CircuitSimulatorApp`: ventana principal; guarda el estado (circuito,
  datos, rango de ajuste) y coordina los paneles.
* :class:`CircuitTab`, :class:`DataFitTab`, :class:`SimulationTab`: pestañas
  del panel izquierdo.
* :class:`ParameterTable` / :class:`ParameterRow`: edición de parámetros.
* :class:`PlotPanel`: panel derecho con el gráfico.
* :class:`ModelComparisonDialog`: ajusta varios circuitos y los ordena por AIC.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import numpy as np
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk
from matplotlib.figure import Figure

from .elements import Parameter
from .engine import EngenieClient, EngenieError, EngineResult, RankedModel
from .fitting import WEIGHTINGS, CircuitFitter, FitResult, compare_models
from .model import EquivalentCircuit
from .parser import CircuitSyntaxError
from .plotting import VIEWS, SpectrumPlotter
from .schematic import SchematicRenderer
from .spectrum import ImpedanceSpectrum
from .units import eng, parse_value

if os.environ.get("CNTFUNG_HOME"):          # paquete de Windows (lo fija CNTFUNG.exe / Simulador.exe)
    PROJECT_ROOT = Path(os.environ["CNTFUNG_HOME"]).resolve()
else:
    PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PRESET = "Hongo E4 (medido)"
CANDIDATES = [
    "p(C1,R1)",
    "p(C1,Q1)",
    "p(Cinf,Rp,R1-C1)",
    "Rs-p(Cinf,Q1)",
    "p(Cinf,Rp,Q1)",
    "Rs-p(Cinf,Rp,Q1)",
    "Rs-p(Cinf,Rp,R1-Q1)",
]
HELP_TEXT = """Notación de circuitos

  R1, C2, L1, Q1, W1   elementos (letra + identificador único)
  A-B                  A en serie con B
  p(A,B,C)             A, B y C en paralelo

Elementos
  R  resistencia        Z = R
  C  capacitor          Z = 1/(jωC)
  L  inductor           Z = jωL
  Q  CPE                Z = 1/(Q·(jω)ⁿ)   parámetros Q1.Q y Q1.n
  W  Warburg            Z = σ(1−j)/√ω

Ejemplos
  p(C1,R1)             capacitor con fuga
  Rs-p(Cinf,Rp,Q1)     circuito del hongo E4
  R0-p(C1,R1-W1)       Randles (electrodo/electrolito)

Valores: se aceptan prefijos SI: 14.2p, 170M, 3.2k, 1e-10."""


# --------------------------------------------------------------------------- #
#  Tabla de parámetros
# --------------------------------------------------------------------------- #
class ParameterRow:
    """Fila de la tabla: nombre, valor, unidad, deslizador, fijo y ± error."""

    SPAN = 1.5   # décadas a cada lado en el deslizador de magnitudes log

    def __init__(self, table: "ParameterTable", param: Parameter, row: int):
        self.table, self.param = table, param
        f = table.inner
        self.value_var = tk.StringVar()
        self.fixed_var = tk.BooleanVar(value=param.fixed)
        self.err_var = tk.StringVar()
        self.slider_var = tk.DoubleVar()

        ttk.Label(f, text=param.name, font=("TkDefaultFont", 9, "bold")).grid(row=row, column=0, sticky="w", padx=(0, 4))
        self.entry = ttk.Entry(f, textvariable=self.value_var, width=11, justify="right")
        self.entry.grid(row=row, column=1, sticky="ew")
        self.entry.bind("<Return>", self._commit)
        self.entry.bind("<FocusOut>", self._commit)
        ttk.Label(f, text=param.unit, width=6).grid(row=row, column=2, sticky="w", padx=2)
        ttk.Checkbutton(f, text="fijo", variable=self.fixed_var, command=self._toggle_fixed).grid(
            row=row, column=3, sticky="w")
        self.scale = ttk.Scale(f, variable=self.slider_var, orient="horizontal", length=110,
                               command=self._slide)
        self.scale.grid(row=row + 1, column=0, columnspan=3, sticky="ew", pady=(0, 6))
        self.scale.bind("<ButtonRelease-1>", lambda e: self.recenter())
        ttk.Label(f, textvariable=self.err_var, foreground="gray").grid(row=row + 1, column=3, sticky="w")
        self.refresh()

    # -- sincronización widget <-> parámetro ---------------------------------
    @staticmethod
    def format_value(p: Parameter) -> str:
        """Valor con prefijo SI pero sin la unidad (que va en su propia columna)."""
        if not p.unit:
            return f"{p.value:.5g}"
        text = eng(p.value, p.unit, 5)
        return text[: -len(p.unit)].strip() if text.endswith(p.unit) else text

    def refresh(self) -> None:
        p = self.param
        self.value_var.set(self.format_value(p))
        err = p.stderr
        self.err_var.set(f"± {100 * err / abs(p.value):.2g} %" if math.isfinite(err) and p.value else "")
        self.recenter()

    def recenter(self) -> None:
        p = self.param
        if p.log_scale:
            c = math.log10(max(p.value, 1e-300))
            self.scale.configure(from_=c - self.SPAN, to=c + self.SPAN)
            self.slider_var.set(c)
        else:
            self.scale.configure(from_=p.lower, to=p.upper)
            self.slider_var.set(p.value)

    def _slide(self, _=None) -> None:
        v = self.slider_var.get()
        p = self.param
        p.value = p.clip(10 ** v if p.log_scale else v)
        p.stderr = float("nan")
        self.value_var.set(self.format_value(p))
        self.err_var.set("")
        self.table.changed()

    def _commit(self, _=None) -> None:
        p = self.param
        try:
            v = parse_value(self.value_var.get())
        except ValueError:
            self.refresh()
            return
        if not math.isclose(v, p.value, rel_tol=1e-9):
            p.value = p.clip(v)
            p.stderr = float("nan")
            self.table.changed()
        self.refresh()

    def _toggle_fixed(self) -> None:
        self.param.fixed = self.fixed_var.get()


class ParameterTable(ttk.LabelFrame):
    """Tabla con una :class:`ParameterRow` por parámetro del circuito."""

    def __init__(self, master, on_change):
        super().__init__(master, text="Parámetros", padding=6)
        self.on_change = on_change
        self.inner = ttk.Frame(self)
        self.inner.pack(fill="both", expand=True)
        self.inner.columnconfigure(1, weight=1)
        self.rows: list[ParameterRow] = []

    def rebuild(self, circuit: EquivalentCircuit) -> None:
        for w in self.inner.winfo_children():
            w.destroy()
        self.rows = [ParameterRow(self, p, 2 * i) for i, p in enumerate(circuit.parameters)]

    def refresh(self) -> None:
        for r in self.rows:
            r.refresh()

    def changed(self) -> None:
        self.on_change()


# --------------------------------------------------------------------------- #
#  Pestañas del panel izquierdo
# --------------------------------------------------------------------------- #
class CircuitTab(ttk.Frame):
    """Pestaña «Circuito»: predefinidos, expresión, esquema y parámetros."""

    def __init__(self, master, app: "CircuitSimulatorApp"):
        super().__init__(master, padding=6)
        self.app = app
        self.preset_var = tk.StringVar()
        self.expr_var = tk.StringVar()
        self.desc_var = tk.StringVar()

        top = ttk.LabelFrame(self, text="Circuito equivalente", padding=6)
        top.pack(fill="x")
        ttk.Label(top, text="Predefinido").grid(row=0, column=0, sticky="w")
        self.presets = EquivalentCircuit.presets()
        cb = ttk.Combobox(top, textvariable=self.preset_var, values=list(self.presets), state="readonly")
        cb.grid(row=0, column=1, columnspan=2, sticky="ew", pady=2)
        cb.bind("<<ComboboxSelected>>", lambda e: app.load_preset(self.preset_var.get()))

        ttk.Label(top, text="Expresión").grid(row=1, column=0, sticky="w")
        e = ttk.Entry(top, textvariable=self.expr_var, font=("TkFixedFont", 10))
        e.grid(row=1, column=1, sticky="ew", pady=2)
        e.bind("<Return>", lambda ev: self.apply_expression())
        ttk.Button(top, text="Aplicar", command=self.apply_expression, width=8).grid(row=1, column=2, padx=(4, 0))
        ttk.Label(top, textvariable=self.desc_var, wraplength=340, foreground="gray",
                  justify="left").grid(row=2, column=0, columnspan=3, sticky="w")
        top.columnconfigure(1, weight=1)

        self.canvas = tk.Canvas(self, height=170, background="white", highlightthickness=1,
                                highlightbackground="#ccc")
        self.canvas.pack(fill="x", pady=6)
        self.canvas.bind("<Configure>", lambda e: self.draw_schematic())
        self.renderer = SchematicRenderer(self.canvas)

        self.table = ParameterTable(self, app.on_parameters_changed)
        self.table.pack(fill="both", expand=True)

    def apply_expression(self) -> None:
        expr = self.expr_var.get().strip()
        if expr == self.app.circuit.expression:
            return
        try:
            new = EquivalentCircuit(expr)
        except (CircuitSyntaxError, ValueError) as exc:
            messagebox.showerror("Expresión no válida", str(exc), parent=self)
            return
        # conserva los valores de los parámetros con el mismo nombre
        old = self.app.circuit.values()
        if self.app.exp is not None:
            new.guess_from(self.app.exp, self.app.fmin)
        new.set_values({k: v for k, v in old.items() if k in new.values()})
        self.app.set_circuit(new)

    def show(self, circuit: EquivalentCircuit) -> None:
        self.expr_var.set(circuit.expression)
        self.desc_var.set(circuit.description)
        if circuit.name in self.presets:
            self.preset_var.set(circuit.name)
        self.table.rebuild(circuit)
        self.draw_schematic()

    def draw_schematic(self) -> None:
        self.renderer.render(self.app.circuit.root)


class DataFitTab(ttk.Frame):
    """Pestaña «Datos y ajuste»: CSV experimental, rango y ajuste CNLS."""

    def __init__(self, master, app: "CircuitSimulatorApp"):
        super().__init__(master, padding=6)
        self.app = app
        self.file_var = tk.StringVar(value="(sin datos)")
        self.info_var = tk.StringVar()
        self.fmin_var = tk.StringVar(value="100")
        self.fmax_var = tk.StringVar(value="")
        self.excluded_var = tk.BooleanVar(value=True)
        self.weight_var = tk.StringVar(value=WEIGHTINGS["modulus"])
        self.starts_var = tk.IntVar(value=12)

        d = ttk.LabelFrame(self, text="Datos experimentales (CSV del PM6306)", padding=6)
        d.pack(fill="x")
        ttk.Button(d, text="Abrir CSV…", command=app.ask_open_data).grid(row=0, column=0, sticky="w")
        ttk.Button(d, text="Quitar", command=app.clear_data).grid(row=0, column=1, sticky="w", padx=4)
        ttk.Label(d, textvariable=self.file_var, wraplength=330, font=("TkDefaultFont", 9, "bold")).grid(
            row=1, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Label(d, textvariable=self.info_var, foreground="gray", wraplength=330, justify="left").grid(
            row=2, column=0, columnspan=4, sticky="w")
        ttk.Label(d, text="f mín (Hz)").grid(row=3, column=0, sticky="w", pady=(6, 0))
        e1 = ttk.Entry(d, textvariable=self.fmin_var, width=10)
        e1.grid(row=3, column=1, sticky="w", pady=(6, 0))
        ttk.Label(d, text="f máx (Hz)").grid(row=4, column=0, sticky="w")
        e2 = ttk.Entry(d, textvariable=self.fmax_var, width=10)
        e2.grid(row=4, column=1, sticky="w")
        for e in (e1, e2):
            e.bind("<Return>", lambda ev: self.apply_range())
            e.bind("<FocusOut>", lambda ev: self.apply_range())
        ttk.Checkbutton(d, text="Mostrar puntos descartados", variable=self.excluded_var,
                        command=app.redraw).grid(row=5, column=0, columnspan=3, sticky="w", pady=(4, 0))

        f = ttk.LabelFrame(self, text="Ajuste (mínimos cuadrados complejos)", padding=6)
        f.pack(fill="x", pady=6)
        ttk.Label(f, text="Ponderación").grid(row=0, column=0, sticky="w")
        ttk.Combobox(f, textvariable=self.weight_var, values=list(WEIGHTINGS.values()),
                     state="readonly", width=16).grid(row=0, column=1, sticky="w")
        ttk.Label(f, text="Arranques").grid(row=1, column=0, sticky="w")
        ttk.Spinbox(f, from_=1, to=50, textvariable=self.starts_var, width=5).grid(row=1, column=1, sticky="w")
        bar = ttk.Frame(f)
        bar.grid(row=2, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        self.btn_guess = ttk.Button(bar, text="Estimar iniciales", command=app.guess_initial)
        self.btn_guess.pack(side="left")
        self.btn_fit = ttk.Button(bar, text="Ajustar", command=app.run_fit)
        self.btn_fit.pack(side="left", padx=4)
        ttk.Button(bar, text="Comparar modelos…", command=app.open_comparison).pack(side="left")
        self.btn_engine = ttk.Button(f, text="▶  Implementar (motor Engenie: identificar circuito)",
                                     style="Accent.TButton", command=app.run_engine)
        self.btn_engine.grid(row=3, column=0, columnspan=3, sticky="ew", pady=(6, 0))

        r = ttk.LabelFrame(self, text="Resultado", padding=6)
        r.pack(fill="both", expand=True)
        self.text = tk.Text(r, height=18, width=46, font=("TkFixedFont", 9), wrap="none",
                            relief="flat", background="#fafafa")
        self.text.pack(fill="both", expand=True)

    @property
    def weighting(self) -> str:
        label = self.weight_var.get()
        return next(k for k, v in WEIGHTINGS.items() if v == label)

    def apply_range(self) -> None:
        try:
            fmin = parse_value(self.fmin_var.get()) if self.fmin_var.get().strip() else 0.0
            fmax = parse_value(self.fmax_var.get()) if self.fmax_var.get().strip() else np.inf
        except ValueError as exc:
            messagebox.showerror("Rango", str(exc), parent=self)
            return
        if (fmin, fmax) != (self.app.fmin, self.app.fmax):
            self.app.fmin, self.app.fmax = fmin, fmax
            self.app.update_data_info()
            self.app.redraw()

    def show_range(self, fmin: float, fmax: float) -> None:
        self.fmin_var.set(f"{fmin:g}" if fmin else "")
        self.fmax_var.set(f"{fmax:g}" if np.isfinite(fmax) else "")

    def show_report(self, text: str) -> None:
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.configure(state="disabled")

    def set_busy(self, busy: bool) -> None:
        for b in (self.btn_fit, self.btn_guess):
            b.configure(state="disabled" if busy else "normal")


class SimulationTab(ttk.Frame):
    """Pestaña «Simulación»: rango de frecuencias de la curva teórica y exportación."""

    def __init__(self, master, app: "CircuitSimulatorApp"):
        super().__init__(master, padding=6)
        self.app = app
        self.auto_var = tk.BooleanVar(value=True)
        self.fstart_var = tk.StringVar(value="50")
        self.fstop_var = tk.StringVar(value="1M")
        self.points_var = tk.IntVar(value=400)
        self.probe_var = tk.StringVar(value="1k")
        self.probe_out = tk.StringVar()

        s = ttk.LabelFrame(self, text="Curva teórica", padding=6)
        s.pack(fill="x")
        ttk.Checkbutton(s, text="Usar el rango de los datos experimentales", variable=self.auto_var,
                        command=app.redraw).grid(row=0, column=0, columnspan=2, sticky="w")
        for i, (lbl, var) in enumerate([("f inicial (Hz)", self.fstart_var), ("f final (Hz)", self.fstop_var)]):
            ttk.Label(s, text=lbl).grid(row=i + 1, column=0, sticky="w")
            e = ttk.Entry(s, textvariable=var, width=10)
            e.grid(row=i + 1, column=1, sticky="w")
            e.bind("<Return>", lambda ev: app.redraw())
        ttk.Label(s, text="Puntos").grid(row=3, column=0, sticky="w")
        ttk.Spinbox(s, from_=10, to=5000, textvariable=self.points_var, width=8,
                    command=app.redraw).grid(row=3, column=1, sticky="w")
        ttk.Button(s, text="Exportar curva teórica CSV…", command=app.export_model).grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))

        p = ttk.LabelFrame(self, text="Evaluar en una frecuencia", padding=6)
        p.pack(fill="x", pady=6)
        ttk.Label(p, text="f (Hz)").grid(row=0, column=0, sticky="w")
        e = ttk.Entry(p, textvariable=self.probe_var, width=10)
        e.grid(row=0, column=1, sticky="w")
        e.bind("<Return>", lambda ev: self.probe())
        ttk.Button(p, text="Calcular", command=self.probe).grid(row=0, column=2, padx=4)
        ttk.Label(p, textvariable=self.probe_out, font=("TkFixedFont", 9), justify="left").grid(
            row=1, column=0, columnspan=3, sticky="w", pady=(4, 0))

        ttk.Label(self, text=HELP_TEXT, font=("TkFixedFont", 8), justify="left",
                  foreground="#444").pack(fill="x", pady=6)

    def frequencies(self) -> np.ndarray:
        exp = self.app.exp
        n = max(10, int(self.points_var.get() or 400))
        if self.auto_var.get() and exp is not None:
            f0, f1 = exp.frequency.min(), exp.frequency.max()
        else:
            try:
                f0, f1 = parse_value(self.fstart_var.get()), parse_value(self.fstop_var.get())
            except ValueError:
                f0, f1 = 50.0, 1e6
        f0, f1 = max(min(f0, f1), 1e-6), max(f0, f1)
        return np.logspace(math.log10(f0), math.log10(f1), n)

    def probe(self) -> None:
        try:
            f = parse_value(self.probe_var.get())
        except ValueError:
            self.probe_out.set("frecuencia no válida")
            return
        s = ImpedanceSpectrum.from_circuit(self.app.circuit, [f])
        self.probe_out.set(
            f"|Z| = {eng(s.modulus[0], 'Ω')}   fase = {s.phase[0]:.2f}°\n"
            f"Cp  = {eng(s.cp[0], 'F')}   Rp = {eng(s.rp[0], 'Ω')}\n"
            f"Cs  = {eng(s.cs[0], 'F')}   Rs = {eng(s.rs[0], 'Ω')}\n"
            f"D   = {s.dissipation[0]:.4g}")


class EngineTab(ttk.Frame):
    """Pestaña «Motor Engenie»: opciones del motor C++, botón Implementar y bitácora."""

    CRITERIA = {"BIC (recomendado)": "bic", "AICc": "aicc", "AIC": "aic"}
    MODES = {"Completa (R, C, L, CPE, Warburg)": "full", "Classic (solo RLC)": "classic"}

    def __init__(self, master, app: "CircuitSimulatorApp"):
        super().__init__(master, padding=6)
        self.app = app
        self.criterion_var = tk.StringVar(value=next(iter(self.CRITERIA)))
        self.mode_var = tk.StringVar(value=next(iter(self.MODES)))
        self.depth_var = tk.IntVar(value=2)
        self.beam_var = tk.IntVar(value=4)
        self.maxp_var = tk.IntVar(value=8)
        self.starts_var = tk.IntVar(value=8)
        self.kk_var = tk.BooleanVar(value=True)
        self.area_var = tk.StringVar(value="")
        self.gap_var = tk.StringVar(value="")
        self.status_var = tk.StringVar()

        o = ttk.LabelFrame(self, text="Búsqueda del circuito equivalente", padding=6)
        o.pack(fill="x")
        ttk.Label(o, text="Criterio").grid(row=0, column=0, sticky="w")
        ttk.Combobox(o, textvariable=self.criterion_var, values=list(self.CRITERIA), state="readonly",
                     width=16).grid(row=0, column=1, sticky="w")
        rows = [("Generaciones de mutación", self.depth_var, 0, 5),
                ("Modelos mutados por generación", self.beam_var, 1, 12),
                ("Máximo de parámetros", self.maxp_var, 1, 14),
                ("Arranques por ajuste", self.starts_var, 1, 30)]
        for i, (lbl, var, lo, hi) in enumerate(rows, start=1):
            ttk.Label(o, text=lbl).grid(row=i, column=0, sticky="w")
            ttk.Spinbox(o, from_=lo, to=hi, textvariable=var, width=5).grid(row=i, column=1, sticky="w")
        ttk.Checkbutton(o, text="Validar Kramers-Kronig y excluir puntos que lo violan",
                        variable=self.kk_var).grid(row=5, column=0, columnspan=2, sticky="w", pady=(4, 0))
        ttk.Label(o, text="Versión del motor").grid(row=6, column=0, sticky="w", pady=(4, 0))
        ttk.Combobox(o, textvariable=self.mode_var, values=list(self.MODES), state="readonly",
                     width=28).grid(row=6, column=1, sticky="w", pady=(4, 0))

        g = ttk.LabelFrame(self, text="Geometría de la celda (opcional → εr, σ)", padding=6)
        g.pack(fill="x", pady=6)
        ttk.Label(g, text="Área de placa (mm²)").grid(row=0, column=0, sticky="w")
        ttk.Entry(g, textvariable=self.area_var, width=10).grid(row=0, column=1, sticky="w")
        ttk.Label(g, text="Separación (mm)").grid(row=1, column=0, sticky="w")
        ttk.Entry(g, textvariable=self.gap_var, width=10).grid(row=1, column=1, sticky="w")
        ttk.Label(g, text="p. ej. 784 mm² (28×28) y 0.11 mm", foreground="gray").grid(
            row=2, column=0, columnspan=2, sticky="w")

        b = ttk.Frame(self)
        b.pack(fill="x")
        self.btn_run = ttk.Button(b, text="▶  Implementar", style="Accent.TButton", command=app.run_engine)
        self.btn_run.pack(side="left", fill="x", expand=True)
        self.btn_build = ttk.Button(b, text="Compilar motor", command=app.build_engine)
        self.btn_build.pack(side="left", padx=(6, 0))
        self.progress = ttk.Progressbar(self, mode="determinate", maximum=1)
        self.progress.pack(fill="x", pady=(6, 0))
        ttk.Label(self, textvariable=self.status_var, foreground="gray", wraplength=340).pack(fill="x")

        lg = ttk.LabelFrame(self, text="Bitácora del motor", padding=4)
        lg.pack(fill="both", expand=True, pady=(6, 0))
        self.log = tk.Text(lg, height=10, font=("TkFixedFont", 8), wrap="word", relief="flat",
                           background="#fafafa")
        self.log.pack(fill="both", expand=True)
        self.refresh_engine_status()

    def refresh_engine_status(self) -> None:
        from .engine import EngenieClient
        b = EngenieClient.find_binary()
        self.status_var.set(f"Motor: {b}" if b else "Motor no compilado: se compilará al pulsar Implementar.")

    def options(self) -> dict:
        opts = {"mode": self.MODES[self.mode_var.get()],
                "criterion": self.CRITERIA[self.criterion_var.get()],
                "search_depth": int(self.depth_var.get()), "beam_width": int(self.beam_var.get()),
                "max_params": int(self.maxp_var.get()), "starts": int(self.starts_var.get()),
                "kk_validation": bool(self.kk_var.get()), "exclude_kk_outliers": bool(self.kk_var.get())}
        return opts

    def geometry(self) -> dict | None:
        try:
            area = parse_value(self.area_var.get()) * 1e-6 if self.area_var.get().strip() else 0
            gap = parse_value(self.gap_var.get()) * 1e-3 if self.gap_var.get().strip() else 0
        except ValueError:
            return None
        return {"area_m2": area, "gap_m": gap} if area > 0 and gap > 0 else None

    def append_log(self, text: str) -> None:
        self.log.insert("end", text + "\n")
        self.log.see("end")

    def set_busy(self, busy: bool) -> None:
        for w in (self.btn_run, self.btn_build, self.app.data_tab.btn_engine):
            w.configure(state="disabled" if busy else "normal")
        if not busy:
            self.progress.configure(value=0)


class EngineResultDialog(tk.Toplevel):
    """Resultado del motor: validación KK, ranking de circuitos e interpretación física."""

    COLS = ("rank", "expr", "k", "delta", "z", "phase", "cp", "id")
    HEAD = ("#", "Circuito", "k", "Δ", "|Z| %", "fase °", "Cp %", "identificable")

    def __init__(self, app: "CircuitSimulatorApp", result):
        super().__init__(app)
        self.app, self.result = app, result
        self.title("Motor Engenie: circuito equivalente identificado")
        self.geometry("1040x640")
        self.models = result.ranking

        crit = result.raw.get("criterion", "bic").upper()
        ttk.Label(self, padding=(8, 6), font=("TkDefaultFont", 11, "bold"),
                  text=f"Mejor circuito: {result.best.expression}").pack(fill="x")
        ttk.Label(self, padding=(8, 0), foreground="gray",
                  text=f"{result.raw.get('evaluated', 0)} circuitos evaluados en {result.elapsed_ms / 1000:.2f} s · "
                       f"ordenados por {crit} (Δ = diferencia con el primero; el elegido es el mejor "
                       f"identificable, con parsimonia Δ < 2). Doble clic para cargar otro.").pack(fill="x")

        body = ttk.PanedWindow(self, orient="vertical")
        body.pack(fill="both", expand=True, padx=8, pady=6)
        top = ttk.Frame(body)
        self.tree = ttk.Treeview(top, columns=self.COLS, show="headings", height=9)
        widths = (36, 300, 36, 60, 70, 70, 70, 100)
        for c, h, w in zip(self.COLS, self.HEAD, widths):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=w, anchor="w" if c == "expr" else "center")
        best_expr = result.best.expression
        for i, m in enumerate(self.models):
            e = m.errors
            tag = ("best",) if m.expression == best_expr else (() if m.identifiable else ("bad",))
            self.tree.insert("", "end", iid=str(i), tags=tag, values=(
                m.rank, m.expression, m.n_params, f"{m.delta:.1f}", f"{e.get('modulus_pct', 0):.2f}",
                f"{e.get('phase_deg', 0):.2f}", f"{e.get('cp_pct', 0):.2f}", "sí" if m.identifiable else "no"))
        self.tree.tag_configure("best", background="#d8f0d8")
        self.tree.tag_configure("bad", foreground="#999")
        self.tree.bind("<Double-1>", self._load_selected)
        sb = ttk.Scrollbar(top, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        body.add(top, weight=1)

        txt = tk.Text(body, font=("TkFixedFont", 9), wrap="word", relief="flat", background="#fafafa")
        txt.insert("1.0", result.report())
        txt.configure(state="disabled")
        body.add(txt, weight=2)

        bar = ttk.Frame(self, padding=8)
        bar.pack(fill="x")
        ttk.Button(bar, text="Cargar seleccionado en el simulador", command=self._load_selected).pack(side="left")
        ttk.Button(bar, text="Guardar respuesta JSON…", command=self._save_json).pack(side="left", padx=6)
        ttk.Button(bar, text="Cerrar", command=self.destroy).pack(side="right")

    def _load_selected(self, _=None) -> None:
        sel = self.tree.selection()
        if sel:
            m = self.models[int(sel[0])]
            self.app.load_engine_model(m, self.result)

    def _save_json(self) -> None:
        path = filedialog.asksaveasfilename(parent=self, title="Guardar respuesta del motor",
                                            defaultextension=".json", filetypes=[("JSON", "*.json")],
                                            initialdir=PROJECT_ROOT / "data")
        if path:
            Path(path).write_text(json.dumps(self.result.raw, indent=2, ensure_ascii=False), encoding="utf-8")


# --------------------------------------------------------------------------- #
#  Panel derecho
# --------------------------------------------------------------------------- #
class PlotPanel(ttk.Frame):
    """Gráfico experimental vs. teórico con selector de vista y barra de Matplotlib."""

    def __init__(self, master, app: "CircuitSimulatorApp"):
        super().__init__(master, padding=(6, 6, 6, 0))
        self.app = app
        self.view_var = tk.StringVar(value=next(iter(VIEWS)))
        top = ttk.Frame(self)
        top.pack(fill="x")
        ttk.Label(top, text="Vista").pack(side="left")
        cb = ttk.Combobox(top, textvariable=self.view_var, values=list(VIEWS), state="readonly", width=32)
        cb.pack(side="left", padx=6)
        cb.bind("<<ComboboxSelected>>", lambda e: self.change_view())

        self.figure = Figure(figsize=(8, 6), dpi=100)
        self.plotter = SpectrumPlotter(self.figure)
        self.canvas = FigureCanvasTkAgg(self.figure, master=self)
        self.canvas.get_tk_widget().pack(fill="both", expand=True)
        tb = NavigationToolbar2Tk(self.canvas, self, pack_toolbar=False)
        tb.update()
        tb.pack(fill="x")

    def change_view(self) -> None:
        self.plotter.set_view(self.view_var.get())
        self.app.redraw()

    def draw(self, exp, mask, model, model_at_exp, show_excluded, title) -> None:
        self.plotter.draw(exp, mask, model, model_at_exp, show_excluded, title)
        self.canvas.draw_idle()


# --------------------------------------------------------------------------- #
#  Comparación de modelos
# --------------------------------------------------------------------------- #
class ModelComparisonDialog(tk.Toplevel):
    """Ajusta varios circuitos candidatos y los muestra ordenados por AIC."""

    COLS = ("expr", "k", "chi2", "aic", "z", "phase", "cp", "d")
    HEAD = ("Circuito", "k", "χ²/gl", "AIC", "|Z|", "fase", "Cp", "D")

    def __init__(self, app: "CircuitSimulatorApp"):
        super().__init__(app)
        self.app = app
        self.title("Comparar circuitos equivalentes")
        self.geometry("980x420")
        self.results: list[FitResult] = []
        self.queue: queue.Queue = queue.Queue()

        ttk.Label(self, text="Candidatos (uno por línea). Menor AIC = mejor compromiso entre "
                             "ajuste y número de parámetros. Doble clic para cargar.",
                  padding=6).pack(fill="x")
        body = ttk.Frame(self, padding=6)
        body.pack(fill="both", expand=True)
        self.cand = tk.Text(body, width=26, font=("TkFixedFont", 10))
        self.cand.insert("1.0", "\n".join(CANDIDATES))
        self.cand.pack(side="left", fill="y")
        self.tree = ttk.Treeview(body, columns=self.COLS, show="headings")
        for c, h in zip(self.COLS, self.HEAD):
            self.tree.heading(c, text=h)
            self.tree.column(c, width=190 if c == "expr" else 70, anchor="w" if c == "expr" else "e")
        self.tree.pack(side="left", fill="both", expand=True, padx=(6, 0))
        self.tree.bind("<Double-1>", self._load_selected)
        bar = ttk.Frame(self, padding=6)
        bar.pack(fill="x")
        self.btn = ttk.Button(bar, text="Ajustar todos", command=self.run)
        self.btn.pack(side="left")
        ttk.Button(bar, text="Cargar seleccionado", command=self._load_selected).pack(side="left", padx=6)
        self.status = tk.StringVar()
        ttk.Label(bar, textvariable=self.status, foreground="gray").pack(side="left", padx=6)

    def run(self) -> None:
        exprs = [l.strip() for l in self.cand.get("1.0", "end").splitlines() if l.strip()]
        exp, fmin, w = self.app.exp, self.app.fmin, self.app.data_tab.weighting
        self.btn.configure(state="disabled")
        self.status.set("Ajustando…")
        threading.Thread(target=lambda: self.queue.put(compare_models(exp, exprs, fmin, w)),
                         daemon=True).start()
        self.after(100, self._poll)

    def _poll(self) -> None:
        try:
            self.results = self.queue.get_nowait()
        except queue.Empty:
            self.after(100, self._poll)
            return
        self.tree.delete(*self.tree.get_children())
        for i, r in enumerate(self.results):
            e = r.errors
            self.tree.insert("", "end", iid=str(i), values=(
                r.circuit.expression, r.n_params, f"{r.reduced_chi2:.2e}", f"{r.aic:.1f}",
                e["|Z|"], e["fase"], e["Cp"], e["D"]))
        self.btn.configure(state="normal")
        self.status.set(f"{len(self.results)} modelos ajustados")

    def _load_selected(self, _=None) -> None:
        sel = self.tree.selection()
        if sel:
            self.app.apply_fit(self.results[int(sel[0])])


# --------------------------------------------------------------------------- #
#  Ventana principal
# --------------------------------------------------------------------------- #
class CircuitSimulatorApp(tk.Tk):
    """Ventana principal del simulador de circuitos equivalentes."""

    def __init__(self):
        super().__init__()
        self.title("CNTFUNG · Simulador de circuitos equivalentes")
        self.geometry("1320x820")
        self.minsize(980, 620)

        self.circuit = EquivalentCircuit("p(C1,R1)")
        self.exp: ImpedanceSpectrum | None = None
        self.fmin, self.fmax = 100.0, np.inf
        self.last_fit: FitResult | EngineResult | None = None
        self._redraw_job = None
        self._fit_queue: queue.Queue = queue.Queue()
        self._engine_queue: queue.Queue = queue.Queue()
        self.engine = EngenieClient()
        style = ttk.Style(self)
        style.configure("Accent.TButton", font=("TkDefaultFont", 10, "bold"), padding=(8, 5))
        self.status_var = tk.StringVar(value="Listo")

        self._build_menu()
        paned = ttk.PanedWindow(self, orient="horizontal")
        paned.pack(fill="both", expand=True)
        left = ttk.Notebook(paned, width=390)
        self.circuit_tab = CircuitTab(left, self)
        self.data_tab = DataFitTab(left, self)
        self.sim_tab = SimulationTab(left, self)
        left.add(self.circuit_tab, text="Circuito")
        left.add(self.data_tab, text="Datos y ajuste")
        self.engine_tab = EngineTab(left, self)
        left.add(self.sim_tab, text="Simulación")
        left.add(self.engine_tab, text="Motor Engenie")
        self.notebook = left
        self.plot = PlotPanel(paned, self)
        paned.add(left, weight=0)
        paned.add(self.plot, weight=1)
        ttk.Label(self, textvariable=self.status_var, relief="sunken", anchor="w",
                  padding=(6, 2)).pack(fill="x", side="bottom")

    def _build_menu(self) -> None:
        m = tk.Menu(self)
        fm = tk.Menu(m, tearoff=False)
        fm.add_command(label="Abrir datos CSV…", command=self.ask_open_data, accelerator="Ctrl+O")
        fm.add_command(label="Abrir circuito…", command=self.ask_open_circuit)
        fm.add_command(label="Guardar circuito…", command=self.ask_save_circuit, accelerator="Ctrl+S")
        fm.add_separator()
        fm.add_command(label="Exportar curva teórica CSV…", command=self.export_model)
        fm.add_command(label="Guardar figura…", command=self.save_figure)
        fm.add_separator()
        fm.add_command(label="Salir", command=self.destroy)
        m.add_cascade(label="Archivo", menu=fm)
        em = tk.Menu(m, tearoff=False)
        em.add_command(label="Implementar: identificar circuito equivalente", command=self.run_engine,
                       accelerator="F5")
        em.add_command(label="Compilar motor (CMake)", command=self.build_engine)
        m.add_cascade(label="Motor", menu=em)
        self.bind("<F5>", lambda e: self.run_engine())
        hm = tk.Menu(m, tearoff=False)
        hm.add_command(label="Notación de circuitos", command=lambda: messagebox.showinfo("Notación", HELP_TEXT))
        hm.add_command(label="Acerca de", command=lambda: messagebox.showinfo(
            "Acerca de", "CNTFUNG · Simulador de circuitos equivalentes\n"
                         "Ajuste CNLS de espectros de impedancia del Fluke PM6306.\n"
                         "Documentación: docs/SIMULADOR_CIRCUITOS.md"))
        m.add_cascade(label="Ayuda", menu=hm)
        self.configure(menu=m)
        self.bind("<Control-o>", lambda e: self.ask_open_data())
        self.bind("<Control-s>", lambda e: self.ask_save_circuit())

    # -- circuito -----------------------------------------------------------------
    def set_circuit(self, circuit: EquivalentCircuit) -> None:
        self.circuit = circuit
        self.last_fit = None
        self.circuit_tab.show(circuit)
        self.data_tab.show_report(self._summary_text())
        self.redraw()

    def load_preset(self, name: str) -> None:
        path = EquivalentCircuit.presets().get(name)
        if path:
            self.load_circuit_file(path)

    def load_circuit_file(self, path: str | Path) -> None:
        try:
            circuit, data = EquivalentCircuit.load(path)
        except (OSError, ValueError, KeyError, CircuitSyntaxError) as exc:
            messagebox.showerror("Abrir circuito", f"{path}\n{exc}")
            return
        if "fmin" in data:
            self.fmin = float(data["fmin"])
            self.fmax = float(data.get("fmax") or np.inf)
            self.data_tab.show_range(self.fmin, self.fmax)
        data_file = data.get("data_file")
        if data_file:
            p = Path(data_file)
            if not p.is_absolute():
                p = PROJECT_ROOT / p
            if p.exists():
                self.load_data(p, redraw=False)
                for f in data.get("excluded_frequencies") or []:   # p. ej. puntos que violan KK
                    self.exp.mask &= ~np.isclose(self.exp.frequency, float(f), rtol=1e-9)
                self.update_data_info()
        self.set_circuit(circuit)
        self.status_var.set(f"Circuito cargado: {circuit.name}")

    def ask_open_circuit(self) -> None:
        path = filedialog.askopenfilename(title="Abrir circuito", filetypes=[("Circuito JSON", "*.json")],
                                          initialdir=PROJECT_ROOT)
        if path:
            self.load_circuit_file(path)

    def ask_save_circuit(self) -> None:
        path = filedialog.asksaveasfilename(title="Guardar circuito", defaultextension=".json",
                                            filetypes=[("Circuito JSON", "*.json")], initialdir=PROJECT_ROOT)
        if not path:
            return
        extra = {"fmin": self.fmin, "fmax": None if not np.isfinite(self.fmax) else self.fmax}
        if self.exp is not None and self.exp.source:
            src = Path(self.exp.source).resolve()
            try:
                extra["data_file"] = str(src.relative_to(PROJECT_ROOT))
            except ValueError:
                extra["data_file"] = str(src)
        self.circuit.save(path, extra)
        self.status_var.set(f"Circuito guardado en {path}")

    def on_parameters_changed(self) -> None:
        self.last_fit = None
        self.schedule_redraw()

    # -- datos ------------------------------------------------------------------
    def ask_open_data(self) -> None:
        path = filedialog.askopenfilename(title="Abrir barrido del PM6306",
                                          filetypes=[("CSV", "*.csv"), ("Todos", "*")],
                                          initialdir=PROJECT_ROOT / "data")
        if path:
            self.load_data(path)

    def load_data(self, path: str | Path, redraw: bool = True) -> None:
        try:
            self.exp = ImpedanceSpectrum.from_pm6306_csv(path)
        except (OSError, ValueError) as exc:
            messagebox.showerror("Abrir datos", str(exc))
            return
        self.data_tab.file_var.set(Path(path).name)
        self.update_data_info()
        self.status_var.set(f"Datos cargados: {path}")
        if redraw:
            self.redraw()

    def clear_data(self) -> None:
        self.exp = None
        self.data_tab.file_var.set("(sin datos)")
        self.data_tab.info_var.set("")
        self.redraw()

    def update_data_info(self) -> None:
        if self.exp is None:
            return
        e = self.exp
        used = int(e.fit_mask(self.fmin, self.fmax).sum())
        invalid = int((~e.mask).sum())
        self.data_tab.info_var.set(
            f"{len(e)} puntos, {eng(e.frequency.min(), 'Hz')} – {eng(e.frequency.max(), 'Hz')}. "
            f"Se usan {used}; {invalid} inválidos (fase fuera de ±90°).")

    def current_mask(self) -> np.ndarray | None:
        return None if self.exp is None else self.exp.fit_mask(self.fmin, self.fmax)

    # -- ajuste -----------------------------------------------------------------
    def _need_data(self) -> bool:
        if self.exp is None:
            messagebox.showinfo("Ajuste", "Primero abra un CSV con datos experimentales.")
            return False
        return True

    def guess_initial(self) -> None:
        if self._need_data():
            self.circuit.guess_from(self.exp, self.fmin)
            for p in self.circuit.parameters:
                p.stderr = float("nan")
            self.circuit_tab.table.refresh()
            self.circuit_tab.draw_schematic()
            self.redraw()

    def run_fit(self) -> None:
        if not self._need_data():
            return
        self.data_tab.apply_range()
        work = self.circuit.copy()      # el hilo trabaja sobre una copia
        try:
            fitter = CircuitFitter(work, self.exp, self.fmin, self.fmax, self.data_tab.weighting)
        except ValueError as exc:
            messagebox.showerror("Ajuste", str(exc))
            return
        starts = max(1, int(self.data_tab.starts_var.get() or 1))
        self.data_tab.set_busy(True)
        self.status_var.set("Ajustando…")

        def job():
            try:
                self._fit_queue.put(fitter.fit(starts=starts))
            except Exception as exc:  # noqa: BLE001 - se informa en la GUI
                self._fit_queue.put(exc)
        threading.Thread(target=job, daemon=True).start()
        self.after(100, self._poll_fit)

    def _poll_fit(self) -> None:
        try:
            res = self._fit_queue.get_nowait()
        except queue.Empty:
            self.after(100, self._poll_fit)
            return
        self.data_tab.set_busy(False)
        if isinstance(res, Exception):
            messagebox.showerror("Ajuste", str(res))
            self.status_var.set("El ajuste falló")
            return
        self.apply_fit(res)

    def apply_fit(self, res: FitResult) -> None:
        """Adopta el circuito ajustado y muestra el informe."""
        res.circuit.name = self.circuit.name if res.circuit.expression == self.circuit.expression \
            else res.circuit.expression
        res.circuit.description = self.circuit.description if res.circuit.expression == self.circuit.expression else ""
        self.circuit = res.circuit
        self.last_fit = res
        self.circuit_tab.show(self.circuit)
        self.data_tab.show_report(res.report())
        self.redraw()
        self.status_var.set(f"Ajuste {'correcto' if res.success else 'sin converger'}: "
                            f"χ²/gl = {res.reduced_chi2:.3e}, |Z| ±{res.errors['|Z|']}, Cp ±{res.errors['Cp']}")

    # -- motor Engenie (C++) --------------------------------------------------------
    def build_engine(self, then_run: bool = False) -> None:
        """Compila el motor en segundo plano (CMake de CLion o del sistema)."""
        tab = self.engine_tab
        tab.set_busy(True)
        tab.progress.configure(mode="indeterminate")
        tab.progress.start(12)
        tab.append_log("Compilando el motor Engenie…")
        self.status_var.set("Compilando el motor Engenie…")
        q = self._engine_queue

        def job():
            try:
                q.put(("built", self.engine.build(log=lambda line: q.put(("log", line)))))
            except Exception as exc:  # noqa: BLE001
                q.put(("error", exc))
        threading.Thread(target=job, daemon=True).start()
        self._engine_then_run = then_run
        self.after(100, self._poll_engine)

    def run_engine(self) -> None:
        """Botón «Implementar»: el motor identifica el circuito equivalente de los datos."""
        if not self._need_data():
            return
        if not self.engine.is_available():
            if messagebox.askyesno("Motor Engenie", "El motor C++ todavía no está compilado.\n"
                                   "¿Compilarlo ahora con CMake? (tarda menos de un minuto)"):
                self.notebook.select(self.engine_tab)
                self.build_engine(then_run=True)
            return
        self.data_tab.apply_range()
        tab = self.engine_tab
        self.notebook.select(tab)
        tab.set_busy(True)
        tab.progress.configure(mode="determinate", maximum=1, value=0)
        tab.append_log(f"Implementar: {self.exp.name} (f ≥ {eng(self.fmin, 'Hz')}) {tab.options()}")
        self.status_var.set("Motor Engenie: identificando el circuito equivalente…")
        q = self._engine_queue
        exp, fmin, fmax, opts, geo = self.exp, self.fmin, self.fmax, tab.options(), tab.geometry()

        def job():
            try:
                res = self.engine.identify(exp, fmin, fmax, geometry=geo,
                                           progress=lambda st, d, t: q.put(("progress", (st, d, t))),
                                           **opts)
                q.put(("result", res))
            except Exception as exc:  # noqa: BLE001
                q.put(("error", exc))
        threading.Thread(target=job, daemon=True).start()
        self.after(100, self._poll_engine)

    def _poll_engine(self) -> None:
        tab = self.engine_tab
        finished = False
        try:
            while True:
                kind, payload = self._engine_queue.get_nowait()
                if kind == "log":
                    tab.append_log(payload)
                elif kind == "progress":
                    stage, done, total = payload
                    tab.progress.configure(maximum=max(total, 1), value=done)
                    tab.status_var.set(f"{stage}: {done}/{total}")
                elif kind == "built":
                    finished = True
                    tab.progress.stop()
                    tab.progress.configure(mode="determinate")
                    tab.set_busy(False)
                    tab.refresh_engine_status()
                    tab.append_log(f"Motor compilado: {payload}")
                    self.status_var.set("Motor Engenie compilado")
                    if getattr(self, "_engine_then_run", False):
                        self._engine_then_run = False
                        self.after(50, self.run_engine)
                elif kind == "result":
                    finished = True
                    tab.set_busy(False)
                    self._show_engine_result(payload)
                elif kind == "error":
                    finished = True
                    tab.progress.stop()
                    tab.set_busy(False)
                    tab.append_log(f"ERROR: {payload}")
                    self.status_var.set("El motor falló")
                    messagebox.showerror("Motor Engenie", str(payload))
        except queue.Empty:
            pass
        if not finished:
            self.after(100, self._poll_engine)

    def _show_engine_result(self, res: EngineResult) -> None:
        tab = self.engine_tab
        for line in res.raw.get("log", []):
            tab.append_log("  " + line)
        kk = res.kk
        if kk:
            tab.append_log(f"  Kramers-Kronig: {'válido' if kk['valid'] else 'SOSPECHOSO'} "
                           f"(RMS {kk['rms_pct']:.3f} %)")
        tab.append_log(f"  → {res.best.expression}  ({res.elapsed_ms / 1000:.2f} s)")
        self.load_engine_model(res.best, res)
        EngineResultDialog(self, res)

    def load_engine_model(self, model: RankedModel, res: EngineResult) -> None:
        """Carga en el simulador un circuito devuelto por el motor."""
        # los puntos que el motor descartó por Kramers-Kronig también se descartan aquí
        excluded = res.raw.get("excluded_frequencies") or []
        if self.exp is not None and excluded:
            for f in excluded:
                self.exp.mask &= ~np.isclose(self.exp.frequency, f, rtol=1e-9)
            self.update_data_info()
            self.data_tab.info_var.set(self.data_tab.info_var.get() + "  Excluidos por Kramers-Kronig: "
                                       + ", ".join(eng(f, "Hz", 3) for f in excluded) + ".")
        if model.expression == res.best.expression:
            circuit = res.best_circuit()
        else:
            circuit = model.circuit()
        self.circuit = circuit
        self.last_fit = None
        self.circuit_tab.show(circuit)
        self.redraw()
        text = res.report() if model.expression == res.best.expression else self._summary_text()
        self.data_tab.show_report(text)
        self.last_fit = res     # evita que redraw() reemplace el informe del motor
        self.status_var.set(f"Motor Engenie → {model.expression}  ·  |Z| ±{model.errors.get('modulus_pct', 0):.2f} %, "
                            f"Cp ±{model.errors.get('cp_pct', 0):.2f} %")

    def open_comparison(self) -> None:
        if self._need_data():
            ModelComparisonDialog(self)

    def _summary_text(self) -> str:
        """Informe del circuito actual frente a los datos (sin reajustar)."""
        lines = [f"Circuito: {self.circuit.expression}", ""]
        for p in self.circuit.parameters:
            err = f"± {eng(p.stderr, p.unit)}" if math.isfinite(p.stderr) else ""
            lines.append(f"  {p.name:8s} = {eng(p.value, p.unit):>14s}  {err}")
        if self.exp is not None:
            try:
                f = CircuitFitter(self.circuit, self.exp, self.fmin, self.fmax)
                lines += ["", "Errores RMS modelo vs. medida:"]
                lines += [f"  {k:10s} {v}" for k, v in f.error_summary().items()]
            except ValueError:
                pass
        return "\n".join(lines)

    # -- dibujo -----------------------------------------------------------------
    def schedule_redraw(self) -> None:
        if self._redraw_job is None:
            self._redraw_job = self.after(40, self.redraw)

    def redraw(self) -> None:
        self._redraw_job = None
        model = ImpedanceSpectrum.from_circuit(self.circuit, self.sim_tab.frequencies())
        model_at_exp = None
        if self.exp is not None:
            model_at_exp = ImpedanceSpectrum.from_circuit(self.circuit, self.exp.frequency)
        title = self.circuit.expression + (f"  ·  {self.exp.name}" if self.exp is not None else "")
        self.plot.draw(self.exp, self.current_mask(), model, model_at_exp,
                       self.data_tab.excluded_var.get(), title)
        self.circuit_tab.draw_schematic()
        if self.last_fit is None:
            self.data_tab.show_report(self._summary_text())

    # -- exportación ---------------------------------------------------------------
    def export_model(self) -> None:
        path = filedialog.asksaveasfilename(title="Exportar curva teórica", defaultextension=".csv",
                                            filetypes=[("CSV", "*.csv")], initialdir=PROJECT_ROOT / "data")
        if path:
            ImpedanceSpectrum.from_circuit(self.circuit, self.sim_tab.frequencies()).save_csv(path)
            self.status_var.set(f"Curva teórica exportada a {path}")

    def save_figure(self) -> None:
        path = filedialog.asksaveasfilename(title="Guardar figura", defaultextension=".png",
                                            filetypes=[("PNG", "*.png"), ("PDF", "*.pdf"), ("SVG", "*.svg")],
                                            initialdir=PROJECT_ROOT / "data")
        if path:
            self.plot.figure.savefig(path, dpi=150)
            self.status_var.set(f"Figura guardada en {path}")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m cntfung.circuitsim",
                                 description="Simulador de circuitos equivalentes (Tkinter)")
    ap.add_argument("--preset", default=DEFAULT_PRESET, help="Circuito predefinido a cargar al inicio")
    ap.add_argument("--circuit", help="Archivo JSON de circuito a cargar")
    ap.add_argument("--data", help="CSV del PM6306 a cargar")
    a = ap.parse_args(argv)
    app = CircuitSimulatorApp()
    if a.circuit:
        app.load_circuit_file(a.circuit)
    elif a.preset:
        if a.preset in EquivalentCircuit.presets():
            app.load_preset(a.preset)
        else:
            app.set_circuit(app.circuit)
    if a.data:
        app.load_data(a.data)
    app.mainloop()


if __name__ == "__main__":
    main()
