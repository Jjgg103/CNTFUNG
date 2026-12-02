#!/usr/bin/env python3
"""Análisis completo de las muestras de hongo con las herramientas de CNTFUNG.

Genera las figuras, tablas LaTeX y resultados numéricos del informe
``Hongos/informe/informe_hongos.tex``:

* Espectroscopia de impedancia (5 muestras × 3 barridos del Fluke PM6306):
  promedio complejo, validación Kramers–Kronig e identificación del circuito
  con el motor C++ **Engenie** (modo completo y «classic»), modelo común
  ``Rs-p(Cinf,Rp,Q1)`` ajustado por CNLS (``cntfung.circuitsim``) a cada
  repetición, comparación de candidatos por AIC y magnitudes derivadas.
* Verificación del instrumento con el capacitor patrón de 10 nF.
* Fluorescencia de rayos X (3 espectros del Amptek DP5): autocalibración en
  energía, fondo SNIP y ajuste de picos con ``cntfung.xrf``.

Uso::

    python3 scripts/analisis_hongos.py            # escribe en Hongos/informe/
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import matplotlib  # noqa: E402

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

from cntfung.circuitsim import CircuitFitter, EquivalentCircuit, ImpedanceSpectrum, compare_models  # noqa: E402
from cntfung.circuitsim.engine import EngenieClient  # noqa: E402
from cntfung.circuitsim.gui import CANDIDATES  # noqa: E402
from cntfung.xrf import EnergyCalibration, MCASpectrum, XRFPeakFitter, fit_scatter_peaks, principal_energy  # noqa: E402

DATA = ROOT / "Hongos"
EIS_DIR = DATA / "Espectroscopia de Impedancia"
XRF_DIR = DATA / "Fluorescencia"
OUT = DATA / "informe"
FIG = OUT / "figuras"
TAB = OUT / "tablas"

SAMPLES = ["E3", "E4", "H100", "T4", "T14"]
XRF_SAMPLES = ["E4", "T4", "T14"]
FMIN = 100.0
COMMON = "Rs-p(Cinf,Rp,Q1)"
XRF_ELEMENTS = ["P", "S", "Cl", "Ar", "K", "Ca", "Ti", "Mn", "Fe", "Cu", "Zn", "Rb", "Sr", "Pb-L"]
RH_KA = 20.216     # keV, ánodo del tubo deducido de la dispersión coherente

# paleta categórica validada (orden fijo, nunca cíclico) + marcador por muestra
COLORS = dict(zip(SAMPLES, ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"]))
MARKERS = dict(zip(SAMPLES, ["o", "s", "^", "D", "v"]))
INK, INK2, GRID = "#191919", "#666666", "#e3e3e3"

plt.rcParams.update({
    "font.family": "serif", "mathtext.fontset": "cm", "font.size": 9,
    "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
    "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True,
    "axes.spines.top": False, "axes.spines.right": False, "legend.frameon": False,
    "lines.linewidth": 1.6, "lines.markersize": 4.5, "savefig.bbox": "tight", "figure.dpi": 150,
})


# --------------------------------------------------------------------------- #
#  utilidades
# --------------------------------------------------------------------------- #
def tex_num(x: float, err: float | None = None, digits: int = 3) -> str:
    """Número (± error) para siunitx: \\num{1.23e-11}."""
    if x is None or not np.isfinite(x):
        return "---"
    s = f"\\num{{{x:.{digits}g}}}"
    if err is not None and np.isfinite(err):
        s = f"{s} $\\pm$ \\num{{{err:.2g}}}"
    return s


def eng_tex(x: float, unit: str, err: float | None = None) -> str:
    """Valor con prefijo SI para siunitx (\\SI{14.2}{\\pico\\farad})."""
    if x is None or not np.isfinite(x):
        return "---"
    prefixes = [(1e12, "\\tera"), (1e9, "\\giga"), (1e6, "\\mega"), (1e3, "\\kilo"), (1, ""),
                (1e-3, "\\milli"), (1e-6, "\\micro"), (1e-9, "\\nano"), (1e-12, "\\pico"), (1e-15, "\\femto")]
    for f, p in prefixes:
        if abs(x) >= f:
            break
    v = x / f
    if err is not None and np.isfinite(err) and err > 0:
        ev = err / f
        dec = max(0, 1 - int(np.floor(np.log10(ev))))          # 2 cifras significativas en el error
        dec = min(dec, 4)
        return f"\\SI{{{v:.{dec}f} \\pm {ev:.{dec}f}}}{{{p}{unit}}}"
    return f"\\SI{{{v:.3g}}}{{{p}{unit}}}"


UNITS = {"R": "\\ohm", "C": "\\farad", "L": "\\henry", "W": "\\ohm\\,\\second^{-1/2}",
         "Q": "\\siemens\\,\\second^{n}"}


def param_tex(name: str, value: float, err: float | None) -> str:
    if name.endswith(".n"):
        return f"\\num{{{value:.3f}}}" + (f" $\\pm$ \\num{{{err:.1g}}}" if err and np.isfinite(err) else "")
    unit = UNITS.get(name[0], "")
    if name.endswith(".Q"):
        unit = UNITS["Q"]
    return eng_tex(value, unit, err)


def name_tex(name: str) -> str:
    if name.endswith(".Q"):
        return f"$Q_{{{name[1:-2]}}}$"
    if name.endswith(".n"):
        return f"$n_{{{name[1:-2]}}}$"
    return f"${name[0]}_{{\\mathrm{{{name[1:]}}}}}$"


def expr_tex(expr: str) -> str:
    return f"\\texttt{{{expr}}}"


def load_sample(s: str) -> tuple[list[ImpedanceSpectrum], ImpedanceSpectrum]:
    files = sorted((EIS_DIR / s).glob("*.csv"))
    reps = [ImpedanceSpectrum.from_pm6306_csv(f) for f in files]
    Z = np.array([np.where(r.mask, r.z, np.nan) for r in reps])
    with np.errstate(invalid="ignore"):
        zm = np.nanmean(Z, axis=0)
    avg = ImpedanceSpectrum(reps[0].frequency, zm, f"{s} (promedio)", mask=np.isfinite(zm))
    return reps, avg


def exclude(spec: ImpedanceSpectrum, freqs) -> ImpedanceSpectrum:
    m = spec.mask.copy()
    for f in freqs or []:
        m &= ~np.isclose(spec.frequency, f)
    return ImpedanceSpectrum(spec.frequency, spec.z, spec.name, spec.source, mask=m)


def fit_common(spec: ImpedanceSpectrum):
    c = EquivalentCircuit(COMMON)
    c.guess_from(spec, FMIN)
    return CircuitFitter(c, spec, FMIN).fit()


def common_derived(v: dict) -> dict:
    """Magnitudes físicas del modelo común."""
    cinf, rp, q, n, rs = v["Cinf"], v["Rp"], v["Q1.Q"], v["Q1.n"], v["Rs"]
    s, c = np.sin(n * np.pi / 2), np.cos(n * np.pi / 2)
    w_c = (cinf / (q * s)) ** (1 / (n - 1))           # Q ω^n sin = ω C∞
    w_dc = (1 / (rp * q * c)) ** (1 / n)              # 1/Rp = Q ω^n cos
    w_100 = 2 * np.pi * 100
    dc_100 = q * w_100 ** (n - 1) * s                 # incremento de Cp a 100 Hz
    return {"f_c": w_c / 2 / np.pi, "f_dc": w_dc / 2 / np.pi, "dC_100": dc_100,
            "tau_dc": rp * cinf, "f_Rs": 1 / (2 * np.pi * rs * cinf)}


# --------------------------------------------------------------------------- #
#  espectroscopia de impedancia
# --------------------------------------------------------------------------- #
def analyse_eis(client: EngenieClient) -> dict:
    res = {}
    for s in SAMPLES:
        print(f"[EIS] {s}")
        reps, avg = load_sample(s)
        full = client.identify(avg, fmin=FMIN, criterion="bic")
        classic = client.identify(avg, fmin=FMIN, criterion="bic", mode="classic")
        excl = full.raw.get("excluded_frequencies", [])
        rep_ids = []
        for r in reps:
            rr = client.identify(r, fmin=FMIN, criterion="bic")
            rep_ids.append({"file": Path(r.source).name, "best": rr.best.expression,
                            "kk_rms": rr.kk["rms_pct"], "excluded": rr.raw.get("excluded_frequencies", [])})
        avg_x = exclude(avg, excl)
        common_avg = fit_common(avg_x)
        common_reps = [fit_common(exclude(r, excl)).circuit.values() for r in reps]
        keys = list(common_reps[0])
        rep_arr = {k: np.array([cr[k] for cr in common_reps]) for k in keys}
        comp = compare_models(avg_x, CANDIDATES + [full.best.expression], FMIN)
        b = full.best
        res[s] = {
            "files": [Path(r.source).name for r in reps],
            "kk": {k: full.kk[k] for k in ("valid", "rms_pct", "max_pct")},
            "excluded": excl,
            "engenie": {"expression": b.expression, "n_params": b.n_params, "bic": b.bic,
                        "parameters": b.parameters, "errors": b.errors,
                        "interpretation": full.interpretation,
                        "ranking": [{"expression": r.expression, "k": r.n_params, "bic": r.bic,
                                     "delta": r.delta, "identifiable": r.identifiable,
                                     "zerr": r.errors.get("modulus_pct")} for r in full.ranking[:5]],
                        "evaluated": full.raw.get("evaluated"), "elapsed_ms": full.elapsed_ms},
            "classic": {"expression": classic.best.expression, "n_params": classic.best.n_params,
                        "errors": classic.best.errors, "bic": classic.best.bic},
            "replicates": rep_ids,
            "common": {"values": common_avg.circuit.values(), "stderr": common_avg.stderr,
                       "aic": common_avg.aic, "errors": common_avg.errors,
                       "rep_mean": {k: float(v.mean()) for k, v in rep_arr.items()},
                       "rep_std": {k: float(v.std(ddof=1)) for k, v in rep_arr.items()},
                       "derived": common_derived(common_avg.circuit.values())},
            "compare": [{"expression": c.circuit.expression, "k": c.n_params, "aic": c.aic,
                         "errors": c.errors} for c in comp],
            "measured": {f"{f:g}": {"cp": float(avg.cp[i]), "D": float(avg.dissipation[i]),
                                    "Z": float(avg.modulus[i]), "phase": float(avg.phase[i])}
                         for i, f in enumerate(avg.frequency) if f in (100, 1000, 99200, 1e6)},
            "rep_spread_pct": float(np.nanmax(np.nanstd([np.where(r.fit_mask(FMIN), r.modulus, np.nan)
                                                         for r in reps], 0) /
                                              np.nanmean([np.where(r.fit_mask(FMIN), r.modulus, np.nan)
                                                          for r in reps], 0)) * 100),
        }
        res[s]["_objs"] = (reps, avg_x, full.best_circuit(), common_avg.circuit)
    return res


def verify_reference() -> dict:
    ref = ImpedanceSpectrum.from_pm6306_csv(DATA / "Normal Impedancia.csv")
    c = EquivalentCircuit("Rs-C1")
    c.guess_from(ref, 50)
    r = CircuitFitter(c, ref, 50).fit()
    return {"values": c.values(), "stderr": r.stderr, "errors": r.errors,
            "c_1k": float(ref.cp[np.isclose(ref.frequency, 1000)][0]),
            "phase_mean": float(np.mean(ref.phase[ref.frequency <= 1e5])), "_objs": (ref, c)}


# --------------------------------------------------------------------------- #
#  figuras de impedancia
# --------------------------------------------------------------------------- #
def fig_sample(s: str, r: dict) -> None:
    reps, avg, best, common = r["_objs"]
    f = avg.frequency
    fm = np.logspace(np.log10(FMIN), 6, 300)
    mb = ImpedanceSpectrum.from_circuit(best, fm)
    mc = ImpedanceSpectrum.from_circuit(common, fm)
    fig, axs = plt.subplots(2, 2, figsize=(6.6, 4.6), sharex=True)
    quantities = [("modulus", r"$|Z|$ ($\Omega$)", True), ("phase", r"Fase $\varphi$ ($^\circ$)", False),
                  ("cp", r"$C_p$ (pF)", False), ("dissipation", r"$D=\tan\delta$", True)]
    col = COLORS[s]
    for ax, (q, lab, logy) in zip(axs.flat, quantities):
        scale = 1e12 if q == "cp" else 1
        for k, rep in enumerate(reps):
            m = rep.mask & (rep.frequency >= FMIN)
            ax.plot(rep.frequency[m], rep.get(q)[m] * scale, ls="none", marker=MARKERS[s], mfc="none",
                    mec=col, mew=0.6, alpha=0.45, ms=3.5, label="repeticiones" if k == 0 else None)
        ok = avg.fit_mask(FMIN)
        ax.plot(f[ok], avg.get(q)[ok] * scale, ls="none", marker=MARKERS[s], color=col, ms=4.5,
                mec="white", mew=0.5, label="promedio (ajustado)")
        bad = ~ok & np.isfinite(avg.z) & (f >= FMIN)
        if bad.any():
            ax.plot(f[bad], avg.get(q)[bad] * scale, ls="none", marker="x", color=INK2, ms=4,
                    label="excluido")
        ax.plot(fm, mb.get(q) * scale, color=INK, lw=1.4, label=f"Engenie: {best.expression}")
        ax.plot(fm, mc.get(q) * scale, color=INK2, lw=1.1, ls="--", label=f"común: {COMMON}")
        ax.set_xscale("log")
        if logy:
            ax.set_yscale("log")
        ax.set_ylabel(lab)
    for ax in axs[1]:
        ax.set_xlabel("Frecuencia $f$ (Hz)")
    h, lab = axs[0, 0].get_legend_handles_labels()
    fig.legend(h, lab, loc="upper center", ncol=3, fontsize=7.5, bbox_to_anchor=(0.5, 1.06))
    fig.tight_layout()
    fig.savefig(FIG / f"eis_{s}.pdf")
    plt.close(fig)


def fig_comparison(res: dict) -> None:
    fig, axs = plt.subplots(1, 3, figsize=(6.8, 2.5))
    for s in SAMPLES:
        _, avg, _, _ = res[s]["_objs"]
        ok = avg.fit_mask(FMIN)
        f = avg.frequency[ok]
        kw = dict(color=COLORS[s], marker=MARKERS[s], ms=3.5, lw=1.2, mec="white", mew=0.4, label=s)
        axs[0].plot(f, avg.cp[ok] * 1e12, **kw)
        axs[1].plot(f, avg.dissipation[ok], **kw)
        axs[2].plot(f, avg.admittance.real[ok], **kw)
    axs[0].set_ylabel(r"$C_p$ (pF)")
    axs[1].set_ylabel(r"$D=\tan\delta$")
    axs[2].set_ylabel(r"$G=\mathrm{Re}\,Y$ (S)")
    for ax in axs:
        ax.set_xscale("log")
        ax.set_xlabel("$f$ (Hz)")
    axs[1].set_yscale("log")
    axs[2].set_yscale("log")
    # recta guía de pendiente 1 en la conductancia (respuesta universal)
    fg = np.array([3e3, 3e5])
    axs[2].plot(fg, 2e-8 * (fg / 3e3), color=INK2, lw=0.8, ls=":")
    axs[2].text(2.5e3, 1.5e-7, r"pendiente 1", color=INK2, fontsize=7.5)
    axs[0].legend(fontsize=7.5, loc="upper right")
    fig.tight_layout()
    fig.savefig(FIG / "eis_comparacion.pdf")
    plt.close(fig)


def fig_colecole(res: dict) -> None:
    """Plano de capacidad compleja C'' frente a C' (más informativo que Nyquist)."""
    fig, ax = plt.subplots(figsize=(3.4, 2.8))
    for s in SAMPLES:
        _, avg, best, _ = res[s]["_objs"]
        ok = avg.fit_mask(FMIN)
        w = avg.omega[ok]
        c1, c2 = avg.cp[ok] * 1e12, avg.admittance.real[ok] / w * 1e12
        ax.plot(c1, c2, ls="none", marker=MARKERS[s], color=COLORS[s], ms=4, mec="white", mew=0.4, label=s)
        fm = np.logspace(2, 6, 300)
        m = ImpedanceSpectrum.from_circuit(best, fm)
        ax.plot(m.cp * 1e12, m.admittance.real / m.omega * 1e12, color=COLORS[s], lw=1)
    ax.set_xlabel(r"$C'=C_p$ (pF)")
    ax.set_ylabel(r"$C''=G/\omega$ (pF)")
    ax.set_aspect("equal", adjustable="datalim")
    ax.legend(fontsize=7.5)
    fig.tight_layout()
    fig.savefig(FIG / "eis_colecole.pdf")
    plt.close(fig)


