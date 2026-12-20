#include "engenie/Spectrum.hpp"

#include <algorithm>
#include <cmath>
#include <numeric>
#include <stdexcept>

#include "engenie/Circuit.hpp"

namespace engenie {

namespace {
constexpr double kPi = 3.14159265358979323846;
}

ImpedanceSpectrum::ImpedanceSpectrum(std::vector<double> frequency, std::vector<std::complex<double>> z,
                                     std::string name)
    : name_(std::move(name)) {
    if (frequency.size() != z.size()) throw std::invalid_argument("frequency y z deben tener el mismo tamaño");
    // ordenar por frecuencia creciente
    std::vector<std::size_t> order(frequency.size());
    std::iota(order.begin(), order.end(), 0);
    std::sort(order.begin(), order.end(), [&](auto a, auto b) { return frequency[a] < frequency[b]; });
    for (auto i : order) {
        f_.push_back(frequency[i]);
        z_.push_back(z[i]);
        const double ph = std::arg(z[i]) * 180.0 / kPi;
        valid_.push_back(std::isfinite(z[i].real()) && std::isfinite(z[i].imag()) && std::abs(z[i]) > 0 &&
                         frequency[i] > 0 && std::fabs(ph) <= 90.5);
    }
}

ImpedanceSpectrum ImpedanceSpectrum::fromJson(const Json& j) {
    const auto f = j.at("frequency").asNumberVector();
    std::vector<std::complex<double>> z(f.size());
    if (j.contains("z_real") && j.contains("z_imag")) {
        const auto re = j.at("z_real").asNumberVector(), im = j.at("z_imag").asNumberVector();
        if (re.size() != f.size() || im.size() != f.size())
            throw std::invalid_argument("data: z_real/z_imag no coinciden con frequency");
        for (std::size_t i = 0; i < f.size(); ++i) z[i] = {re[i], im[i]};
    } else if (j.contains("modulus") && j.contains("phase_deg")) {
        const auto m = j.at("modulus").asNumberVector(), ph = j.at("phase_deg").asNumberVector();
        if (m.size() != f.size() || ph.size() != f.size())
            throw std::invalid_argument("data: modulus/phase_deg no coinciden con frequency");
        for (std::size_t i = 0; i < f.size(); ++i) z[i] = std::polar(m[i], ph[i] * kPi / 180.0);
    } else {
        throw std::invalid_argument("data: se requiere z_real+z_imag o modulus+phase_deg");
    }
    ImpedanceSpectrum s(f, z, j.get("name", ""));
    if (j.contains("valid") && j.at("valid").isArray()) {
        // reordenar la máscara del usuario igual que las frecuencias
        std::vector<std::size_t> order(f.size());
        std::iota(order.begin(), order.end(), 0);
        std::sort(order.begin(), order.end(), [&](auto a, auto b) { return f[a] < f[b]; });
        const auto& v = j.at("valid").asArray();
        for (std::size_t k = 0; k < order.size() && order[k] < v.size(); ++k)
            s.valid_[k] = s.valid_[k] && v[order[k]].isBool() && v[order[k]].asBool();
    }
    return s;
}

ImpedanceSpectrum ImpedanceSpectrum::fromCircuit(const Circuit& c, const std::vector<double>& frequency) {
    return ImpedanceSpectrum(frequency, c.impedance(frequency), c.expression());
}

std::vector<std::size_t> ImpedanceSpectrum::selection(double fmin, double fmax) const {
    std::vector<std::size_t> idx;
    for (std::size_t i = 0; i < f_.size(); ++i)
        if (valid_[i] && f_[i] >= fmin && f_[i] <= fmax) idx.push_back(i);
    return idx;
}

ImpedanceSpectrum ImpedanceSpectrum::subset(const std::vector<std::size_t>& idx) const {
    std::vector<double> f;
    std::vector<std::complex<double>> z;
    for (auto i : idx) { f.push_back(f_[i]); z.push_back(z_[i]); }
    return ImpedanceSpectrum(f, z, name_);
}

ImpedanceSpectrum ImpedanceSpectrum::excluding(const std::vector<double>& frequencies) const {
    ImpedanceSpectrum out = *this;
    for (std::size_t i = 0; i < f_.size(); ++i)
        for (double f : frequencies)
            if (std::fabs(f_[i] - f) <= 1e-9 * std::max(1.0, f)) out.valid_[i] = false;
    return out;
}

double ImpedanceSpectrum::omega(std::size_t i) const { return 2 * kPi * f_[i]; }
double ImpedanceSpectrum::phaseDeg(std::size_t i) const { return std::arg(z_[i]) * 180.0 / kPi; }
double ImpedanceSpectrum::cp(std::size_t i) const { return (1.0 / z_[i]).imag() / omega(i); }
double ImpedanceSpectrum::rp(std::size_t i) const { return 1.0 / (1.0 / z_[i]).real(); }
double ImpedanceSpectrum::dissipation(std::size_t i) const { return z_[i].real() / -z_[i].imag(); }

Json ImpedanceSpectrum::toJson() const {
    std::vector<double> re, im, mod, ph;
    for (std::size_t i = 0; i < size(); ++i) {
        re.push_back(z_[i].real());
        im.push_back(z_[i].imag());
        mod.push_back(modulus(i));
        ph.push_back(phaseDeg(i));
    }
    Json j = Json::object();
    j["frequency"] = Json(f_);
    j["z_real"] = Json(re);
    j["z_imag"] = Json(im);
    j["modulus"] = Json(mod);
    j["phase_deg"] = Json(ph);
    return j;
}

}  // namespace engenie
