// Engenie: optimizador de Levenberg–Marquardt con límites (proyección).
#pragma once

#include <functional>
#include <string>

#include "engenie/LinearAlgebra.hpp"

namespace engenie {

/// Interfaz de un problema de mínimos cuadrados no lineales: min ½‖r(x)‖².
class LeastSquaresProblem {
public:
    virtual ~LeastSquaresProblem() = default;
    virtual std::size_t dimension() const = 0;
    virtual Vector residuals(const Vector& x) const = 0;
    virtual Vector lowerBounds() const = 0;
    virtual Vector upperBounds() const = 0;
};

struct OptimizerOptions {
    int maxIterations = 300;
    double ftol = 1e-12;      // cambio relativo del costo
    double xtol = 1e-10;      // tamaño relativo del paso
    double gtol = 1e-12;      // gradiente
    double lambda0 = 1e-3;
};

struct OptimizerResult {
    Vector x;
    Vector residuals;
    Matrix jacobian;          // en la solución
    double cost = 0.0;        // ½‖r‖²
    int iterations = 0;
    int evaluations = 0;
    bool converged = false;
    std::string message;
};

/// Levenberg–Marquardt con escalado de Marquardt (diag(JᵀJ)) y jacobiano por
/// diferencias finitas centradas. Los límites se imponen proyectando cada paso.
class LevenbergMarquardt {
public:
    explicit LevenbergMarquardt(OptimizerOptions opts = {}) : opts_(opts) {}
    OptimizerResult minimize(const LeastSquaresProblem& problem, Vector x0) const;
    static Matrix jacobian(const LeastSquaresProblem& problem, const Vector& x, const Vector& r0, int& evals);

private:
    OptimizerOptions opts_;
};

}  // namespace engenie