def fig_residuals(res: dict) -> None:
    fig, axs = plt.subplots(1, 2, figsize=(6.6, 2.4), sharey=True)
    for s in SAMPLES:
        _, avg, best, _ = res[s]["_objs"]
        ok = avg.fit_mask(FMIN)
        zm = best.impedance(avg.omega[ok])
        d = (zm - avg.z[ok]) / np.abs(avg.z[ok]) * 100
        kw = dict(color=COLORS[s], marker=MARKERS[s], ms=3.2, lw=0.9, mec="white", mew=0.3, label=s)
        axs[0].plot(avg.frequency[ok], d.real, **kw)
        axs[1].plot(avg.frequency[ok], d.imag, **kw)
    axs[0].set_ylabel(r"$\Delta Z/|Z|$ (%)")
    axs[0].set_title("Parte real", fontsize=9)
    axs[1].set_title("Parte imaginaria", fontsize=9)
    for ax in axs:
        ax.set_xscale("log")
        ax.set_xlabel("$f$ (Hz)")
        ax.axhline(0, color=INK2, lw=0.7)
    h, lab = axs[1].get_legend_handles_labels()
    fig.tight_layout()
    fig.legend(h, lab, fontsize=7.5, ncol=5, loc="upper center", bbox_to_anchor=(0.5, 1.1))
    fig.savefig(FIG / "eis_residuos.pdf")
    plt.close(fig)


