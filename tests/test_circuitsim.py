"""Pruebas del simulador de circuitos equivalentes:  python3 -m pytest -q tests"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cntfung.circuitsim import (CPE, Capacitor, CircuitFitter, CircuitParser, CircuitSyntaxError,  # noqa: E402
                                EquivalentCircuit, ImpedanceSpectrum, Parallel, Resistor, Series)
from cntfung.circuitsim.units import eng, parse_value  # noqa: E402

W = 2 * np.pi * np.logspace(1, 6, 40)
HONGO = ROOT / "docs" / "hongo_E4_impedancia.csv"


# -- elementos -----------------------------------------------------------------
def test_elementos_basicos():
    assert np.allclose(Resistor("R1", 100).impedance(W), 100)
    assert np.allclose(Capacitor("C1", 1e-9).impedance(W), 1 / (1j * W * 1e-9))


def test_cpe_con_n_1_es_un_capacitor():
    q = CPE("Q1", 1e-9, 1.0)
    assert np.allclose(q.impedance(W), Capacitor("C1", 1e-9).impedance(W))


def test_serie_y_paralelo():
    r, c = Resistor("R1", 1e3), Capacitor("C1", 1e-9)
    assert np.allclose(Series([r, c]).impedance(W), r.impedance(W) + c.impedance(W))
    zp = Parallel([r, c]).impedance(W)
    assert np.allclose(zp, 1 / (1 / r.impedance(W) + 1 / c.impedance(W)))


# -- parser ----------------------------------------------------------------------
@pytest.mark.parametrize("expr", ["R1", "R1-C1", "p(C1,R1)", "Rs-p(Cinf,Rp,Q1)",
                                  "R0-p(Cdl,Rct-W1)", "p(R1-C1,p(R2,C2))-L1"])
def test_parser_ida_y_vuelta(expr):
    assert CircuitParser.parse(expr).to_string() == expr


@pytest.mark.parametrize("expr", ["", "p(C1)", "R1-", "X1", "R1-R1", "p(C1,R1", "R1)"])
def test_parser_errores(expr):
    with pytest.raises(CircuitSyntaxError):
        CircuitParser.parse(expr)


# -- espectro y magnitudes del PM6306 -----------------------------------------------
def test_magnitudes_paralelo_de_un_rc():
    f = np.logspace(2, 6, 20)
    c = EquivalentCircuit("p(C1,R1)", {"C1": 15e-12, "R1": 1e8})
    s = ImpedanceSpectrum.from_circuit(c, f)
    assert np.allclose(s.cp, 15e-12)
    assert np.allclose(s.rp, 1e8)
    assert np.allclose(s.dissipation, 1 / (2 * np.pi * f * 1e8 * 15e-12))


def test_lectura_csv_coincide_con_columnas_del_instrumento():
    s = ImpedanceSpectrum.from_pm6306_csv(HONGO)
    assert len(s) == 31
    assert s.mask.sum() == 29                 # 50 y 60 Hz descartados (fase > 90°)
    i = np.argmin(abs(s.frequency - 1000))
    assert s.cp[i] == pytest.approx(1.86e-11, rel=0.01)    # columna capacitance
    assert s.rp[i] == pytest.approx(3.8643e7, rel=0.01)    # columna resistance


# -- ajuste ----------------------------------------------------------------------------
def test_ajuste_recupera_parametros_sinteticos():
    true = {"Rs": 300.0, "Cinf": 14e-12, "Rp": 1.7e8, "Q1.Q": 1.8e-10, "Q1.n": 0.6}
    f = np.logspace(2, 6, 31)
    rng = np.random.default_rng(1)
    z = EquivalentCircuit("Rs-p(Cinf,Rp,Q1)", true).impedance_at(f)
    z *= 1 + 0.002 * (rng.standard_normal(f.size) + 1j * rng.standard_normal(f.size))
    data = ImpedanceSpectrum(f, z)
    c = EquivalentCircuit("Rs-p(Cinf,Rp,Q1)")
    c.guess_from(data)
    res = CircuitFitter(c, data).fit()
    v = c.values()
    for k in ("Cinf", "Rp", "Q1.Q", "Q1.n"):
        assert v[k] == pytest.approx(true[k], rel=0.05), k
    assert res.reduced_chi2 < 1e-4


def test_parametro_fijo_no_cambia():
    data = ImpedanceSpectrum.from_pm6306_csv(HONGO)
    c = EquivalentCircuit("Rs-p(Cinf,Rp,Q1)")
    c.guess_from(data, 100)
    c.parameter("Rs").value, c.parameter("Rs").fixed = 500.0, True
    CircuitFitter(c, data, fmin=100).fit(starts=3)
    assert c.parameter("Rs").value == 500.0


def test_circuito_del_hongo_e4():
    """El circuito propuesto reproduce la medida con error < 2 % en |Z| y Cp."""
    data = ImpedanceSpectrum.from_pm6306_csv(HONGO)
    c = EquivalentCircuit("Rs-p(Cinf,Rp,Q1)")
    c.guess_from(data, 100)
    res = CircuitFitter(c, data, fmin=100).fit()
    assert c.parameter("Cinf").value == pytest.approx(14.2e-12, rel=0.03)
    assert c.parameter("Q1.n").value == pytest.approx(0.60, abs=0.03)
    assert float(res.errors["|Z|"].split()[0]) < 2
    assert float(res.errors["Cp"].split()[0]) < 2


# -- persistencia y presets ---------------------------------------------------------------
def test_json_ida_y_vuelta(tmp_path):
    c = EquivalentCircuit("Rs-p(Cinf,Rp,Q1)", {"Rs": 320, "Q1.n": 0.6}, name="x")
    c.parameter("Rs").fixed = True
    c.save(tmp_path / "c.json", {"fmin": 100})
    c2, data = EquivalentCircuit.load(tmp_path / "c.json")
    assert c2.values() == c.values() and c2.parameter("Rs").fixed and data["fmin"] == 100


def test_presets_validos():
    presets = EquivalentCircuit.presets()
    assert "Hongo E4 (medido)" in presets
    for path in presets.values():
        data = json.loads(path.read_text(encoding="utf-8"))
        EquivalentCircuit.from_dict(data)
        if data.get("data_file"):
            assert (ROOT / data["data_file"]).exists()


# -- unidades --------------------------------------------------------------------------------
def test_unidades():
    assert eng(14.2e-12, "F") == "14.2 pF"
    assert eng(0.6) == "0.6"
    assert parse_value("14.2p") == pytest.approx(14.2e-12)
    assert parse_value("170 MΩ") == pytest.approx(1.7e8)
    assert parse_value("2,5k") == pytest.approx(2500)
    with pytest.raises(ValueError):
        parse_value("abc")
