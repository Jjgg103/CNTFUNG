#include "engenie/Optimizer.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace engenie {

namespace {
Vector project(Vector x, const Vector& lo, const Vector& hi) {
    for (std::size_t i = 0; i < x.size(); ++i) x[i] = std::min(std::max(x[i], lo[i]), hi[i]);
    return x;
}
double halfSq(const Vector& r) {
    double s = 0.0;
    for (double v : r) s += v * v;
    return 0.5 * s;
}
}  // namespace

Matrix LevenbergMarquardt::jacobian(const LeastSquaresProblem& problem, const Vector& x, const Vector& r0,
                                    int& evals) {
    const auto lo = problem.lowerBounds(), hi = problem.upperBounds();
    Matrix J(r0.size(), x.size());
    for (std::size_t j = 0; j < x.size(); ++j) {
        const double h = 1e-6 * std::max(1.0, std::fabs(x[j]));
        Vector xp = x, xm = x;
        xp[j] = std::min(x[j] + h, hi[j]);
        xm[j] = std::max(x[j] - h, lo[j]);
        const double dx = xp[j] - xm[j];
        if (dx <= 0) continue;
        const Vector rp = problem.residuals(xp);
        const Vector rm = (xm[j] == x[j]) ? r0 : problem.residuals(xm);
        evals += 2;
        for (std::size_t i = 0; i < r0.size(); ++i) J(i, j) = (rp[i] - rm[i]) / dx;
    }
    return J;
}

OptimizerResult LevenbergMarquardt::minimize(const LeastSquaresProblem& problem, Vector x0) const {
    const auto lo = problem.lowerBounds(), hi = problem.upperBounds();
    OptimizerResult res;
    Vector x = project(std::move(x0), lo, hi);
    Vector r = problem.residuals(x);
    res.evaluations = 1;
    double cost = halfSq(r);
    double lambda = opts_.lambda0;
    const std::size_t n = x.size();
    res.message = "máximo de iteraciones";

    Matrix J;
    bool needJ = true;
    for (int it = 0; it < opts_.maxIterations; ++it) {
        res.iterations = it + 1;
        if (needJ) {
            J = jacobian(problem, x, r, res.evaluations);
            needJ = false;
        }
        const Matrix A = J.gram();
        const Vector g = J.transposeTimes(r);
        double gmax = 0.0;
        for (double v : g) gmax = std::max(gmax, std::fabs(v));
        if (gmax < opts_.gtol) { res.converged = true; res.message = "gradiente nulo"; break; }

        bool improved = false;
        while (lambda < 1e16) {
            Matrix M = A;
            for (std::size_t i = 0; i < n; ++i) M(i, i) += lambda * std::max(A(i, i), 1e-12);
            Vector step;
            try {
                Vector minusG(n);
                for (std::size_t i = 0; i < n; ++i) minusG[i] = -g[i];
                step = solve(M, minusG);
            } catch (const std::runtime_error&) {
                lambda *= 10;
                continue;
            }
            Vector xn(n);
            for (std::size_t i = 0; i < n; ++i) xn[i] = x[i] + step[i];
            xn = project(xn, lo, hi);
            Vector rn = problem.residuals(xn);
            ++res.evaluations;
            const double cn = halfSq(rn);
            if (std::isfinite(cn) && cn < cost) {
                double stepNorm = 0.0, xNorm = 0.0;
                for (std::size_t i = 0; i < n; ++i) {
                    stepNorm += (xn[i] - x[i]) * (xn[i] - x[i]);
                    xNorm += x[i] * x[i];
                }
                const double rel = (cost - cn) / std::max(cost, 1e-300);
                x = std::move(xn);
                r = std::move(rn);
                cost = cn;
                lambda = std::max(lambda / 3.0, 1e-15);
                improved = true;
                needJ = true;
                if (rel < opts_.ftol) { res.converged = true; res.message = "cambio de costo < ftol"; }
                else if (std::sqrt(stepNorm) < opts_.xtol * (std::sqrt(xNorm) + opts_.xtol)) {
                    res.converged = true;
                    res.message = "paso < xtol";
                }
                break;
            }
            lambda *= 4.0;
        }
        if (!improved) { res.converged = true; res.message = "no se encontró un paso que mejore (mínimo local)"; break; }
        if (res.converged) break;
    }
    res.x = x;
    res.residuals = r;
    res.cost = cost;
    res.jacobian = jacobian(problem, x, r, res.evaluations);
    return res;
}

}  // namespace engenie