def fig_parameters(res: dict) -> None:
    keys = [("Cinf", r"$C_\infty$ (pF)", 1e12), ("Rp", r"$R_p$ (M$\Omega$)", 1e-6),
            ("Q1.Q", r"$Q$ (pS$\cdot$s$^n$)", 1e12), ("Q1.n", r"$n$", 1)]
    fig, axs = plt.subplots(1, 4, figsize=(6.8, 2.2))
    x = np.arange(len(SAMPLES))
    for ax, (k, lab, sc) in zip(axs, keys):
        m = [res[s]["common"]["rep_mean"][k] * sc for s in SAMPLES]
        e = [res[s]["common"]["rep_std"][k] * sc for s in SAMPLES]
        for i, s in enumerate(SAMPLES):
            if k == "Rp" and res[s]["common"]["values"]["Rp"] >= RP_LIMIT:
                ax.text(i, 0.5, "no det.", transform=ax.get_xaxis_transform(), rotation=90, ha="center",
                        va="center", fontsize=7, color=INK2)
                continue
            ax.errorbar(i, m[i], yerr=e[i], marker=MARKERS[s], color=COLORS[s], ms=6, mec="white",
                        mew=0.5, capsize=2.5, elinewidth=1)
        ax.set_xticks(x, SAMPLES, fontsize=7, rotation=45)
        ax.set_title(lab, fontsize=9)
        ax.set_xlim(-0.6, len(SAMPLES) - 0.4)
        ax.grid(axis="x", visible=False)
    fig.tight_layout()
    fig.savefig(FIG / "eis_parametros.pdf")
    plt.close(fig)


