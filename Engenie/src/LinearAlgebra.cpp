#include "engenie/LinearAlgebra.hpp"

#include <cmath>
#include <stdexcept>
#include <utility>

namespace engenie {

Matrix Matrix::identity(std::size_t n) {
    Matrix m(n, n);
    for (std::size_t i = 0; i < n; ++i) m(i, i) = 1.0;
    return m;
}

Matrix Matrix::transpose() const {
    Matrix t(cols_, rows_);
    for (std::size_t r = 0; r < rows_; ++r)
        for (std::size_t c = 0; c < cols_; ++c) t(c, r) = (*this)(r, c);
    return t;
}

Matrix Matrix::operator*(const Matrix& b) const {
    if (cols_ != b.rows_) throw std::invalid_argument("Matrix: dimensiones incompatibles");
    Matrix out(rows_, b.cols_);
    for (std::size_t i = 0; i < rows_; ++i)
        for (std::size_t k = 0; k < cols_; ++k) {
            double a = (*this)(i, k);
            if (a == 0.0) continue;
            for (std::size_t j = 0; j < b.cols_; ++j) out(i, j) += a * b(k, j);
        }
    return out;
}

Vector Matrix::operator*(const Vector& v) const {
    Vector out(rows_, 0.0);
    for (std::size_t i = 0; i < rows_; ++i)
        for (std::size_t j = 0; j < cols_; ++j) out[i] += (*this)(i, j) * v[j];
    return out;
}

Matrix Matrix::gram() const {
    Matrix g(cols_, cols_);
    for (std::size_t r = 0; r < rows_; ++r)
        for (std::size_t i = 0; i < cols_; ++i) {
            double a = (*this)(r, i);
            if (a == 0.0) continue;
            for (std::size_t j = i; j < cols_; ++j) g(i, j) += a * (*this)(r, j);
        }
    for (std::size_t i = 0; i < cols_; ++i)
        for (std::size_t j = 0; j < i; ++j) g(i, j) = g(j, i);
    return g;
}

Vector Matrix::transposeTimes(const Vector& v) const {
    Vector out(cols_, 0.0);
    for (std::size_t r = 0; r < rows_; ++r)
        for (std::size_t c = 0; c < cols_; ++c) out[c] += (*this)(r, c) * v[r];
    return out;
}

Vector solve(Matrix a, Vector b) {
    const std::size_t n = a.rows();
    for (std::size_t k = 0; k < n; ++k) {
        std::size_t piv = k;
        for (std::size_t i = k + 1; i < n; ++i)
            if (std::fabs(a(i, k)) > std::fabs(a(piv, k))) piv = i;
        if (std::fabs(a(piv, k)) < 1e-300) throw std::runtime_error("solve: matriz singular");
        if (piv != k) {
            for (std::size_t j = 0; j < n; ++j) std::swap(a(k, j), a(piv, j));
            std::swap(b[k], b[piv]);
        }
        for (std::size_t i = k + 1; i < n; ++i) {
            double f = a(i, k) / a(k, k);
            if (f == 0.0) continue;
            for (std::size_t j = k; j < n; ++j) a(i, j) -= f * a(k, j);
            b[i] -= f * b[k];
        }
    }
    Vector x(n);
    for (std::size_t i = n; i-- > 0;) {
        double s = b[i];
        for (std::size_t j = i + 1; j < n; ++j) s -= a(i, j) * x[j];
        x[i] = s / a(i, i);
    }
    return x;
}

Matrix inverse(const Matrix& a) {
    const std::size_t n = a.rows();
    Matrix m = a, inv = Matrix::identity(n);
    // escala de referencia para decidir qué pivote es "cero"
    double scale = 0.0;
    for (std::size_t i = 0; i < n; ++i) scale = std::fmax(scale, std::fabs(a(i, i)));
    const double tiny = 1e-14 * (scale > 0 ? scale : 1.0);
    std::vector<bool> dead(n, false);
    for (std::size_t k = 0; k < n; ++k) {
        std::size_t piv = k;
        for (std::size_t i = k + 1; i < n; ++i)
            if (std::fabs(m(i, k)) > std::fabs(m(piv, k))) piv = i;
        if (std::fabs(m(piv, k)) < tiny) { dead[k] = true; continue; }
        if (piv != k)
            for (std::size_t j = 0; j < n; ++j) {
                std::swap(m(k, j), m(piv, j));
                std::swap(inv(k, j), inv(piv, j));
            }
        double d = m(k, k);
        for (std::size_t j = 0; j < n; ++j) { m(k, j) /= d; inv(k, j) /= d; }
        for (std::size_t i = 0; i < n; ++i) {
            if (i == k) continue;
            double f = m(i, k);
            if (f == 0.0) continue;
            for (std::size_t j = 0; j < n; ++j) { m(i, j) -= f * m(k, j); inv(i, j) -= f * inv(k, j); }
        }
    }
    for (std::size_t k = 0; k < n; ++k)
        if (dead[k])
            for (std::size_t j = 0; j < n; ++j) inv(k, j) = inv(j, k) = std::nan("");
    return inv;
}

Vector leastSquares(Matrix a, Vector b) {
    const std::size_t m = a.rows(), n = a.cols();
    if (m < n) throw std::invalid_argument("leastSquares: menos ecuaciones que incógnitas");
    for (std::size_t k = 0; k < n; ++k) {
        double alpha = 0.0;
        for (std::size_t i = k; i < m; ++i) alpha += a(i, k) * a(i, k);
        alpha = std::sqrt(alpha);
        if (alpha == 0.0) continue;
        if (a(k, k) > 0) alpha = -alpha;
        Vector v(m, 0.0);
        v[k] = a(k, k) - alpha;
        for (std::size_t i = k + 1; i < m; ++i) v[i] = a(i, k);
        double vv = 0.0;
        for (std::size_t i = k; i < m; ++i) vv += v[i] * v[i];
        if (vv == 0.0) continue;
        for (std::size_t j = k; j < n; ++j) {
            double s = 0.0;
            for (std::size_t i = k; i < m; ++i) s += v[i] * a(i, j);
            s = 2.0 * s / vv;
            for (std::size_t i = k; i < m; ++i) a(i, j) -= s * v[i];
        }
        double s = 0.0;
        for (std::size_t i = k; i < m; ++i) s += v[i] * b[i];
        s = 2.0 * s / vv;
        for (std::size_t i = k; i < m; ++i) b[i] -= s * v[i];
    }
    Vector x(n, 0.0);
    for (std::size_t i = n; i-- > 0;) {
        double s = b[i];
        for (std::size_t j = i + 1; j < n; ++j) s -= a(i, j) * x[j];
        x[i] = std::fabs(a(i, i)) > 1e-300 ? s / a(i, i) : 0.0;
    }
    return x;
}

double dot(const Vector& a, const Vector& b) {
    double s = 0.0;
    for (std::size_t i = 0; i < a.size(); ++i) s += a[i] * b[i];
    return s;
}

double norm2(const Vector& a) { return dot(a, a); }

}  // namespace engenie
