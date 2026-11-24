// Engenie: ajuste CNLS (mínimos cuadrados complejos) de un circuito a un espectro.
#pragma once

#include <map>
#include <string>
#include <vector>

#include "engenie/Circuit.hpp"
#include "engenie/Json.hpp"
#include "engenie/Optimizer.hpp"
#include "engenie/Spectrum.hpp"

namespace engenie {

enum class Weighting { Modulus, LogPolar, Unit };
Weighting parseWeighting(const std::string& s);
std::string toString(Weighting w);

struct FitOptions {
    double fmin = 0.0;
    double fmax = 1e300;
    Weighting weighting = Weighting::Modulus;
    int starts = 8;                 // arranques (el 1.º desde los valores actuales)
    unsigned seed = 12345;
    OptimizerOptions optimizer{};
};

/// Errores del modelo frente a la medida en las magnitudes del PM6306.
struct ErrorSummary {
    double modulusPct = 0, phaseDeg = 0, cpPct = 0, rpMedianPct = 0, dissipation = 0;
    Json toJson() const;
};

struct FitResult {
    Circuit circuit;
    bool success = false;
    std::string message;
    double chi2 = 0.0;              // Σ r²
    int nPoints = 0;                // frecuencias usadas
    int nParams = 0;                // parámetros libres
    double aic = 0.0, aicc = 0.0, bic = 0.0;   // aicc: AIC corregido para muestras pequeñas
    ErrorSummary errors;
    std::vector<std::string> warnings;
    bool identifiable = true;       // todos los parámetros determinados por los datos
    int iterations = 0;

    explicit FitResult(Circuit c) : circuit(std::move(c)) {}
    int dof() const { return 2 * nPoints - nParams; }
    double reducedChi2() const { return dof() > 0 ? chi2 / dof() : 0.0; }
    Json toJson() const;
};

/// Ajusta los parámetros libres de un circuito (se modifica en el lugar).
class CircuitFitter {
public:
    CircuitFitter(const ImpedanceSpectrum& data, FitOptions options);

    FitResult fit(Circuit circuit) const;
    ErrorSummary errorSummary(const Circuit& c) const;
    const ImpedanceSpectrum& data() const { return used_; }

private:
    ImpedanceSpectrum used_;        // solo los puntos seleccionados
    FitOptions opt_;
};

}  // namespace engenie