def fig_reference(ref: dict) -> None:
    spec, c = ref["_objs"]
    fm = np.logspace(np.log10(50), 6, 200)
    m = ImpedanceSpectrum.from_circuit(c, fm)
    fig, axs = plt.subplots(1, 2, figsize=(6.4, 2.3))
    ok = spec.mask
    axs[0].plot(spec.frequency[ok], spec.modulus[ok], "o", color=COLORS["E3"], ms=4, mec="white", mew=.4,
                label="medida")
    axs[0].plot(fm, m.modulus, color=INK, lw=1.2, label="modelo $R_s$–$C_1$")
    axs[0].set_yscale("log")
    axs[0].set_ylabel(r"$|Z|$ ($\Omega$)")
    axs[1].plot(spec.frequency[ok], spec.cp[ok] * 1e9, "o", color=COLORS["E3"], ms=4, mec="white", mew=.4)
    axs[1].axhline(10, color=INK2, ls="--", lw=0.8)
    axs[1].text(60, 9.93, "nominal 10 nF", color=INK2, fontsize=7.5)
    axs[1].set_ylabel(r"$C_p$ (nF)")
    axs[1].set_ylim(9.4, 10.1)
    for ax in axs:
        ax.set_xscale("log")
        ax.set_xlabel("$f$ (Hz)")
    axs[0].legend(fontsize=7.5)
    fig.tight_layout()
    fig.savefig(FIG / "verificacion_10nF.pdf")
    plt.close(fig)


