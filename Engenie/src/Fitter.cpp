#include "engenie/Fitter.hpp"

#include <algorithm>
#include <cmath>
#include <random>
#include <stdexcept>

namespace engenie {

namespace {
constexpr double kPi = 3.14159265358979323846;
constexpr double kNaN = std::numeric_limits<double>::quiet_NaN();

/// El circuito visto como problema de mínimos cuadrados en el espacio
/// transformado x (log10 para magnitudes, lineal para exponentes).
class CircuitProblem final : public LeastSquaresProblem {
public:
    CircuitProblem(Circuit& c, const ImpedanceSpectrum& d, Weighting w) : circuit_(&c), data_(d), w_(w) {
        for (auto* p : c.parameters())
            if (!p->fixed) free_.push_back(p);
        double sum = 0;
        for (std::size_t i = 0; i < d.size(); ++i) sum += d.modulus(i);
        scale_ = d.size() ? sum / static_cast<double>(d.size()) : 1.0;
    }

    std::size_t dimension() const override { return free_.size(); }

    Vector toX() const {
        Vector x;
        for (const auto* p : free_) x.push_back(p->logScale ? std::log10(std::max(p->value, 1e-300)) : p->value);
        return x;
    }

    void apply(const Vector& x) const {
        for (std::size_t i = 0; i < free_.size(); ++i)
            free_[i]->value = free_[i]->logScale ? std::pow(10.0, std::clamp(x[i], -300.0, 300.0)) : x[i];
    }

    Vector lowerBounds() const override {
        Vector lo;
        for (const auto* p : free_) lo.push_back(p->logScale ? std::log10(std::max(p->lower, 1e-300)) : p->lower);
        return lo;
    }

    Vector upperBounds() const override {
        Vector hi;
        for (const auto* p : free_) hi.push_back(p->logScale ? std::log10(p->upper) : p->upper);
        return hi;
    }

    Vector residuals(const Vector& x) const override {
        apply(x);
        const std::size_t n = data_.size();
        Vector r(2 * n);
        for (std::size_t i = 0; i < n; ++i) {
            const Complex zm = circuit_->root().impedance(data_.omega(i));
            const Complex z = data_.z()[i];
            double a, b;
            switch (w_) {
                case Weighting::Modulus: {
                    const Complex d = (zm - z) / std::abs(z);
                    a = d.real(); b = d.imag();
                    break;
                }
                case Weighting::LogPolar:
                    a = std::log(std::abs(zm) / std::abs(z));
                    b = std::arg(zm / z);
                    break;
                default: {
                    const Complex d = (zm - z) / scale_;
                    a = d.real(); b = d.imag();
                }
            }
            r[i] = std::isfinite(a) ? a : 1e6;
            r[n + i] = std::isfinite(b) ? b : 1e6;
        }
        return r;
    }

