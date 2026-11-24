// Engenie: validación de Kramers–Kronig por el método Lin-KK
// (Schönleber et al., Electrochim. Acta 131 (2014) 20–27).
//
// Se ajusta, de forma LINEAL, un circuito que cumple KK por construcción:
//     Z(ω) = R0 + jωL + 1/(jωC) + Σ_k R_k / (1 + jωτ_k)
// con τ_k repartidos logarítmicamente. Si los residuos son pequeños (≲ 1 %)
// los datos son causales, lineales y estables, y tiene sentido buscarles un
// circuito equivalente. Los puntos con residuo grande son sospechosos.
#pragma once

#include <vector>

#include "engenie/Json.hpp"
#include "engenie/Spectrum.hpp"

namespace engenie {

struct KramersKronigResult {
    int nElements = 0;               // número de elementos RC usados (M)
    double mu = 0.0;                 // criterio de sobreajuste (μ < 0.85)
    std::vector<double> frequency;
    std::vector<double> residualRealPct;
    std::vector<double> residualImagPct;
    double rmsPct = 0.0;
    double maxPct = 0.0;
    bool valid = false;              // rms < umbral
    std::vector<double> suspectFrequencies;   // |residuo| > 3·rms y > 1 %
    Json toJson() const;
};

class KramersKronigValidator {
public:
    explicit KramersKronigValidator(double thresholdPct = 1.0, double muCriterion = 0.85)
        : threshold_(thresholdPct), muCrit_(muCriterion) {}

    KramersKronigResult validate(const ImpedanceSpectrum& data) const;

private:
    KramersKronigResult fitWithM(const ImpedanceSpectrum& d, int M, std::vector<double>* rk) const;
    double threshold_, muCrit_;
};

}  // namespace engenie