# --------------------------------------------------------------------------- #
#  fluorescencia de rayos X
# --------------------------------------------------------------------------- #
XRF_ANCHORS = {"S": 178.5, "Cl": 205, "K": 256, "Fe": 493}


def analyse_xrf() -> dict:
    out = {}
    for s in XRF_SAMPLES:
        sp = MCASpectrum.from_file(XRF_DIR / f"hongo_muestra_{s}.mca", s)
        cal = EnergyCalibration.auto(sp, XRF_ANCHORS)
        fit = XRFPeakFitter(sp, cal, XRF_ELEMENTS, roi=(1.2, 16.0)).fit()
        sc = fit_scatter_peaks(sp, fit.calibration, RH_KA)
        e = fit.calibration.energy(sp.channels)
        scatter = float(sp.counts[(e >= 12) & (e <= 25)].sum())       # región de dispersión
        out[s] = {
            "live_time": sp.live_time, "real_time": sp.real_time, "start": sp.start_time,
            "dead_pct": 100 * sp.dead_time_fraction, "total": sp.total_counts,
            "rate": sp.count_rate, "fast": sp.status.get("Fast Count"), "slow": sp.status.get("Slow Count"),
            "cal_auto": {"gain": cal.gain, "offset": cal.offset, "gain_err": cal.gain_err,
                         "offset_err": cal.offset_err},
            "cal_fit": {"gain": fit.calibration.gain, "offset": fit.calibration.offset},
            "fwhm_59": 1000 * float(fit.fwhm(5.9)), "fwhm_33": 1000 * float(fit.fwhm(3.31)),
            "chi2": fit.reduced_chi2, "scatter": scatter,
            "rayleigh_E": sc.rayleigh_energy, "compton_E": sc.compton_energy, "rayleigh": sc.rayleigh_area,
            "compton": sc.compton_area, "c_r": sc.compton_to_rayleigh, "angle": sc.scattering_angle_deg,
            "areas": fit.areas, "errors": fit.area_errors,
            "rates": {el: fit.rate(el) for el in XRF_ELEMENTS},
            "detected": {el: bool(fit.detected(el)) for el in XRF_ELEMENTS},
            "config": {k: sp.config.get(k) for k in ("TPEA", "GAIN", "MCAC", "HVSE", "TECS", "PRET", "TFLA")},
            "serial": sp.status.get("Serial Number"), "board_temp": sp.status.get("Board Temp"),
        }
        out[s]["_obj"] = fit
    return out


