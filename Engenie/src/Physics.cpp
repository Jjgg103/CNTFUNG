#include "engenie/Physics.hpp"

#include <algorithm>
#include <cmath>
#include <cstdio>

namespace engenie {

namespace {
constexpr double kPi = 3.14159265358979323846;
constexpr double kEps0 = 8.8541878128e-12;

std::string fmt(double v, const char* unit) {
    static const struct { double s; const char* p; } pre[] = {
        {1e12, "T"}, {1e9, "G"}, {1e6, "M"}, {1e3, "k"}, {1, ""}, {1e-3, "m"},
        {1e-6, "µ"}, {1e-9, "n"}, {1e-12, "p"}, {1e-15, "f"}};
    char buf[64];
    if (!std::isfinite(v)) return "---";
    for (const auto& p : pre)
        if (std::fabs(v) >= p.s * 0.9995) {
            std::snprintf(buf, sizeof buf, "%.4g %s%s", v / p.s, p.p, unit);
            return buf;
        }
    std::snprintf(buf, sizeof buf, "%.4g %s", v, unit);
    return buf;
}

double val(const Element& e, std::size_t i = 0) { return e.parameters()[i].value; }

const Element* asElement(const CircuitNode& n) { return dynamic_cast<const Element*>(&n); }
}  // namespace

double Geometry::vacuumCapacitance() const { return gapM > 0 ? kEps0 * areaM2 / gapM : 0.0; }

Json Interpretation::toJson() const {
    Json j = Json::object();
    Json r = Json::array();
    for (const auto& x : roles) {
        Json o = Json::object();
        o["element"] = x.element;
        o["kind"] = x.kind;
        o["role"] = x.role;
        o["detail"] = x.detail;
        r.push_back(o);
    }
    j["roles"] = r;
    Json f = Json::array();
    for (const auto& x : frequencies) {
        Json o = Json::object();
        o["between"] = x.between;
        o["frequency_hz"] = x.frequencyHz;
        o["meaning"] = x.meaning;
        f.push_back(o);
    }
    j["characteristic_frequencies"] = f;
    j["material"] = Json(material);
    j["summary"] = Json(summary);
    return j;
}

std::string PhysicalInterpreter::describeCPE(double n) {
    if (n > 0.95) return "prácticamente un capacitor ideal (n ≈ 1)";
    if (n > 0.75) return "capacitor no ideal: superficie rugosa o heterogeneidad leve";
    if (n > 0.55) return "dispersión dieléctrica ancha (respuesta universal de Jonscher, muchos tiempos de relajación)";
    if (n > 0.45) return "comportamiento difusivo (tipo Warburg, n ≈ 0.5)";
    return "comportamiento mayormente resistivo / conducción por saltos (n < 0.45)";
}

Interpretation PhysicalInterpreter::interpret(const Circuit& c) const {
    Interpretation out;
    const CircuitNode& root = c.root();
    const double c0 = geo_ ? geo_->vacuumCapacitance() : 0.0;

    // --- elementos en serie en la raíz -----------------------------------
    std::vector<const CircuitNode*> top;
    if (auto* s = dynamic_cast<const Series*>(&root)) {
        for (const auto& k : s->children()) top.push_back(k.get());
    } else {
        top.push_back(&root);
    }

    const Element* seriesR = nullptr;
    const Element* mainC = nullptr;
    bool firstParallel = true;

    for (const CircuitNode* node : top) {
        if (const Element* e = asElement(*node)) {
            ElementRole r{e->name(), e->kind(), "", ""};
            switch (e->prefix()) {
                case 'R': r.role = "Resistencia en serie"; r.detail = "cables, contactos o electrolito: " + fmt(val(*e), "Ω");
                          seriesR = e; break;
                case 'L':
                    r.role = "Inductancia parásita";
                    r.detail = "cables / lazo de medida: " + fmt(val(*e), "H");
                    if (val(*e) > 1e-5)
                        r.detail += ". Mayor que lo esperable en cables (≈1 µH/m): probablemente un artefacto del "
                                    "instrumento cerca de 1 MHz; haga la compensación short/open";
                    break;
                case 'C': r.role = top.size() > 1 ? "Capacidad en serie (bloqueo / doble capa)" : "Capacidad del sistema";
                          r.detail = fmt(val(*e), "F");
                          if (top.size() == 1) mainC = e;
                          break;
                case 'Q': r.role = "Polarización de electrodo (CPE en serie)"; r.detail = describeCPE(val(*e, 1)); break;
                case 'W': r.role = "Difusión (Warburg)"; r.detail = "transporte de masa a baja frecuencia"; break;
                default: break;
            }
            out.roles.push_back(r);
            continue;
        }
        auto* par = dynamic_cast<const Parallel*>(node);
        if (!par) continue;

        const Element *pR = nullptr, *pC = nullptr, *pQ = nullptr;
        for (const auto& k : par->children()) {
            if (const Element* e = asElement(*k)) {
                ElementRole r{e->name(), e->kind(), "", ""};
                switch (e->prefix()) {
                    case 'C':
                        r.role = firstParallel ? "Capacidad geométrica (alta frecuencia)" : "Capacidad del segundo proceso (interfaz)";
                        r.detail = fmt(val(*e), "F") + ": polarización rápida (electrónica/atómica)";
                        if (!pC) pC = e;
                        if (firstParallel && !mainC) mainC = e;
                        break;
                    case 'R':
                        r.role = firstParallel ? "Resistencia de conducción (fuga DC)" : "Resistencia del segundo proceso";
                        r.detail = fmt(val(*e), "Ω") + ": portadores libres / iones que atraviesan la muestra";
                        if (!pR) pR = e;
                        break;
                    case 'Q':
                        r.role = "Polarización lenta distribuida (CPE)";
                        r.detail = "n = " + std::to_string(val(*e, 1)).substr(0, 5) + ": " + describeCPE(val(*e, 1));
                        if (!pQ) pQ = e;
                        break;
                    case 'L': r.role = "Inductancia en paralelo"; r.detail = fmt(val(*e), "H"); break;
                    case 'W': r.role = "Difusión en paralelo"; r.detail = "Warburg"; break;
                    default: break;
                }
                out.roles.push_back(r);
            } else if (auto* br = dynamic_cast<const Series*>(k.get())) {
                // rama serie dentro del paralelo: relajación
                const Element *bR = nullptr, *bC = nullptr, *bQ = nullptr, *bW = nullptr;
                for (const auto& g : br->children())
                    if (const Element* e = asElement(*g)) {
                        if (e->prefix() == 'R') bR = e;
                        if (e->prefix() == 'C') bC = e;
                        if (e->prefix() == 'Q') bQ = e;
                        if (e->prefix() == 'W') bW = e;
                    }
                std::string names = br->toString();
                if (bR && bC) {
                    const double tau = val(*bR) * val(*bC);
                    out.roles.push_back({names, "rama R-C", "Relajación dieléctrica de Debye",
                                         "τ = R·C = " + fmt(tau, "s")});
                    out.frequencies.push_back({names, 1 / (2 * kPi * tau), "pico de pérdidas de la relajación de Debye"});
                } else if (bR && bQ) {
                    const double n = val(*bQ, 1);
                    const double f = std::pow(1 / (val(*bR) * val(*bQ)), 1 / n) / (2 * kPi);
                    out.roles.push_back({names, "rama R-CPE", "Relajación distribuida (Cole-Cole)", describeCPE(n)});
                    out.frequencies.push_back({names, f, "frecuencia central de la relajación Cole-Cole"});
                } else if (bR && bW) {
                    out.roles.push_back({names, "rama R-W", "Transferencia de carga + difusión (Randles)",
                                         "Rct = " + fmt(val(*bR), "Ω")});
                } else {
                    out.roles.push_back({names, "rama", "Rama en serie dentro del paralelo", ""});
                }
            }
        }
        if (pR && pC)
            out.frequencies.push_back({pR->name() + " ‖ " + pC->name(), 1 / (2 * kPi * val(*pR) * val(*pC)),
                                       "relajación de conducción: por debajo domina la fuga DC"});
        if (pR && pQ) {
            const double n = val(*pQ, 1);
            out.frequencies.push_back({pR->name() + " ‖ " + pQ->name(),
                                       std::pow(1 / (val(*pR) * val(*pQ)), 1 / n) / (2 * kPi),
                                       "por debajo la conducción DC supera a la polarización lenta"});
        }
        if (pC && pQ) {
            const double n = val(*pQ, 1);
            if (n < 1) {
                const double w = std::pow(val(*pQ) * std::sin(n * kPi / 2) / val(*pC), 1 / (1 - n));
                out.frequencies.push_back({pC->name() + " ‖ " + pQ->name(), w / (2 * kPi),
                                           "por debajo la polarización lenta (CPE) supera a la capacidad geométrica"});
            }
        }
        firstParallel = false;
    }
    if (seriesR && mainC)
        out.frequencies.push_back({seriesR->name() + " · " + mainC->name(),
                                   1 / (2 * kPi * val(*seriesR) * val(*mainC)),
                                   "por encima la resistencia en serie domina (sube D a alta frecuencia)"});

    // --- material (si hay geometría) ---------------------------------------
    if (c0 > 0) {
        out.material.push_back("C0 = ε0·A/d (celda vacía) = " + fmt(c0, "F"));
        for (const auto* e : c.elements()) {
            const auto branches = c.directParallelBranches();
            const bool direct = std::find(branches.begin(), branches.end(), e->name()) != branches.end() ||
                                c.elements().size() == 1;
            if (!direct) continue;
            char buf[160];
            if (e->prefix() == 'C') {
                std::snprintf(buf, sizeof buf, "εr (%s) = C/C0 = %.4g", e->name().c_str(), val(*e) / c0);
                out.material.push_back(buf);
            } else if (e->prefix() == 'R') {
                const double sigma = geo_->gapM / (val(*e) * geo_->areaM2);
                std::snprintf(buf, sizeof buf, "σ_dc (%s) = d/(R·A) = %.4g S/m  (ρ = %.4g Ω·m)",
                              e->name().c_str(), sigma, 1 / sigma);
                out.material.push_back(buf);
            } else if (e->prefix() == 'Q') {
                const double n = val(*e, 1), w = 2 * kPi * 1e3;
                const double eps = val(*e) * std::pow(w, n - 1) * std::sin(n * kPi / 2) / c0;
                std::snprintf(buf, sizeof buf, "Δε' aportado por %s a 1 kHz = %.4g", e->name().c_str(), eps);
                out.material.push_back(buf);
            }
        }
    }

    // --- resumen ----------------------------------------------------------------
    out.summary.push_back("Topología: " + c.expression());
    for (const auto& r : out.roles) out.summary.push_back(r.element + ": " + r.role);
    return out;
}

}  // namespace engenie
