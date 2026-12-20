// Engenie: modelo de circuitos equivalentes.
//
// Un circuito es un árbol (patrón Composite):
//   hojas  -> Element: Resistor, Capacitor, Inductor, ConstantPhaseElement, Warburg
//   nodos  -> Series (Z = ΣZi) y Parallel (1/Z = Σ1/Zi)
// La notación textual es la misma que la del simulador en Python:
//   "Rs-p(Cinf,Rp,Q1)"  =  Rs en serie con (Cinf ‖ Rp ‖ Q1)
#pragma once

#include <complex>
#include <functional>
#include <limits>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

#include "engenie/Json.hpp"

namespace engenie {

using Complex = std::complex<double>;

/// Parámetro ajustable de un elemento.
struct Parameter {
    std::string name;          // "R1", "Q1.Q", "Q1.n"
    double value = 0.0;
    std::string unit;
    double lower = 0.0;
    double upper = 1e300;
    bool logScale = true;      // el optimizador trabaja con log10(valor)
    bool fixed = false;
    double stderr_ = std::numeric_limits<double>::quiet_NaN();

    double clip(double v) const;
};

class Element;

/// Nodo abstracto del árbol del circuito.
class CircuitNode {
public:
    virtual ~CircuitNode() = default;
    virtual Complex impedance(double omega) const = 0;
    virtual std::string toString() const = 0;
    virtual std::unique_ptr<CircuitNode> clone() const = 0;
    virtual void collectParameters(std::vector<Parameter*>& out) = 0;
    virtual void collectElements(std::vector<const Element*>& out) const = 0;
};

/// Elemento de dos terminales (hoja).
class Element : public CircuitNode {
public:
    explicit Element(std::string name) : name_(std::move(name)) {}

    const std::string& name() const { return name_; }
    virtual char prefix() const = 0;
    virtual std::string kind() const = 0;
    const std::vector<Parameter>& parameters() const { return params_; }

    std::string toString() const override { return name_; }
    void collectParameters(std::vector<Parameter*>& out) override;
    void collectElements(std::vector<const Element*>& out) const override { out.push_back(this); }

protected:
    void addParameter(const std::string& suffix, double value, const std::string& unit,
                      double lower, double upper, bool logScale);
    double v(std::size_t i) const { return params_[i].value; }