def fig_xrf(xrf: dict) -> None:
    cols = {"E4": COLORS["E4"], "T4": COLORS["T4"], "T14": COLORS["T14"]}
    # (a) espectros completos normalizados por tiempo vivo
    fig, ax = plt.subplots(figsize=(6.8, 2.8))
    for s in XRF_SAMPLES:
        fit = xrf[s]["_obj"]
        sp = fit.spectrum
        e = fit.calibration.energy(sp.channels)
        y = np.convolve(sp.counts, np.ones(3) / 3, "same") / sp.live_time / fit.calibration.gain
        ax.plot(e, y, color=cols[s], lw=0.9, label=s)
    ax.set_yscale("log")
    ax.set_xlim(1, 26)
    ax.set_ylim(0.5, 3e3)
    ax.set_xlabel("Energía (keV)")
    ax.set_ylabel(r"cuentas s$^{-1}$ keV$^{-1}$")
    labels = ["P", "S", "Cl", "Ar", "K", "Ca", "Ti", "Mn", "Fe", "Cu", "Zn", "Pb-L", "Rb", "Sr"]
    for i, el in enumerate(labels):
        en = principal_energy(el)
        ax.annotate(el.replace("-L", " L"), (en, 1.5e3 if i % 2 == 0 else 7e2), ha="center", fontsize=7,
                    color=INK)
        ax.axvline(en, color=GRID, lw=0.6, zorder=0)
    ax.annotate("Rh K$\\alpha$\n(Rayleigh)", (RH_KA, 30), xytext=(23.2, 150), fontsize=7, color=INK2,
                ha="center", arrowprops=dict(arrowstyle="-", color=INK2, lw=0.6))
    ax.annotate("Compton", (19.3, 60), xytext=(16.8, 200), fontsize=7, color=INK2, ha="center",
                arrowprops=dict(arrowstyle="-", color=INK2, lw=0.6))
    ax.legend(fontsize=7.5, loc="lower left", ncol=3)
    fig.tight_layout()
    fig.savefig(FIG / "xrf_espectros.pdf")
    plt.close(fig)

    # (b) descomposición del ajuste, una fila por muestra
    fig, axs = plt.subplots(3, 1, figsize=(6.8, 6.4), sharex=True)
    for ax, s in zip(axs, XRF_SAMPLES):
        fit = xrf[s]["_obj"]
        sp = fit.spectrum
        e = fit.calibration.energy(sp.channels)
        sel = (e >= 1.2) & (e <= 10.5)
        ax.plot(e[sel], sp.counts[sel], ls="none", marker="o", ms=1.6, color=INK2, label="medida")
        ax.plot(e[sel], fit.background[sel], color=INK2, lw=0.9, ls="--", label="fondo SNIP")
        ax.plot(e[sel], fit.model[sel], color=cols[s], lw=1.3, label="ajuste total")
        top = sorted(XRF_ELEMENTS, key=lambda k: -fit.areas[k])[:6]
        for el in top:
            ax.fill_between(e[sel], fit.background[sel], fit.background[sel] + fit.components[el][sel],
                            color=cols[s], alpha=0.12, lw=0)
            ax.annotate(el, (principal_energy(el), fit.background[np.argmin(abs(e - principal_energy(el)))]
                             + fit.components[el][np.argmin(abs(e - principal_energy(el)))] * 1.05),
                        ha="center", fontsize=7.5, color=INK)
        ax.set_ylabel("cuentas/canal")
        ax.text(0.99, 0.9, f"{s}   $\\chi^2_\\nu$ = {fit.reduced_chi2:.1f}", transform=ax.transAxes,
                ha="right", fontsize=8.5)
        ax.legend(fontsize=7, loc="upper right", bbox_to_anchor=(1.0, 0.82))
    axs[-1].set_xlabel("Energía (keV)")
    fig.tight_layout()
    fig.savefig(FIG / "xrf_ajustes.pdf")
    plt.close(fig)

    # (c) tasas netas por elemento (puntos con barras de error, eje log)
    fig, axs = plt.subplots(1, 2, figsize=(6.8, 2.6))
    els = [el for el in XRF_ELEMENTS if el != "Ar"]
    names = [el.replace("-L", " L") for el in els]
    x = np.arange(len(els))
    for j, s in enumerate(XRF_SAMPLES):
        d = xrf[s]
        r = np.array([d["rates"][el] for el in els])
        er = np.array([d["errors"][el] / d["live_time"] for el in els])
        axs[0].errorbar(x + (j - 1) * 0.22, r, yerr=er, ls="none", marker=MARKERS[s], color=cols[s], ms=5,
                        mec="white", mew=0.4, capsize=1.5, elinewidth=0.8, label=s)
        k = d["rates"]["K"]
        rel = r / k
        rel_e = rel * np.sqrt((er / np.maximum(r, 1e-9)) ** 2 + (d["errors"]["K"] / d["areas"]["K"]) ** 2)
        axs[1].errorbar(x + (j - 1) * 0.22, rel, yerr=rel_e, ls="none", marker=MARKERS[s], color=cols[s], ms=5,
                        mec="white", mew=0.4, capsize=1.5, elinewidth=0.8, label=s)
    for ax in axs:
        ax.set_xticks(x, names, fontsize=7.5)
        ax.set_yscale("log")
        ax.grid(axis="x", visible=False)
    axs[0].set_ylabel("tasa neta (cps)")
    axs[1].set_ylabel("intensidad relativa a K")
    axs[0].legend(fontsize=7.5)
    fig.tight_layout()
    fig.savefig(FIG / "xrf_elementos.pdf")
    plt.close(fig)


