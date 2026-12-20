"""Pruebas del módulo de fluorescencia de rayos X (cntfung.xrf)."""
import numpy as np

from cntfung.xrf import (K_LINES, EnergyCalibration, MCASpectrum, XRFPeakFitter, si_escape_fraction,
                         snip_background)

GAIN, OFFSET = 0.01306, -0.03


def synthetic(areas: dict[str, float], seed: int = 1) -> MCASpectrum:
    """Espectro sintético: fondo exponencial + líneas Kα/Kβ gaussianas con ruido de Poisson."""
    rng = np.random.default_rng(seed)
    ch = np.arange(2048, dtype=float)
    e = GAIN * ch + OFFSET
    y = 40 * np.exp(-e / 8)
    fitter = XRFPeakFitter.__new__(XRFPeakFitter)      # solo para reutilizar la base de picos
    fitter.elements, fitter.escape = list(areas), True
    B = fitter._basis(GAIN, OFFSET, 0.10, 0.0025, x=ch)
    y = y + B @ np.array(list(areas.values()))
    return MCASpectrum(rng.poisson(y).astype(float), live_time=300.0, real_time=300.0, name="sintético")


def test_escape_fraction_physical():
    assert si_escape_fraction(1.5) == 0.0                     # bajo el borde K del Si
    assert 0.005 < si_escape_fraction(3.3) < 0.02             # ~1 % para K Kα
    assert si_escape_fraction(8.0) < si_escape_fraction(3.3)  # decrece con la energía


def test_calibration_from_pairs():
    ch = np.array([178.5, 205.0, 256.0, 493.0])
    en = GAIN * ch + OFFSET
    cal = EnergyCalibration.from_pairs(ch, en)
    assert abs(cal.gain - GAIN) < 1e-9 and abs(cal.offset - OFFSET) < 1e-6
    assert np.allclose(cal.channel(cal.energy(ch)), ch)


def test_snip_below_spectrum():
    s = synthetic({"K": 20000, "Fe": 15000})
    bg = snip_background(s.counts)
    assert np.all(bg <= np.convolve(s.counts, np.ones(3) / 3, "same") + 1e-9)


def test_fit_recovers_areas_and_calibration():
    truth = {"Cl": 8000.0, "K": 20000.0, "Ca": 9000.0, "Fe": 15000.0}
    s = synthetic(truth)
    anchors = {el: (K_LINES[el][0] - OFFSET) / GAIN for el in ("Cl", "K", "Fe")}
    cal = EnergyCalibration.auto(s, anchors)
    assert abs(cal.gain - GAIN) / GAIN < 0.01
    res = XRFPeakFitter(s, cal, list(truth), roi=(1.2, 10.0)).fit()
    for el, a in truth.items():
        assert abs(res.areas[el] - a) / a < 0.05, el
        assert res.detected(el)
    assert 0.5 < res.reduced_chi2 < 2.0
