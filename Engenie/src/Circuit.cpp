#include "engenie/Circuit.hpp"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <set>

#include "engenie/Spectrum.hpp"

namespace engenie {

namespace {
constexpr double kPi = 3.14159265358979323846;
constexpr double kMaxResistance = 1e15;   // 1 PΩ: por encima no es medible
}

double Parameter::clip(double v) const {
    double lo = logScale ? std::max(lower, 1e-300) : lower;
    return std::min(std::max(v, lo), upper);
}

// --------------------------------------------------------------------------
//  Elementos
// --------------------------------------------------------------------------
void Element::addParameter(const std::string& suffix, double value, const std::string& unit,
                           double lower, double upper, bool logScale) {
    Parameter p;
    p.name = suffix.empty() ? name_ : name_ + "." + suffix;
    p.value = value;
    p.unit = unit;
    p.lower = lower;
    p.upper = upper;
    p.logScale = logScale;
    params_.push_back(p);
}

void Element::collectParameters(std::vector<Parameter*>& out) {
    for (auto& p : params_) out.push_back(&p);
}

Resistor::Resistor(std::string name, double r) : Element(std::move(name)) {
    addParameter("", r, "Ω", 0.0, kMaxResistance, true);
}

Capacitor::Capacitor(std::string name, double c) : Element(std::move(name)) {
    addParameter("", c, "F", 0.0, 1.0, true);
}

Inductor::Inductor(std::string name, double l) : Element(std::move(name)) {
    addParameter("", l, "H", 0.0, 1e3, true);
}

ConstantPhaseElement::ConstantPhaseElement(std::string name, double q, double n)
    : Element(std::move(name)) {
    addParameter("Q", q, "S·sⁿ", 0.0, 1.0, true);
    addParameter("n", n, "", 0.0, 1.0, false);
}

Complex ConstantPhaseElement::impedance(double w) const {
    // (jω)^n = ω^n · e^{j nπ/2}
    const double n = v(1);
    const Complex jwn = std::pow(w, n) * Complex(std::cos(n * kPi / 2), std::sin(n * kPi / 2));
    return 1.0 / (v(0) * jwn);
}

Warburg::Warburg(std::string name, double sigma) : Element(std::move(name)) {
    addParameter("", sigma, "Ω·s^-½", 0.0, 1e15, true);
}

// --------------------------------------------------------------------------
//  Combinaciones
// --------------------------------------------------------------------------
Composite::Composite(std::vector<std::unique_ptr<CircuitNode>> children) : children_(std::move(children)) {
    if (children_.size() < 2) throw CircuitSyntaxError("serie/paralelo necesita al menos dos ramas");
}

void Composite::collectParameters(std::vector<Parameter*>& out) {
    for (auto& c : children_) c->collectParameters(out);
}

void Composite::collectElements(std::vector<const Element*>& out) const {
    for (const auto& c : children_) c->collectElements(out);
}

std::vector<std::unique_ptr<CircuitNode>> Composite::cloneChildren() const {
    std::vector<std::unique_ptr<CircuitNode>> out;
    out.reserve(children_.size());
    for (const auto& c : children_) out.push_back(c->clone());
    return out;
}

Complex Series::impedance(double omega) const {
    Complex z = 0.0;
    for (const auto& c : children_) z += c->impedance(omega);
    return z;
}

std::string Series::toString() const {
    std::string s;
    for (std::size_t i = 0; i < children_.size(); ++i) s += (i ? "-" : "") + children_[i]->toString();
    return s;
}

Complex Parallel::impedance(double omega) const {
    Complex y = 0.0;
    for (const auto& c : children_) y += 1.0 / c->impedance(omega);
    return 1.0 / y;
}

std::string Parallel::toString() const {
    std::string s = "p(";
    for (std::size_t i = 0; i < children_.size(); ++i) s += (i ? "," : "") + children_[i]->toString();
    return s + ")";
}

// --------------------------------------------------------------------------
//  Fábrica
// --------------------------------------------------------------------------
ElementFactory::ElementFactory() {
    registerType('R', [](const std::string& n) { return std::make_unique<Resistor>(n); });
    registerType('C', [](const std::string& n) { return std::make_unique<Capacitor>(n); });
    registerType('L', [](const std::string& n) { return std::make_unique<Inductor>(n); });
    registerType('Q', [](const std::string& n) { return std::make_unique<ConstantPhaseElement>(n); });
    registerType('W', [](const std::string& n) { return std::make_unique<Warburg>(n); });
}

ElementFactory& ElementFactory::instance() {
    static ElementFactory f;
    return f;
}

void ElementFactory::registerType(char prefix, Creator creator) { creators_[prefix] = std::move(creator); }

std::unique_ptr<Element> ElementFactory::create(const std::string& name) const {
    auto it = creators_.find(name.empty() ? '\0' : name[0]);
    if (it == creators_.end())
        throw CircuitSyntaxError("Elemento '" + name + "': prefijo desconocido (use " + prefixes() + ")");
    return it->second(name);
}

std::string ElementFactory::prefixes() const {
    std::string s;
    for (const auto& kv : creators_) s += (s.empty() ? "" : ", ") + std::string(1, kv.first);
    return s;
}

// --------------------------------------------------------------------------
//  Parser
// --------------------------------------------------------------------------
namespace {

class ParserImpl {
public:
    explicit ParserImpl(const std::string& t) : s_(t) {}

