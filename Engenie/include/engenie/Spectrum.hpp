// Engenie: espectro de impedancia medido (o simulado) y magnitudes del PM6306.
//
//   Y = 1/Z = G + jB,  ω = 2πf
//   Cp = B/ω,  Rp = 1/G,  D = G/B = Re Z / (−Im Z)
#pragma once

#include <complex>
#include <string>
#include <vector>

#include "engenie/Json.hpp"

namespace engenie {

class Circuit;

class ImpedanceSpectrum {
public:
    ImpedanceSpectrum() = default;
    ImpedanceSpectrum(std::vector<double> frequency, std::vector<std::complex<double>> z,
                      std::string name = "");

    /// Acepta {"frequency", "z_real", "z_imag"} o {"frequency", "modulus", "phase_deg"}.
    /// Opcional "valid": [bool...]. Los puntos con fase fuera de ±90.5° se marcan inválidos.
    static ImpedanceSpectrum fromJson(const Json& j);
    static ImpedanceSpectrum fromCircuit(const Circuit& c, const std::vector<double>& frequency);

    std::size_t size() const { return f_.size(); }
    const std::vector<double>& frequency() const { return f_; }
    const std::vector<std::complex<double>>& z() const { return z_; }
    const std::vector<bool>& valid() const { return valid_; }
    const std::string& name() const { return name_; }

    /// Índices válidos dentro de [fmin, fmax].
    std::vector<std::size_t> selection(double fmin, double fmax) const;
    /// Copia en la que los puntos de esas frecuencias se marcan inválidos.
    ImpedanceSpectrum excluding(const std::vector<double>& frequencies) const;
    /// Subconjunto con los índices dados.
    ImpedanceSpectrum subset(const std::vector<std::size_t>& idx) const;

    double omega(std::size_t i) const;
    double modulus(std::size_t i) const { return std::abs(z_[i]); }
    double phaseDeg(std::size_t i) const;
    double cp(std::size_t i) const;
    double rp(std::size_t i) const;
    double dissipation(std::size_t i) const;

    Json toJson() const;

private:
    std::vector<double> f_;
    std::vector<std::complex<double>> z_;
    std::vector<bool> valid_;
    std::string name_;
};

}  // namespace engenie