    std::string name_;
    std::vector<Parameter> params_;
};

class Resistor final : public Element {
public:
    explicit Resistor(std::string name, double r = 1e3);
    char prefix() const override { return 'R'; }
    std::string kind() const override { return "resistencia"; }
    Complex impedance(double) const override { return {v(0), 0.0}; }
    std::unique_ptr<CircuitNode> clone() const override { return std::make_unique<Resistor>(*this); }
};

class Capacitor final : public Element {
public:
    explicit Capacitor(std::string name, double c = 1e-9);
    char prefix() const override { return 'C'; }
    std::string kind() const override { return "capacitor"; }
    Complex impedance(double w) const override { return 1.0 / Complex(0.0, w * v(0)); }
    std::unique_ptr<CircuitNode> clone() const override { return std::make_unique<Capacitor>(*this); }
};

class Inductor final : public Element {
public:
    explicit Inductor(std::string name, double l = 1e-6);
    char prefix() const override { return 'L'; }
    std::string kind() const override { return "inductor"; }
    Complex impedance(double w) const override { return {0.0, w * v(0)}; }
    std::unique_ptr<CircuitNode> clone() const override { return std::make_unique<Inductor>(*this); }
};

/// Elemento de fase constante: Z = 1 / (Q (jω)^n).
class ConstantPhaseElement final : public Element {
public:
    explicit ConstantPhaseElement(std::string name, double q = 1e-10, double n = 0.8);
    char prefix() const override { return 'Q'; }
    std::string kind() const override { return "CPE"; }
    Complex impedance(double w) const override;
    std::unique_ptr<CircuitNode> clone() const override {
        return std::make_unique<ConstantPhaseElement>(*this);
    }
};

/// Warburg semi-infinito: Z = σ (1 − j) / √ω.
class Warburg final : public Element {
public:
    explicit Warburg(std::string name, double sigma = 1e5);
    char prefix() const override { return 'W'; }
    std::string kind() const override { return "Warburg"; }
    Complex impedance(double w) const override { return v(0) * Complex(1.0, -1.0) / std::sqrt(w); }
    std::unique_ptr<CircuitNode> clone() const override { return std::make_unique<Warburg>(*this); }
};

/// Nodo con hijos (serie o paralelo).
class Composite : public CircuitNode {
public:
    explicit Composite(std::vector<std::unique_ptr<CircuitNode>> children);
    const std::vector<std::unique_ptr<CircuitNode>>& children() const { return children_; }
    void collectParameters(std::vector<Parameter*>& out) override;
    void collectElements(std::vector<const Element*>& out) const override;

protected:
    std::vector<std::unique_ptr<CircuitNode>> cloneChildren() const;
    std::vector<std::unique_ptr<CircuitNode>> children_;
};

class Series final : public Composite {
public:
    using Composite::Composite;
    Complex impedance(double omega) const override;
    std::string toString() const override;
    std::unique_ptr<CircuitNode> clone() const override { return std::make_unique<Series>(cloneChildren()); }
};

class Parallel final : public Composite {
public:
    using Composite::Composite;
    Complex impedance(double omega) const override;
    std::string toString() const override;
    std::unique_ptr<CircuitNode> clone() const override { return std::make_unique<Parallel>(cloneChildren()); }
};

/// Fábrica de elementos por letra (R, C, L, Q, W). Ampliable con registerType().
class ElementFactory {
public:
    using Creator = std::function<std::unique_ptr<Element>(const std::string& name)>;
    static ElementFactory& instance();
    void registerType(char prefix, Creator creator);
    bool knows(char prefix) const { return creators_.count(prefix) > 0; }
    std::unique_ptr<Element> create(const std::string& name) const;
    std::string prefixes() const;

private:
    ElementFactory();
    std::map<char, Creator> creators_;
};

class CircuitSyntaxError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

/// Analizador de expresiones:  serie := término ('-' término)* ;
///                             término := 'p(' serie (',' serie)+ ')' | NOMBRE
class CircuitParser {
public:
    static std::unique_ptr<CircuitNode> parse(const std::string& text);
};

class ImpedanceSpectrum;

/// Circuito completo: árbol + acceso plano a los parámetros + utilidades.
class Circuit {
public:
    explicit Circuit(const std::string& expression);
    Circuit(const Circuit& other);
    Circuit& operator=(const Circuit& other);
    Circuit(Circuit&&) noexcept = default;
    Circuit& operator=(Circuit&&) noexcept = default;

    const std::string& expression() const { return expression_; }
    const CircuitNode& root() const { return *root_; }
    std::vector<Parameter*>& parameters() { return params_; }
    const std::vector<Parameter*>& parameters() const { return params_; }
    Parameter* find(const std::string& name);
    std::size_t freeParameterCount() const;
    std::vector<const Element*> elements() const;

    Complex impedance(double frequency) const;          // f en Hz
    std::vector<Complex> impedance(const std::vector<double>& frequency) const;

    void setValues(const std::map<std::string, double>& values);
    std::map<std::string, double> values() const;

    /// Valores iniciales razonables a partir de un espectro medido.
    void guessFrom(const ImpedanceSpectrum& data, double fmin, double fmax);

    /// Nombres de los elementos que son rama directa de un paralelo.
    std::vector<std::string> directParallelBranches() const;
    /// Nombres de los elementos en serie en la raíz (fuera de cualquier paralelo).
    std::vector<std::string> topLevelSeries() const;

    Json toJson() const;

private:
    void rebuild();

    std::string expression_;
    std::unique_ptr<CircuitNode> root_;
    std::vector<Parameter*> params_;
};

}  // namespace engenie
