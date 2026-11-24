// Engenie: identificación del circuito equivalente.
//
// 1. Se ajusta una BIBLIOTECA de topologías típicas (dieléctricos, electroquímica,
//    RLC...).
// 2. BÚSQUEDA ESTRUCTURAL (beam search): a los mejores modelos se les aplican
//    MUTACIONES (añadir R en serie, poner un C/R en paralelo con un elemento,
//    convertir C en CPE, añadir una rama R-C / R-Q, añadir un arco p(R,C) en
//    serie, añadir Warburg...). Las topologías equivalentes se eliminan
//    mediante una forma canónica (serie y paralelo son conmutativos).
// 3. Cada candidato se ajusta por CNLS en paralelo (hilos) y se ordena por AIC
//    o BIC. El mejor es el de menor criterio entre los IDENTIFICABLES (todos
//    sus parámetros determinados por los datos).
//
// Versión «classic» (SearchMode::Classic): la misma búsqueda restringida a
// circuitos RLC clásicos: classicLibrary() + MutationSet::classic() y
// allowedElements = "RLC".
#pragma once

#include <functional>
#include <memory>
#include <string>
#include <vector>

#include "engenie/Circuit.hpp"
#include "engenie/Fitter.hpp"
#include "engenie/Spectrum.hpp"

namespace engenie {

/// Árbol estructural (solo topología + nombres), fácil de transformar.
struct Topology {
    enum class Kind { Element, Series, Parallel };
    Kind kind = Kind::Element;
    std::string name;                 // solo para elementos
    std::vector<Topology> children;

    static Topology fromCircuit(const CircuitNode& node);
    static Topology fromExpression(const std::string& expr);
    static Topology element(std::string n);
    static Topology series(std::vector<Topology> c);
    static Topology parallel(std::vector<Topology> c);

    std::string toString() const;
    /// Forma canónica: nombres -> letra del tipo, hijos ordenados, anidamientos
    /// iguales aplanados. Dos topologías equivalentes tienen la misma forma.
    std::string canonical() const;
    void normalize();                 // aplana serie(serie(...)) y p(p(...))
    void collectNames(std::vector<std::string>& out) const;
    std::size_t parameterCount() const;
    /// true si hay elementos redundantes (dos R/C/L en paralelo directo o dos
    /// R/C/L en la misma serie): sus valores no serían identificables.
    bool isRedundant() const;
};

/// Una mutación produce topologías nuevas a partir de una existente.
class Mutation {
public:
    virtual ~Mutation() = default;
    virtual std::string name() const = 0;
    virtual std::vector<Topology> apply(const Topology& t) const = 0;
};

/// Conjunto de mutaciones disponibles (patrón Strategy, ampliable).
class MutationSet {
public:
    static MutationSet standard();
    /// Solo R, L y C: sin CPE ni Warburg (versión «classic»).
    static MutationSet classic();
    void add(std::unique_ptr<Mutation> m) { mutations_.push_back(std::move(m)); }
    std::vector<Topology> neighbours(const Topology& t) const;
    std::vector<std::string> names() const;

private:
    std::vector<std::unique_ptr<Mutation>> mutations_;
};

/// Criterio de selección. BIC (defecto) penaliza más los parámetros y evita
/// sobreajustar el ruido cuando hay pocas frecuencias (≈30 puntos).
enum class Criterion { AIC, AICc, BIC };
Criterion parseCriterion(const std::string& s);
std::string toString(Criterion c);

/// Versión del motor: «full» usa todos los elementos (R, C, L, Q, W);
/// «classic» solo circuitos RLC clásicos (R, L, C).
enum class SearchMode { Full, Classic };
SearchMode parseMode(const std::string& s);
std::string toString(SearchMode m);

struct SearchOptions {
    FitOptions fit{};
    SearchMode mode = SearchMode::Full;     // versión del motor
    std::vector<std::string> library;      // vacío -> biblioteca del modo
    bool useLibrary = true;
    int searchDepth = 2;                    // generaciones de mutaciones
    int beamWidth = 4;                      // modelos que se mutan en cada generación
    std::size_t maxParams = 8;
    std::size_t maxCandidates = 400;
    unsigned threads = 0;                   // 0 -> std::thread::hardware_concurrency()
    Criterion criterion = Criterion::BIC;
    /// Parsimonia: entre los modelos identificables a menos de este Δ del mejor
    /// criterio se elige el de MENOS parámetros (regla habitual ΔAIC < 2).
    double parsimonyDelta = 2.0;
    /// Letras de los elementos permitidos (vacío -> todos; en «classic», "RLC").
    /// Los candidatos con otros elementos se descartan.
    std::string allowedElements;
};

struct SearchReport {
    std::vector<FitResult> ranking;         // ordenado por el criterio
    int bestIndex = -1;                     // mejor identificable (o el primero)
    int evaluated = 0;
    int failed = 0;
    std::vector<std::string> log;
};

class ModelSearch {
public:
    using Progress = std::function<void(const std::string& stage, int done, int total)>;

    /// Usa las mutaciones del modo (standard() o classic()).
    explicit ModelSearch(SearchOptions options);
    ModelSearch(SearchOptions options, MutationSet mutations);
    static std::vector<std::string> defaultLibrary();
    /// Biblioteca de la versión «classic» (solo R, L y C).
    static std::vector<std::string> classicLibrary();
    static std::vector<std::string> libraryFor(SearchMode mode);

    SearchReport run(const ImpedanceSpectrum& data, const Progress& progress = nullptr) const;

private:
    struct Candidate {
        std::string expression;
        std::map<std::string, double> warmStart;   // valores heredados del padre
    };
    std::vector<FitResult> evaluate(const ImpedanceSpectrum& data, const std::vector<Candidate>& cands,
                                    int& failed, const Progress& progress, const std::string& stage) const;
    double score(const FitResult& r) const;

    SearchOptions opt_;
    MutationSet mutations_;
};

}  // namespace engenie
