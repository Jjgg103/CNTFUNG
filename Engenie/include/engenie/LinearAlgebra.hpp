// Engenie: álgebra lineal densa para problemas pequeños (decenas de incógnitas).
#pragma once

#include <cstddef>
#include <vector>

namespace engenie {

using Vector = std::vector<double>;

/// Matriz densa almacenada por filas.
class Matrix {
public:
    Matrix() = default;
    Matrix(std::size_t rows, std::size_t cols, double fill = 0.0)
        : rows_(rows), cols_(cols), data_(rows * cols, fill) {}

    static Matrix identity(std::size_t n);

    std::size_t rows() const { return rows_; }
    std::size_t cols() const { return cols_; }
    double& operator()(std::size_t r, std::size_t c) { return data_[r * cols_ + c]; }
    double operator()(std::size_t r, std::size_t c) const { return data_[r * cols_ + c]; }

    Matrix transpose() const;
    Matrix operator*(const Matrix& b) const;
    Vector operator*(const Vector& v) const;
    /// AᵀA sin formar Aᵀ explícitamente.
    Matrix gram() const;
    /// Aᵀv.
    Vector transposeTimes(const Vector& v) const;

private:
    std::size_t rows_ = 0, cols_ = 0;
    std::vector<double> data_;
};

/// Resuelve A x = b (A cuadrada) por eliminación gaussiana con pivoteo parcial.
/// Lanza std::runtime_error si A es singular.
Vector solve(Matrix a, Vector b);

/// Inversa por Gauss-Jordan; devuelve la pseudo-inversa aproximada si A es casi singular
/// (los pivotes nulos se dejan en cero).
Matrix inverse(const Matrix& a);

/// Mínimos cuadrados min ‖A x − b‖ por QR de Householder (A: m×n, m ≥ n).
Vector leastSquares(Matrix a, Vector b);

double dot(const Vector& a, const Vector& b);
double norm2(const Vector& a);   // suma de cuadrados

}  // namespace engenie