    const std::vector<Parameter*>& freeParameters() const { return free_; }

private:
    Circuit* circuit_;
    const ImpedanceSpectrum& data_;
    Weighting w_;
    std::vector<Parameter*> free_;
    double scale_ = 1.0;
};

double rms(const std::vector<double>& v) {
    double s = 0;
    std::size_t n = 0;
    for (double x : v)
        if (std::isfinite(x)) { s += x * x; ++n; }
    return n ? std::sqrt(s / static_cast<double>(n)) : kNaN;
}

double median(std::vector<double> v) {
    v.erase(std::remove_if(v.begin(), v.end(), [](double x) { return !std::isfinite(x); }), v.end());
    if (v.empty()) return kNaN;
    std::sort(v.begin(), v.end());
    const std::size_t m = v.size() / 2;
    return v.size() % 2 ? v[m] : 0.5 * (v[m - 1] + v[m]);
}
}  // namespace

Weighting parseWeighting(const std::string& s) {
    if (s == "modulus" || s.empty()) return Weighting::Modulus;
    if (s == "logpolar") return Weighting::LogPolar;
    if (s == "unit") return Weighting::Unit;
    throw std::invalid_argument("Ponderación desconocida: " + s);
}

std::string toString(Weighting w) {
    switch (w) {
        case Weighting::Modulus: return "modulus";
        case Weighting::LogPolar: return "logpolar";
        default: return "unit";
    }
}

Json ErrorSummary::toJson() const {
    Json j = Json::object();
    j["modulus_pct"] = modulusPct;
    j["phase_deg"] = phaseDeg;
    j["cp_pct"] = cpPct;
    j["rp_median_pct"] = rpMedianPct;
    j["dissipation"] = dissipation;
    return j;
}

Json FitResult::toJson() const {
    Json j = circuit.toJson();
    j["success"] = success;
    j["message"] = message;
    j["chi2"] = chi2;
    j["reduced_chi2"] = reducedChi2();
    j["aic"] = aic;
    j["aicc"] = aicc;
    j["bic"] = bic;
    j["n_points"] = nPoints;
    j["n_params"] = nParams;
    j["identifiable"] = identifiable;
    j["iterations"] = iterations;
    j["errors"] = errors.toJson();
    j["warnings"] = Json(warnings);
    return j;
}

CircuitFitter::CircuitFitter(const ImpedanceSpectrum& data, FitOptions options)
    : used_(data.subset(data.selection(options.fmin, options.fmax))), opt_(options) {}

ErrorSummary CircuitFitter::errorSummary(const Circuit& c) const {
    std::vector<double> dm, dp, dc, dr, dd;
    for (std::size_t i = 0; i < used_.size(); ++i) {
        const Complex zm = c.root().impedance(used_.omega(i));
        const Complex z = used_.z()[i];
        const double w = used_.omega(i);
        dm.push_back(100 * (std::abs(zm) - std::abs(z)) / std::abs(z));
        dp.push_back(std::arg(zm / z) * 180 / kPi);
        const double cpm = (1.0 / zm).imag() / w, cpe = used_.cp(i);
        dc.push_back(100 * (cpm - cpe) / cpe);
        const double rpm = 1.0 / (1.0 / zm).real(), rpe = used_.rp(i);
        dr.push_back(std::fabs(100 * (rpm - rpe) / rpe));
        dd.push_back(zm.real() / -zm.imag() - used_.dissipation(i));
    }
    ErrorSummary e;
    e.modulusPct = rms(dm);
    e.phaseDeg = rms(dp);
    e.cpPct = rms(dc);
    e.rpMedianPct = median(dr);
    e.dissipation = rms(dd);
    return e;
}

FitResult CircuitFitter::fit(Circuit circuit) const {
    FitResult out(circuit);
    CircuitProblem problem(out.circuit, used_, opt_.weighting);
    const std::size_t k = problem.dimension();
    out.nPoints = static_cast<int>(used_.size());
    out.nParams = static_cast<int>(k);
    if (k == 0) throw std::invalid_argument("Todos los parámetros están fijos");
    if (2 * used_.size() <= k) throw std::invalid_argument("Hay menos datos que parámetros libres");

    const Vector lo = problem.lowerBounds(), hi = problem.upperBounds();
    Vector x0 = problem.toX();
    for (std::size_t i = 0; i < k; ++i) x0[i] = std::clamp(x0[i], lo[i] + 1e-9, hi[i] - 1e-9);

    std::mt19937 rng(opt_.seed);
    std::uniform_real_distribution<double> uni(-1.0, 1.0);
    LevenbergMarquardt lm(opt_.optimizer);
    OptimizerResult best;
    bool have = false;
    const auto& freeP = problem.freeParameters();
    for (int s = 0; s < std::max(1, opt_.starts); ++s) {
        Vector xs = x0;
        if (s > 0)
            for (std::size_t i = 0; i < k; ++i)
                xs[i] = std::clamp(x0[i] + (freeP[i]->logScale ? 1.0 : 0.2) * uni(rng), lo[i] + 1e-9, hi[i] - 1e-9);
        OptimizerResult r = lm.minimize(problem, xs);
        if (!have || r.cost < best.cost) { best = std::move(r); have = true; }
    }
    problem.apply(best.x);

    out.success = best.converged;
    out.message = best.message;
    out.iterations = best.iterations;
    out.chi2 = 2 * best.cost;
    const double n2 = 2.0 * out.nPoints;
    const double ll = n2 * std::log(std::max(out.chi2, 1e-300) / n2);
    out.aic = ll + 2.0 * static_cast<double>(k);
    out.bic = ll + static_cast<double>(k) * std::log(n2);
    const double kd = static_cast<double>(k);
    out.aicc = n2 - kd - 1 > 0 ? out.aic + 2 * kd * (kd + 1) / (n2 - kd - 1) : out.aic;

    // incertidumbres: cov(x) = (JᵀJ)⁻¹ · χ²/gl
    const Matrix cov = inverse(best.jacobian.gram());
    const double s2 = out.dof() > 0 ? out.chi2 / out.dof() : 0.0;
    for (std::size_t i = 0; i < k; ++i) {
        Parameter* p = freeP[i];
        const double sx = std::sqrt(std::max(cov(i, i) * s2, 0.0));
        p->stderr_ = std::isfinite(cov(i, i)) ? (p->logScale ? p->value * std::log(10.0) * sx : sx) : kNaN;
        const bool atLow = best.x[i] <= lo[i] + (p->logScale ? 0.01 : 1e-4);
        const bool atHigh = best.x[i] >= hi[i] - (p->logScale ? 0.01 : 1e-4);
        const double rel = p->stderr_ / std::fabs(p->value);
        if (atLow || atHigh) {
            out.identifiable = false;
            out.warnings.push_back(p->name + " en el límite " + (atLow ? "inferior" : "superior") +
                                   ": no determinado por los datos");
        } else if (!std::isfinite(rel) || rel > 1.0) {
            out.identifiable = false;
            out.warnings.push_back(p->name + " mal determinado (incertidumbre > 100 %)");
        }
    }
    for (auto* p : out.circuit.parameters())
        if (p->fixed) p->stderr_ = kNaN;
    out.errors = errorSummary(out.circuit);
    return out;
}

}  // namespace engenie