# --------------------------------------------------------------------------- #
#  tablas LaTeX
# --------------------------------------------------------------------------- #
# Correcciones manuales a la interpretación automática de Engenie (ver informe §4.3)
ROLE_OVERRIDES = {
    ("T14", "R0"): "Contacto/electrodo (arco a \\SI{549}{\\kilo\\hertz}, artefacto)",
    ("T14", "C2"): "Contacto/electrodo (arco a \\SI{549}{\\kilo\\hertz}, artefacto)",
    ("T14", "C1"): "Capacidad geométrica (alta frecuencia)",
    ("T14", "R1"): "Resistencia de conducción (fuga DC)",
}
RP_LIMIT = 1e13      # Rp por encima de este valor = no determinada (límite 1 PΩ del ajuste)


def write_tables(res: dict, ref: dict, xrf: dict) -> None:
    T = []
    # tabla 1: medidas directas
    rows = []
    for s in SAMPLES:
        m = res[s]["measured"]
        rows.append(f"{s} & {eng_tex(m['1000']['Z'], '\\ohm')} & \\num{{{m['1000']['phase']:.1f}}} & "
                    f"\\num{{{m['100']['cp'] * 1e12:.1f}}} & \\num{{{m['1000']['cp'] * 1e12:.2f}}} & "
                    f"\\num{{{m['99200']['cp'] * 1e12:.2f}}} & \\num{{{m['1000']['D']:.3f}}} & "
                    f"\\num{{{res[s]['rep_spread_pct']:.1f}}} \\\\")
    (TAB / "medidas.tex").write_text("\n".join(rows) + "\n")

    # tabla 2: Engenie por muestra
    rows = []
    for s in SAMPLES:
        e = res[s]["engenie"]
        kk = res[s]["kk"]
        excl = ", ".join(f"{f:g}" for f in res[s]["excluded"]) or "---"
        rows.append(f"{s} & {expr_tex(e['expression'])} & {e['n_params']} & "
                    f"\\num{{{kk['rms_pct']:.2f}}} & {excl} & \\num{{{e['errors']['modulus_pct']:.2f}}} & "
                    f"\\num{{{e['errors']['phase_deg']:.2f}}} & {e['evaluated']} \\\\")
    (TAB / "engenie.tex").write_text("\n".join(rows) + "\n")

    # tabla 3: parámetros Engenie, una por muestra (formato largo)
    rows = []
    for s in SAMPLES:
        e = res[s]["engenie"]
        roles = {r["element"]: r["role"] for r in e["interpretation"].get("roles", [])}
        params = e["parameters"]
        rows.append(f"\\multicolumn{{4}}{{l}}{{\\textbf{{{s}}}: {expr_tex(e['expression'])}}} \\\\")
        for name, spec in params.items():
            el = name.split(".")[0]
            role = roles.get(el, next((v for k, v in roles.items() if el in k.split("-")), ""))
            role = ROLE_OVERRIDES.get((s, el), role)
            err = spec.get("stderr")
            rel = f"\\num{{{100 * err / spec['value']:.2g}}}" if err and spec["value"] else "---"
            rows.append(f" & {name_tex(name)} & {param_tex(name, spec['value'], None)} ({rel}\\,\\%) & {role} \\\\")
        rows.append("\\addlinespace")
    (TAB / "engenie_parametros.tex").write_text("\n".join(rows) + "\n")

    # tabla 4: modelo común (media ± desviación de las 3 repeticiones)
    rows = []
    for s in SAMPLES:
        c = res[s]["common"]
        mu, sd = c["rep_mean"], c["rep_std"]
        rp = (eng_tex(mu['Rp'], '\\ohm', sd['Rp']) if c["values"]["Rp"] < RP_LIMIT
              else "no det.$^\\ddagger$")
        rows.append(f"{s} & {eng_tex(mu['Rs'], '\\ohm', sd['Rs'])} & {eng_tex(mu['Cinf'], '\\farad', sd['Cinf'])} & "
                    f"{rp} & {eng_tex(mu['Q1.Q'], '\\siemens\\,\\second^{n}', sd['Q1.Q'])} & "
                    f"\\num{{{mu['Q1.n']:.3f} \\pm {sd['Q1.n']:.3f}}} & {c['errors']['|Z|'].replace(' %', '')} \\\\")
    (TAB / "comun.tex").write_text("\n".join(rows).replace("%", "\\%") + "\n")

    # tabla 5: magnitudes derivadas
    rows = []
    for s in SAMPLES:
        d = res[s]["common"]["derived"]
        det = res[s]["common"]["values"]["Rp"] < RP_LIMIT
        fdc = eng_tex(d['f_dc'], '\\hertz') if det else "---"
        tau = eng_tex(d['tau_dc'], '\\second') if det else "---"
        rows.append(f"{s} & {eng_tex(d['f_c'], '\\hertz')} & {fdc} & "
                    f"{eng_tex(d['dC_100'], '\\farad')} & {tau} & "
                    f"{eng_tex(d['f_Rs'], '\\hertz')} & {expr_tex(res[s]['classic']['expression'])} "
                    f"(\\num{{{res[s]['classic']['errors']['modulus_pct']:.2f}}}\\,\\%) \\\\")
    (TAB / "derivadas.tex").write_text("\n".join(rows) + "\n")

    # tabla 6: comparación de candidatos por AIC
    exprs = list(dict.fromkeys(CANDIDATES))
    rows = []
    for ex in exprs:
        cells = []
        for s in SAMPLES:
            comp = {c["expression"]: c for c in res[s]["compare"]}
            best_aic = min(c["aic"] for c in res[s]["compare"] if c["expression"] in CANDIDATES)
            c = comp.get(ex)
            cells.append(f"\\num{{{c['aic'] - best_aic:.1f}}}" if c else "---")
        k = EquivalentCircuit(ex)
        rows.append(f"{expr_tex(ex)} & {len([p for p in k.parameters])} & " + " & ".join(cells) + " \\\\")
    (TAB / "aic.tex").write_text("\n".join(rows) + "\n")

    # tabla 7: XRF
    rows = []
    for el in XRF_ELEMENTS:
        cells = []
        for s in XRF_SAMPLES:
            d = xrf[s]
            r, er = d["rates"][el], d["errors"][el] / d["live_time"]
            mark = "" if d["detected"][el] else "$^\\dagger$"
            cells.append(f"\\num{{{r:.2f} \\pm {er:.2f}}}{mark}")
        rows.append(f"{el.replace('-L', ' (L$\\alpha$)')} & \\num{{{principal_energy(el):.3f}}} & "
                    + " & ".join(cells) + " \\\\")
    (TAB / "xrf.tex").write_text("\n".join(rows) + "\n")


def clean(o):
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items() if not str(k).startswith("_")}
    if isinstance(o, (list, tuple)):
        return [clean(v) for v in o]
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.bool_):
        return bool(o)
    return o


def main() -> None:
    for d in (FIG, TAB):
        d.mkdir(parents=True, exist_ok=True)
    client = EngenieClient()
    client.ensure()
    res = analyse_eis(client)
    ref = verify_reference()
    xrf = analyse_xrf()
    for s in SAMPLES:
        fig_sample(s, res[s])
    fig_comparison(res)
    fig_colecole(res)
    fig_residuals(res)
    fig_parameters(res)
    fig_reference(ref)
    fig_xrf(xrf)
    write_tables(res, ref, xrf)
    info = client.info()
    (OUT / "resultados.json").write_text(json.dumps(clean({"eis": res, "referencia": ref, "xrf": xrf,
                                                           "engenie": info}), indent=1, ensure_ascii=False))
    for s in XRF_SAMPLES:
        print(xrf[s]["_obj"].report())
    print(f"Listo: {OUT}")


if __name__ == "__main__":
    main()
