"""Espectros de impedancia (medidos o simulados) y magnitudes derivadas.

El PM6306 mide la impedancia compleja ``Z = |Z|·e^{jφ}`` y de ella deriva C, R,
D y Q según el modo (serie o paralelo). :class:`ImpedanceSpectrum` guarda la
frecuencia y la Z compleja y calcula **todas** las magnitudes con las mismas
definiciones del instrumento, de modo que la curva teórica se compare con la
experimental en igualdad de condiciones.

Definiciones (Y = 1/Z = G + jB, ω = 2πf):

* modo paralelo: ``Cp = B/ω``, ``Rp = 1/G``, ``D = G/B``
* modo serie:    ``Cs = −1/(ω·Im Z)``, ``Rs = Re Z``, ``D = Re Z / (−Im Z)``
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

#: magnitud -> (etiqueta, unidad) para gráficos y tablas
QUANTITIES: dict[str, tuple[str, str]] = {
    "modulus": ("|Z|", "Ω"),
    "phase": ("Fase", "°"),
    "cp": ("Capacidad paralelo Cp", "F"),
    "rp": ("Resistencia paralelo Rp", "Ω"),
    "cs": ("Capacidad serie Cs", "F"),
    "rs": ("Resistencia serie Rs", "Ω"),
    "dissipation": ("Factor de disipación D", ""),
    "real": ("Z' (parte real)", "Ω"),
    "imag": ("−Z'' (parte imaginaria)", "Ω"),
}


@dataclass
class ImpedanceSpectrum:
    """Impedancia compleja frente a la frecuencia.

    Atributos:
        frequency: frecuencias en Hz (vector creciente).
        z: impedancia compleja en Ω.
        name: etiqueta para la leyenda.
        source: ruta del archivo de origen (si lo hay).
    """

    frequency: np.ndarray
    z: np.ndarray
    name: str = ""
    source: str = ""
    mask: np.ndarray = field(default=None)  # puntos válidos para el ajuste

    def __post_init__(self):
        self.frequency = np.asarray(self.frequency, dtype=float)
        self.z = np.asarray(self.z, dtype=complex)
        order = np.argsort(self.frequency)
        self.frequency, self.z = self.frequency[order], self.z[order]
        if self.mask is None:
            self.mask = np.isfinite(self.z)
        else:
            self.mask = np.asarray(self.mask, dtype=bool)[order]

    # -- construcción -------------------------------------------------------
    @classmethod
    def from_pm6306_csv(cls, path: str | Path, name: str | None = None) -> "ImpedanceSpectrum":
        """Lee un CSV exportado por CNTFUNG (``SweepResult.save_csv``).

        Usa las columnas ``frequency``, ``impedance`` (|Z|) y ``phase`` (°),
        que el instrumento mide directamente: son las más fiables y de ellas se
        reconstruyen C, R y D. Se descartan los puntos con |Z| o fase no
        válidos y los de fase fuera de ±90° (lecturas sin sentido físico para un
        elemento pasivo, típicas a 50/60 Hz por interferencia de la red).
        """
        path = Path(path)
        with path.open(newline="") as fh:
            rows = list(csv.DictReader(fh))
        if not rows:
            raise ValueError(f"{path.name}: archivo vacío")
        missing = {"frequency", "impedance", "phase"} - set(rows[0])
        if missing:
            raise ValueError(f"{path.name}: faltan columnas {sorted(missing)}")

        def col(key):
            out = []
            for r in rows:
                try:
                    out.append(float(r[key]))
                except (TypeError, ValueError):
                    out.append(np.nan)
            return np.array(out)

        f, mod, ph = col("frequency"), col("impedance"), col("phase")
        z = mod * np.exp(1j * np.deg2rad(ph))
        valid = np.isfinite(z) & (mod > 0) & (np.abs(ph) <= 90.5)
        return cls(f, z, name or path.stem, str(path), mask=valid)

    @classmethod
    def from_circuit(cls, circuit, frequency: np.ndarray, name: str = "Modelo") -> "ImpedanceSpectrum":
        """Simula el espectro de un circuito (``EquivalentCircuit`` o ``CircuitNode``)."""
        f = np.asarray(frequency, dtype=float)
        return cls(f, circuit.impedance(2 * np.pi * f), name)

    # -- selección ------------------------------------------------------------
    def fit_mask(self, fmin: float = 0.0, fmax: float = np.inf) -> np.ndarray:
        """Puntos válidos dentro de [fmin, fmax]."""
        return self.mask & (self.frequency >= fmin) & (self.frequency <= fmax)

    def save_csv(self, path: str | Path) -> Path:
        """Guarda el espectro con todas las magnitudes derivadas."""
        path = Path(path)
        keys = list(QUANTITIES)
        with path.open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["frequency"] + keys)
            for i, f in enumerate(self.frequency):
                w.writerow([f] + [self.get(k)[i] for k in keys])
        return path

    # -- magnitudes derivadas -----------------------------------------------
    @property
    def omega(self) -> np.ndarray:
        return 2 * np.pi * self.frequency

    @property
    def admittance(self) -> np.ndarray:
        with np.errstate(divide="ignore", invalid="ignore"):
            return 1.0 / self.z

    @property
    def modulus(self):
        return np.abs(self.z)

    @property
    def phase(self):
        return np.rad2deg(np.angle(self.z))

    @property
    def real(self):
        return self.z.real

    @property
    def imag(self):
        return -self.z.imag

    @property
    def cp(self):
        return self.admittance.imag / self.omega

    @property
    def rp(self):
        with np.errstate(divide="ignore"):
            return 1.0 / self.admittance.real

    @property
    def cs(self):
        with np.errstate(divide="ignore"):
            return -1.0 / (self.omega * self.z.imag)

    @property
    def rs(self):
        return self.z.real

    @property
    def dissipation(self):
        with np.errstate(divide="ignore", invalid="ignore"):
            return self.z.real / -self.z.imag

    def get(self, quantity: str) -> np.ndarray:
        """Devuelve una magnitud por nombre (claves de :data:`QUANTITIES`)."""
        if quantity not in QUANTITIES:
            raise KeyError(quantity)
        return getattr(self, quantity)

    def __len__(self) -> int:
        return len(self.frequency)