    std::unique_ptr<CircuitNode> run() {
        skip();
        if (p_ >= s_.size()) throw CircuitSyntaxError("La expresión del circuito está vacía");
        auto node = series();
        skip();
        if (p_ != s_.size())
            throw CircuitSyntaxError("Sobra texto a partir de '" + s_.substr(p_) + "'");
        return node;
    }

private:
    void skip() { while (p_ < s_.size() && std::isspace(static_cast<unsigned char>(s_[p_]))) ++p_; }
    char peek() { skip(); return p_ < s_.size() ? s_[p_] : '\0'; }

    std::unique_ptr<CircuitNode> series() {
        std::vector<std::unique_ptr<CircuitNode>> items;
        items.push_back(term());
        while (peek() == '-') { ++p_; items.push_back(term()); }
        if (items.size() == 1) return std::move(items[0]);
        return std::make_unique<Series>(std::move(items));
    }

    std::unique_ptr<CircuitNode> term() {
        skip();
        if (s_.compare(p_, 2, "p(") == 0) {
            p_ += 2;
            std::vector<std::unique_ptr<CircuitNode>> branches;
            branches.push_back(series());
            while (peek() == ',') { ++p_; branches.push_back(series()); }
            if (peek() != ')') throw CircuitSyntaxError("Falta ')' en un paralelo");
            ++p_;
            if (branches.size() < 2) throw CircuitSyntaxError("Un paralelo p(...) necesita al menos dos ramas");
            return std::make_unique<Parallel>(std::move(branches));
        }
        return element();
    }

    std::unique_ptr<CircuitNode> element() {
        skip();
        std::size_t start = p_;
        if (p_ < s_.size() && std::isupper(static_cast<unsigned char>(s_[p_]))) {
            ++p_;
            while (p_ < s_.size() && (std::isalnum(static_cast<unsigned char>(s_[p_])) || s_[p_] == '_')) ++p_;
        }
        if (p_ == start) {
            if (p_ >= s_.size()) throw CircuitSyntaxError("La expresión termina de forma inesperada");
            throw CircuitSyntaxError(std::string("Símbolo inesperado '") + s_[p_] + "'");
        }
        std::string name = s_.substr(start, p_ - start);
        if (!names_.insert(name).second) throw CircuitSyntaxError("El nombre '" + name + "' está repetido");
        return ElementFactory::instance().create(name);
    }

