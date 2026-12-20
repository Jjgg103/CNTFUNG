"""Pruebas de la comunicación Python <-> motor C++ Engenie (JSON).

Se omiten si el motor no está compilado:  cmake --preset release && cmake --build --preset release
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from cntfung.circuitsim import CircuitFitter, EquivalentCircuit, ImpedanceSpectrum  # noqa: E402
from cntfung.circuitsim.engine import EngenieClient, EngenieError  # noqa: E402

CLIENT = EngenieClient()
pytestmark = pytest.mark.skipif(not CLIENT.is_available(), reason="motor Engenie no compilado")
HONGO = ROOT / "docs" / "hongo_E4_impedancia.csv"


def test_info():
    info = CLIENT.info()
    assert info["status"] == "ok" and set("RCLQW") <= set(info["elements"].replace(", ", ""))


def test_simulacion_coincide_con_python():
    c = EquivalentCircuit("Rs-p(Cinf,Rp,Q1)", {"Rs": 300, "Cinf": 14e-12, "Rp": 1.7e8, "Q1.Q": 1.8e-10, "Q1.n": 0.6})
    f = np.logspace(1, 6, 25)
    s = CLIENT.simulate(c, f)
    assert np.allclose(s.z, c.impedance_at(f), rtol=1e-10)


def test_identifica_circuito_sintetico():
    true = EquivalentCircuit("Rs-p(Cinf,Rp,Q1)", {"Rs": 300, "Cinf": 14e-12, "Rp": 1.7e8, "Q1.Q": 1.8e-10, "Q1.n": 0.6})
    f = np.logspace(2, 6, 31)
    rng = np.random.default_rng(3)
    z = true.impedance_at(f) * (1 + 0.003 * (rng.standard_normal(31) + 1j * rng.standard_normal(31)))
    res = CLIENT.identify(ImpedanceSpectrum(f, z), search_depth=1)
    from cntfung.circuitsim.parser import CircuitParser
    best = res.best_circuit()
    kinds = sorted(e.prefix for e in best.elements())
    assert kinds == ["C", "Q", "R", "R"], best.expression
    assert best.parameter(next(p.name for p in best.parameters if p.name.endswith(".n"))).value == pytest.approx(0.6, abs=0.05)


def test_hongo_e4_y_coherencia_con_el_simulador():
    data = ImpedanceSpectrum.from_pm6306_csv(HONGO)
    res = CLIENT.identify(data, fmin=100)
    assert res.kk["valid"]
    assert 300.0 in res.raw["excluded_frequencies"]          # punto anómalo detectado por KK
    best = res.best
    assert best.identifiable and best.errors["modulus_pct"] < 1.0
    # el simulador Python reproduce exactamente el ajuste del motor
    circuit = res.best_circuit()
    for f in res.raw["excluded_frequencies"]:
        data.mask &= ~np.isclose(data.frequency, f)
    err = CircuitFitter(circuit, data, fmin=100).error_summary()
    assert float(err["|Z|"].split()[0]) == pytest.approx(best.errors["modulus_pct"], abs=0.02)


def test_placas_en_aire_es_un_capacitor():
    data = ImpedanceSpectrum.from_pm6306_csv(ROOT / "docs" / "placas_aire_OK.csv")
    res = CLIENT.identify(data, fmin=100, geometry={"area_m2": 784e-6, "gap_m": 0.11e-3})
    assert res.best.expression == "C1"
    assert float(res.best.parameters["C1"]["value"]) == pytest.approx(42e-12, rel=0.01)
    assert any("εr" in m for m in res.interpretation["material"])


def test_errores_del_motor():
    with pytest.raises(EngenieError):
        CLIENT.run({"task": "identify", "data": {"frequency": [1, 2]}})
    with pytest.raises(EngenieError):
        CLIENT.run({"task": "fit", "data": {"frequency": [1], "z_real": [1], "z_imag": [0]},
                    "circuit": {"expression": "p(C1"}})


def test_cli_ejemplo():
    out = subprocess.run([str(CLIENT.binary), "--input", str(ROOT / "Engenie" / "examples" / "request_hongo_E4.json"),
                          "--quiet"], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0
    assert json.loads(out.stdout)["status"] == "ok"
