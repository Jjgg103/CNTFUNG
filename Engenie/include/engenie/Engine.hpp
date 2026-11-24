// Engenie: fachada del motor. Recibe una petición JSON y devuelve una respuesta JSON.
//
// Tareas ("task"):
//   identify  -> validación Kramers-Kronig + búsqueda del circuito equivalente
//   fit       -> ajuste de un circuito dado
//   simulate  -> impedancia de un circuito en unas frecuencias
//   validate  -> solo Kramers-Kronig
//   info      -> versión, elementos y mutaciones disponibles
// Versiones ("options.mode" en identify): "full" (defecto, R C L Q W) o
// "classic" (solo circuitos RLC: R, L y C).
// Formato completo en docs/PROTOCOLO_JSON.md.
#pragma once

#include <functional>
#include <string>

#include "engenie/Json.hpp"

namespace engenie {

constexpr const char* kEngineName = "Engenie";
constexpr const char* kEngineVersion = "1.0.0";
constexpr int kProtocolVersion = 1;

class Engine {
public:
    /// Recibe mensajes de progreso: (etapa, hechos, total).
    using Progress = std::function<void(const std::string&, int, int)>;

    explicit Engine(Progress progress = nullptr) : progress_(std::move(progress)) {}

    /// Nunca lanza: los errores se devuelven como {"status": "error", "error": "..."}.
    Json handle(const Json& request) const;

private:
    Json identify(const Json& req) const;
    Json fit(const Json& req) const;
    Json simulate(const Json& req) const;
    Json validate(const Json& req) const;
    Json info() const;

    Progress progress_;
};

}  // namespace engenie