    const std::string& s_;
    std::size_t p_ = 0;
    std::set<std::string> names_;
};

}  // namespace

std::unique_ptr<CircuitNode> CircuitParser::parse(const std::string& text) { return ParserImpl(text).run(); }

// --------------------------------------------------------------------------
//  Circuit
// --------------------------------------------------------------------------
Circuit::Circuit(const std::string& expression) : root_(CircuitParser::parse(expression)) {
    expression_ = root_->toString();
    rebuild();
}

Circuit::Circuit(const Circuit& other)
    : expression_(other.expression_), root_(other.root_->clone()) {
    rebuild();
}

Circuit& Circuit::operator=(const Circuit& other) {
    if (this != &other) {
        expression_ = other.expression_;
        root_ = other.root_->clone();
        rebuild();
    }
    return *this;
}

void Circuit::rebuild() {
    params_.clear();
    root_->collectParameters(params_);
}

Parameter* Circuit::find(const std::string& name) {
    for (auto* p : params_)
        if (p->name == name) return p;
    return nullptr;
}

std::size_t Circuit::freeParameterCount() const {
    return static_cast<std::size_t>(std::count_if(params_.begin(), params_.end(),
                                                  [](const Parameter* p) { return !p->fixed; }));
}

std::vector<const Element*> Circuit::elements() const {
    std::vector<const Element*> out;
    root_->collectElements(out);
    return out;
}

Complex Circuit::impedance(double frequency) const { return root_->impedance(2 * kPi * frequency); }

std::vector<Complex> Circuit::impedance(const std::vector<double>& frequency) const {
    std::vector<Complex> z;
    z.reserve(frequency.size());
    for (double f : frequency) z.push_back(impedance(f));
    return z;
}

void Circuit::setValues(const std::map<std::string, double>& values) {
    for (auto* p : params_) {
        auto it = values.find(p->name);
        if (it != values.end()) p->value = p->clip(it->second);
    }
}

std::map<std::string, double> Circuit::values() const {
    std::map<std::string, double> out;
    for (const auto* p : params_) out[p->name] = p->value;
    return out;
}

namespace {
void visitBranches(const CircuitNode& node, bool parentParallel, std::vector<std::string>& out) {
    if (auto* el = dynamic_cast<const Element*>(&node)) {
        if (parentParallel) out.push_back(el->name());
        return;
    }
    const auto& comp = dynamic_cast<const Composite&>(node);
    const bool isPar = dynamic_cast<const Parallel*>(&node) != nullptr;
    for (const auto& c : comp.children()) visitBranches(*c, isPar, out);
}
}  // namespace

std::vector<std::string> Circuit::directParallelBranches() const {
    std::vector<std::string> out;
    visitBranches(*root_, false, out);
    return out;
}

std::vector<std::string> Circuit::topLevelSeries() const {
    std::vector<std::string> out;
    if (auto* el = dynamic_cast<const Element*>(root_.get())) {
        out.push_back(el->name());
    } else if (auto* s = dynamic_cast<const Series*>(root_.get())) {
        for (const auto& c : s->children())
            if (auto* e = dynamic_cast<const Element*>(c.get())) out.push_back(e->name());
    }
    return out;
}

void Circuit::guessFrom(const ImpedanceSpectrum& data, double fmin, double fmax) {
    auto idx = data.selection(fmin, fmax);
    if (idx.empty()) return;
    const std::size_t lo = idx.front(), hi = idx.back();
    double modMax = 0.0, modMin = 1e300;
    for (auto i : idx) { modMax = std::max(modMax, data.modulus(i)); modMin = std::min(modMin, data.modulus(i)); }
    const double cpHigh = std::fabs(data.cp(hi)), cpLow = std::fabs(data.cp(lo));
    const double wLow = data.omega(lo);
    const auto branches = directParallelBranches();
    auto inParallel = [&](const std::string& n) {
        return std::find(branches.begin(), branches.end(), n) != branches.end();
    };
    // el primer capacitor toma la capacidad de alta frecuencia; los demás,
    // la de baja frecuencia (polarización lenta / interfacial)
    std::size_t seenC = 0;

    for (auto* p : params_) {
        const std::string base = p->name.substr(0, p->name.find('.'));
        const char kind = base[0];
        if (kind == 'C') p->value = seenC++ == 0 ? cpHigh : 3 * std::max(cpLow, cpHigh);
        else if (kind == 'R') p->value = inParallel(base) ? 10 * modMax : 0.01 * modMin;
        else if (kind == 'L') p->value = 1e-6;
        else if (kind == 'W') p->value = modMax * std::sqrt(wLow) / 2;
        else if (kind == 'Q') {
            const double n = 0.7;
            if (p->name.size() > 2 && p->name.compare(p->name.size() - 2, 2, ".n") == 0) p->value = n;
            else {
                double extra = std::max(cpLow - cpHigh, 0.1 * cpLow);
                p->value = extra * std::pow(wLow, 1 - n) / std::sin(n * kPi / 2);
            }
        }
        p->value = p->clip(p->value);
        p->stderr_ = std::numeric_limits<double>::quiet_NaN();
    }
}

Json Circuit::toJson() const {
    Json j = Json::object();
    j["expression"] = expression_;
    Json ps = Json::object();
    for (const auto* p : params_) {
        Json q = Json::object();
        q["value"] = p->value;
        q["stderr"] = p->stderr_;
        q["unit"] = p->unit;
        q["fixed"] = p->fixed;
        ps[p->name] = q;
    }
    j["parameters"] = ps;
    return j;
}

}  // namespace engenie
