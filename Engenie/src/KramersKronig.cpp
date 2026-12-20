#include "engenie/KramersKronig.hpp"

#include <algorithm>
#include <cmath>

#include "engenie/LinearAlgebra.hpp"

namespace engenie {

Json KramersKronigResult::toJson() const {
    Json j = Json::object();
    j["valid"] = valid;
    j["n_elements"] = nElements;
    j["mu"] = mu;
    j["rms_pct"] = rmsPct;
    j["max_pct"] = maxPct;
    j["frequency"] = Json(frequency);
    j["residual_real_pct"] = Json(residualRealPct);
    j["residual_imag_pct"] = Json(residualImagPct);
    j["suspect_frequencies"] = Json(suspectFrequencies);
    return j;
}

KramersKronigResult KramersKronigValidator::fitWithM(const ImpedanceSpectrum& d, int M,
                                                     std::vector<double>* rk) const {
    const std::size_t n = d.size();
    const double wmin = d.omega(0), wmax = d.omega(n - 1);
    std::vector<double> tau(static_cast<std::size_t>(M));
    for (int k = 0; k < M; ++k) {
        const double t = M > 1 ? static_cast<double>(k) / (M - 1) : 0.5;
        // τ entre 1/ω_max y 1/ω_min, equiespaciados en escala logarítmica
        // se extiende media década a cada lado para captar procesos que empiezan fuera del rango
        const double logTauMin = std::log10(1 / wmax) - 0.5, logTauMax = std::log10(1 / wmin) + 0.5;
        tau[static_cast<std::size_t>(k)] = std::pow(10.0, logTauMin + t * (logTauMax - logTauMin));
    }
    // incógnitas: R0, L, 1/C, R_1..R_M   (todas lineales)
    const std::size_t cols = 3 + static_cast<std::size_t>(M);
    Matrix A(2 * n, cols);
    Vector b(2 * n);
    for (std::size_t i = 0; i < n; ++i) {
        const double w = d.omega(i), mod = d.modulus(i);
        const auto z = d.z()[i];
        // fila real (i) e imaginaria (n+i), ponderadas por 1/|Z|
        A(i, 0) = 1.0 / mod;                    // R0
        A(n + i, 1) = w / mod;                  // jωL
        A(n + i, 2) = -1.0 / (w * mod);         // 1/(jωC) = −j/(ωC)
        for (int k = 0; k < M; ++k) {
            const double wt = w * tau[static_cast<std::size_t>(k)];
            const double den = 1 + wt * wt;
            A(i, 3 + static_cast<std::size_t>(k)) = 1.0 / den / mod;
            A(n + i, 3 + static_cast<std::size_t>(k)) = -wt / den / mod;
        }
        b[i] = z.real() / mod;
        b[n + i] = z.imag() / mod;
    }
    // escalar columnas para un QR bien condicionado
    std::vector<double> scale(cols, 0.0);
    for (std::size_t c = 0; c < cols; ++c) {
        for (std::size_t r = 0; r < 2 * n; ++r) scale[c] = std::max(scale[c], std::fabs(A(r, c)));
        if (scale[c] == 0) scale[c] = 1;
        for (std::size_t r = 0; r < 2 * n; ++r) A(r, c) /= scale[c];
    }
    Vector x = leastSquares(A, b);
    for (std::size_t c = 0; c < cols; ++c) x[c] /= scale[c];

    KramersKronigResult res;
    res.nElements = M;
    double pos = 0, neg = 0;
    for (int k = 0; k < M; ++k) {
        const double r = x[3 + static_cast<std::size_t>(k)];
        (r >= 0 ? pos : neg) += std::fabs(r);
    }
    res.mu = pos > 0 ? 1.0 - neg / pos : 0.0;
    if (rk) rk->assign(x.begin() + 3, x.end());

    double s = 0;
    for (std::size_t i = 0; i < n; ++i) {
        const double w = d.omega(i);
        std::complex<double> zf(x[0], w * x[1] - x[2] / w);
        for (int k = 0; k < M; ++k) {
            const double wt = w * tau[static_cast<std::size_t>(k)];
            zf += x[3 + static_cast<std::size_t>(k)] / std::complex<double>(1.0, wt);
        }
        const auto diff = (zf - d.z()[i]) / d.modulus(i) * 100.0;
        res.frequency.push_back(d.frequency()[i]);
        res.residualRealPct.push_back(diff.real());
        res.residualImagPct.push_back(diff.imag());
        s += diff.real() * diff.real() + diff.imag() * diff.imag();
        res.maxPct = std::max({res.maxPct, std::fabs(diff.real()), std::fabs(diff.imag())});
    }
    res.rmsPct = std::sqrt(s / (2.0 * static_cast<double>(n)));
    return res;
}

KramersKronigResult KramersKronigValidator::validate(const ImpedanceSpectrum& data) const {
    KramersKronigResult best;
    const int n = static_cast<int>(data.size());
    if (n < 6) {
        best.valid = false;
        return best;
    }
    // Schönleber: aumentar M hasta que μ caiga por debajo del criterio
    const int maxM = std::max(3, std::min(n - 2, 50));
    for (int M = 3; M <= maxM; ++M) {
        best = fitWithM(data, M, nullptr);
        if (best.mu < muCrit_) break;
    }
    best.valid = best.rmsPct < threshold_;
    for (std::size_t i = 0; i < best.frequency.size(); ++i) {
        const double r = std::hypot(best.residualRealPct[i], best.residualImagPct[i]);
        if (r > 3 * best.rmsPct && r > threshold_) best.suspectFrequencies.push_back(best.frequency[i]);
    }
    return best;
}

}  // namespace engenie
