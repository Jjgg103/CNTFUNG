// Engenie: interpretación física del circuito identificado.
//
// Asigna un papel físico probable a cada elemento según su posición en la
// topología, calcula frecuencias características (f = 1/(2πRC) o la
// equivalente para un CPE) y, si se da la geometría de la celda de placas
// paralelas (área A y separación d), convierte a magnitudes del material:
//     C0 = ε0·A/d,  εr = C/C0,  σ = d/(R·A).
#pragma once

#include <optional>
#include <string>
#include <vector>

#include "engenie/Circuit.hpp"
#include "engenie/Json.hpp"

namespace engenie {

struct Geometry {
    double areaM2 = 0.0;
    double gapM = 0.0;
    double vacuumCapacitance() const;   // C0 = ε0 A / d
};

struct ElementRole {
    std::string element;
    std::string kind;
    std::string role;
    std::string detail;
};

struct CharacteristicFrequency {
    std::string between;        // "Rp ‖ Q1"
    double frequencyHz = 0.0;
    std::string meaning;
};

struct Interpretation {
    std::vector<ElementRole> roles;
    std::vector<CharacteristicFrequency> frequencies;
    std::vector<std::string> material;   // permitividad, conductividad...
    std::vector<std::string> summary;
    Json toJson() const;
};

class PhysicalInterpreter {
public:
    explicit PhysicalInterpreter(std::optional<Geometry> geometry = std::nullopt) : geo_(geometry) {}
    Interpretation interpret(const Circuit& c) const;

private:
    static std::string describeCPE(double n);
    std::optional<Geometry> geo_;
};

}  // namespace engenie
