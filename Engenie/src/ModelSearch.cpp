#include "engenie/ModelSearch.hpp"

#include <algorithm>
#include <atomic>
#include <cmath>
#include <map>
#include <mutex>
#include <set>
#include <sstream>
#include <thread>

namespace engenie {

// ==========================================================================
//  Topology
// ==========================================================================
Topology Topology::element(std::string n) { Topology t; t.kind = Kind::Element; t.name = std::move(n); return t; }
Topology Topology::series(std::vector<Topology> c) { Topology t; t.kind = Kind::Series; t.children = std::move(c); return t; }
Topology Topology::parallel(std::vector<Topology> c) { Topology t; t.kind = Kind::Parallel; t.children = std::move(c); return t; }

Topology Topology::fromCircuit(const CircuitNode& node) {
    if (auto* e = dynamic_cast<const Element*>(&node)) return element(e->name());
    const auto& comp = dynamic_cast<const Composite&>(node);
    std::vector<Topology> kids;
    for (const auto& c : comp.children()) kids.push_back(fromCircuit(*c));
    return dynamic_cast<const Parallel*>(&node) ? parallel(std::move(kids)) : series(std::move(kids));
}

Topology Topology::fromExpression(const std::string& expr) { return fromCircuit(*CircuitParser::parse(expr)); }

std::string Topology::toString() const {
    if (kind == Kind::Element) return name;
    std::string s = kind == Kind::Parallel ? "p(" : "";
    for (std::size_t i = 0; i < children.size(); ++i)
        s += (i ? (kind == Kind::Parallel ? "," : "-") : "") + children[i].toString();
    return kind == Kind::Parallel ? s + ")" : s;
}

void Topology::normalize() {
    for (auto& c : children) c.normalize();
    if (kind == Kind::Element) return;
    std::vector<Topology> flat;
    for (auto& c : children) {
        if (c.kind == kind) for (auto& g : c.children) flat.push_back(std::move(g));
        else flat.push_back(std::move(c));
    }
    children = std::move(flat);
    if (children.size() == 1) { Topology only = std::move(children[0]); *this = std::move(only); }
}

std::string Topology::canonical() const {
    if (kind == Kind::Element) return std::string(1, name[0]);
    Topology t = *this;
    t.normalize();
    if (t.kind == Kind::Element) return t.canonical();
    std::vector<std::string> parts;
    for (const auto& c : t.children) parts.push_back(c.canonical());
    std::sort(parts.begin(), parts.end());   // serie y paralelo son conmutativos
    std::string s = t.kind == Kind::Parallel ? "p(" : "s(";
    for (std::size_t i = 0; i < parts.size(); ++i) s += (i ? "," : "") + parts[i];
    return s + ")";
}

void Topology::collectNames(std::vector<std::string>& out) const {
    if (kind == Kind::Element) out.push_back(name);
    for (const auto& c : children) c.collectNames(out);
}

std::size_t Topology::parameterCount() const {
    if (kind == Kind::Element) return name[0] == 'Q' ? 2 : 1;
    std::size_t n = 0;
    for (const auto& c : children) n += c.parameterCount();
    return n;
}

bool Topology::isRedundant() const {
    if (kind == Kind::Element) return false;
    std::map<char, int> count;
    for (const auto& c : children) {
        if (c.isRedundant()) return true;
        if (c.kind == Kind::Element) ++count[c.name[0]];
    }
    for (char t : {'R', 'C', 'L'})
        if (count[t] > 1) return true;
    return false;
}

// ==========================================================================
//  Mutaciones
// ==========================================================================
namespace {

std::string freshName(const Topology& t, char type) {
    std::vector<std::string> names;
    t.collectNames(names);
    for (int i = 1;; ++i) {
        std::string n = std::string(1, type) + std::to_string(i);
        if (std::find(names.begin(), names.end(), n) == names.end()) return n;
    }
}

/// Aplica f a cada nodo del árbol; f devuelve variantes del nodo (o nada).
/// Devuelve los árboles completos resultantes.
void forEachNode(const Topology& root, const std::function<std::vector<Topology>(const Topology&)>& f,
                 std::vector<Topology>& out) {
    // variantes del propio nodo
    for (auto& v : f(root)) out.push_back(std::move(v));
    // variantes de cada hijo, reinsertadas en una copia del padre
    for (std::size_t i = 0; i < root.children.size(); ++i) {
        std::vector<Topology> sub;
        forEachNode(root.children[i], f, sub);
        for (auto& s : sub) {
            Topology copy = root;
            copy.children[i] = std::move(s);
            out.push_back(std::move(copy));
        }
    }
}

bool hasTopLevel(const Topology& t, char type) {
    if (t.kind == Topology::Kind::Element) return t.name[0] == type;
    if (t.kind != Topology::Kind::Series) return false;
    return std::any_of(t.children.begin(), t.children.end(), [&](const Topology& c) {
        return c.kind == Topology::Kind::Element && c.name[0] == type;
    });
}

class AddSeriesElement final : public Mutation {
public:
    explicit AddSeriesElement(char type) : type_(type) {}
    std::string name() const override { return std::string("serie+") + type_; }
    std::vector<Topology> apply(const Topology& t) const override {
        if (hasTopLevel(t, type_)) return {};
        return {Topology::series({Topology::element(freshName(t, type_)), t})};
    }
private:
    char type_;
};

/// X -> p(X, nuevo)   (para elementos sueltos, no ya dentro de un paralelo con ese tipo)
class ParallelWithElement final : public Mutation {
public:
    explicit ParallelWithElement(char type) : type_(type) {}
    std::string name() const override { return std::string("paralelo+") + type_; }
    std::vector<Topology> apply(const Topology& root) const override {
        std::vector<Topology> out;
        const std::string fresh = freshName(root, type_);
        forEachNode(root, [&](const Topology& n) -> std::vector<Topology> {
            if (n.kind != Topology::Kind::Element || n.name[0] == type_) return {};
            return {Topology::parallel({n, Topology::element(fresh)})};
        }, out);
        return out;
    }
private:
    char type_;
};

/// Añade una rama a un paralelo existente: un elemento suelto (R, C, Q...) o
/// una rama R-X en serie (R-C, R-Q...).
class AddParallelBranch final : public Mutation {
public:
    AddParallelBranch(std::string single, std::string withR)
        : single_(std::move(single)), withR_(std::move(withR)) {}
    std::string name() const override { return "rama"; }
    std::vector<Topology> apply(const Topology& root) const override {
        std::vector<Topology> out;
        forEachNode(root, [&](const Topology& n) -> std::vector<Topology> {
            if (n.kind != Topology::Kind::Parallel) return {};
            std::vector<Topology> v;
            auto has = [&](char c) {
                return std::any_of(n.children.begin(), n.children.end(), [&](const Topology& k) {
                    return k.kind == Topology::Kind::Element && k.name[0] == c;
                });
            };
            for (char c : single_) {
                if (has(c)) continue;
                Topology m = n;
                m.children.push_back(Topology::element(freshName(root, c)));
                v.push_back(m);
            }
            for (char c : withR_) {
                Topology m = n;
                const std::string r = freshName(root, 'R');
                m.children.push_back(Topology::series({Topology::element(r), Topology::element(freshName(root, c))}));
                v.push_back(m);
            }
            return v;
        }, out);
        return out;
    }
private:
    std::string single_, withR_;
};

/// C -> Q (capacitor ideal a CPE)
class CapacitorToCPE final : public Mutation {
public:
    std::string name() const override { return "C->Q"; }
    std::vector<Topology> apply(const Topology& root) const override {
        std::vector<Topology> out;
        const std::string q = freshName(root, 'Q');
        forEachNode(root, [&](const Topology& n) -> std::vector<Topology> {
            if (n.kind != Topology::Kind::Element || n.name[0] != 'C') return {};
            return {Topology::element(q)};
        }, out);
        return out;
    }
};

/// Añade un arco p(R,X) (X = C, Q, L...) en serie con todo el circuito.
class AddSeriesArc final : public Mutation {
public:
    explicit AddSeriesArc(std::string types) : types_(std::move(types)) {}
    std::string name() const override { return "arco"; }
    std::vector<Topology> apply(const Topology& t) const override {
        std::vector<Topology> out;
        for (char c : types_) {
            const std::string r = freshName(t, 'R');
            Topology arc = Topology::parallel({Topology::element(r), Topology::element(freshName(t, c))});
            out.push_back(Topology::series({t, arc}));
        }
        return out;
    }
private:
    std::string types_;
};

/// R (rama de un paralelo) -> R-W   (difusión, tipo Randles)
class AddWarburg final : public Mutation {
public:
    std::string name() const override { return "R-W"; }
    std::vector<Topology> apply(const Topology& root) const override {
        std::vector<Topology> out;
        const std::string w = freshName(root, 'W');
        forEachNode(root, [&](const Topology& n) -> std::vector<Topology> {
            if (n.kind != Topology::Kind::Parallel) return {};
            std::vector<Topology> v;
            for (std::size_t i = 0; i < n.children.size(); ++i) {
                const auto& k = n.children[i];
                if (k.kind == Topology::Kind::Element && k.name[0] == 'R') {
                    Topology m = n;
                    m.children[i] = Topology::series({k, Topology::element(w)});
                    v.push_back(m);
                }
            }
            return v;
        }, out);
        return out;
    }
};

}  // namespace

MutationSet MutationSet::standard() {
    MutationSet s;
    s.add(std::make_unique<AddSeriesElement>('R'));
    s.add(std::make_unique<AddSeriesElement>('L'));
    s.add(std::make_unique<ParallelWithElement>('R'));
    s.add(std::make_unique<ParallelWithElement>('C'));
    s.add(std::make_unique<AddParallelBranch>("RCQ", "CQ"));
    s.add(std::make_unique<CapacitorToCPE>());
    s.add(std::make_unique<AddSeriesArc>("CQ"));
    s.add(std::make_unique<AddWarburg>());
    return s;
}

MutationSet MutationSet::classic() {
    MutationSet s;
    s.add(std::make_unique<AddSeriesElement>('R'));
    s.add(std::make_unique<AddSeriesElement>('L'));
    s.add(std::make_unique<AddSeriesElement>('C'));
    s.add(std::make_unique<ParallelWithElement>('R'));
    s.add(std::make_unique<ParallelWithElement>('C'));
    s.add(std::make_unique<ParallelWithElement>('L'));
    s.add(std::make_unique<AddParallelBranch>("RCL", "CL"));
    s.add(std::make_unique<AddSeriesArc>("CL"));
    return s;
}

std::vector<Topology> MutationSet::neighbours(const Topology& t) const {
    std::vector<Topology> out;
    for (const auto& m : mutations_)
        for (auto& n : m->apply(t)) {
            n.normalize();
            out.push_back(std::move(n));
        }
    return out;
}

std::vector<std::string> MutationSet::names() const {
    std::vector<std::string> out;
    for (const auto& m : mutations_) out.push_back(m->name());
    return out;
}

// ==========================================================================
//  ModelSearch
// ==========================================================================
ModelSearch::ModelSearch(SearchOptions options)
    : ModelSearch(options, options.mode == SearchMode::Classic ? MutationSet::classic() : MutationSet::standard()) {}

ModelSearch::ModelSearch(SearchOptions options, MutationSet mutations)
    : opt_(std::move(options)), mutations_(std::move(mutations)) {
    if (opt_.mode == SearchMode::Classic && opt_.allowedElements.empty()) opt_.allowedElements = "RLC";
}

std::vector<std::string> ModelSearch::libraryFor(SearchMode mode) {
    return mode == SearchMode::Classic ? classicLibrary() : defaultLibrary();
}

std::vector<std::string> ModelSearch::defaultLibrary() {
    return {
        "C1",                       // capacitor ideal
        "p(C1,R1)",                 // capacitor con fuga
        "R0-C1",                    // RC serie
        "R0-p(C1,R1)",              // con resistencia de contactos
        "p(C1,Q1)",                 // dieléctrico disperso sin fuga
        "p(C1,R1,Q1)",              // dieléctrico disperso con fuga
        "R0-p(C1,R1,Q1)",
        "p(C1,R1,R2-C2)",           // Debye
        "R0-p(C1,R1,R2-Q1)",        // Cole-Cole + fuga
        "p(C1,R1)-p(C2,R2)",        // dos arcos (volumen + interfaz)
        "R0-p(Q1,R1)-p(Q2,R2)",
        "R0-p(C1,R1-W1)",           // Randles
        "R0-p(Q1,R1-W1)",
        "R0-L1-C1",                 // RLC serie
        "L1-R0-p(C1,R1,Q1)",
    };
}

std::vector<std::string> ModelSearch::classicLibrary() {
    return {
        "R1",                       // resistencia pura
        "C1",                       // capacitor ideal
        "L1",                       // inductor ideal
        "R0-C1",                    // RC serie
        "p(C1,R1)",                 // RC paralelo (capacitor con fuga)
        "R0-L1",                    // RL serie (bobina real)
        "p(L1,R1)",                 // RL paralelo
        "R0-p(C1,R1)",              // RC paralelo + contactos
        "R0-L1-C1",                 // RLC serie
        "p(C1,L1)",                 // LC paralelo (tanque)
        "p(C1,R1,L1)",              // RLC paralelo
        "p(C1,R1-L1)",              // bobina real con capacidad parásita
        "p(C1,R1,R2-C2)",           // Debye con elementos ideales
        "p(C1,R1)-p(C2,R2)",        // dos arcos RC
        "L1-R0-p(C1,R1)",           // RC con cables (inductancia parásita)
    };
}

SearchMode parseMode(const std::string& s) {
    if (s == "classic") return SearchMode::Classic;
    if (s == "full" || s.empty()) return SearchMode::Full;
    throw std::invalid_argument("Modo desconocido: " + s + " (use full o classic)");
}

std::string toString(SearchMode m) { return m == SearchMode::Classic ? "classic" : "full"; }

Criterion parseCriterion(const std::string& s) {
    if (s == "aic") return Criterion::AIC;
    if (s == "aicc") return Criterion::AICc;
    if (s == "bic" || s.empty()) return Criterion::BIC;
    throw std::invalid_argument("Criterio desconocido: " + s + " (use aic, aicc o bic)");
}

std::string toString(Criterion c) {
    switch (c) {
        case Criterion::AIC: return "aic";
        case Criterion::AICc: return "aicc";
        default: return "bic";
    }
}

double ModelSearch::score(const FitResult& r) const {
    switch (opt_.criterion) {
        case Criterion::AIC: return r.aic;
        case Criterion::AICc: return r.aicc;
        default: return r.bic;
    }
}

std::vector<FitResult> ModelSearch::evaluate(const ImpedanceSpectrum& data, const std::vector<Candidate>& cands,
                                             int& failed, const Progress& progress,
                                             const std::string& stage) const {
    CircuitFitter fitter(data, opt_.fit);
    std::vector<std::unique_ptr<FitResult>> slots(cands.size());
    std::atomic<std::size_t> next{0};
    std::atomic<int> done{0}, fails{0};
    std::mutex progressMutex;
    unsigned nThreads = opt_.threads ? opt_.threads : std::max(1u, std::thread::hardware_concurrency());
    nThreads = std::min<unsigned>(nThreads, static_cast<unsigned>(std::max<std::size_t>(cands.size(), 1)));

    auto worker = [&]() {
        while (true) {
            const std::size_t i = next++;
            if (i >= cands.size()) break;
            try {
                Circuit c(cands[i].expression);
                c.guessFrom(data, opt_.fit.fmin, opt_.fit.fmax);
                c.setValues(cands[i].warmStart);
                slots[i] = std::make_unique<FitResult>(fitter.fit(c));
            } catch (const std::exception&) {
                ++fails;
            }
            const int d = ++done;
            if (progress) {
                std::lock_guard<std::mutex> lock(progressMutex);
                progress(stage, d, static_cast<int>(cands.size()));
            }
        }
    };
    std::vector<std::thread> pool;
    for (unsigned t = 0; t < nThreads; ++t) pool.emplace_back(worker);
    for (auto& th : pool) th.join();

    failed += fails.load();
    std::vector<FitResult> out;
    for (auto& s : slots)
        if (s) out.push_back(std::move(*s));
    return out;
}

SearchReport ModelSearch::run(const ImpedanceSpectrum& data, const Progress& progress) const {
    SearchReport rep;
    std::set<std::string> seen;                    // formas canónicas ya evaluadas
    std::vector<FitResult> all;
    const std::size_t nPoints = data.selection(opt_.fit.fmin, opt_.fit.fmax).size();
    const std::size_t maxP = std::min(opt_.maxParams, nPoints > 1 ? 2 * nPoints - 2 : 0);

    auto admit = [&](const std::string& expr, std::vector<Candidate>& list, std::map<std::string, double> warm) {
        if (all.size() + list.size() >= opt_.maxCandidates) return;
        Topology t = Topology::fromExpression(expr);
        if (!opt_.allowedElements.empty()) {
            std::vector<std::string> names;
            t.collectNames(names);
            for (const auto& n : names)
                if (opt_.allowedElements.find(n[0]) == std::string::npos)
                    throw std::invalid_argument("el elemento " + n + " no está permitido (solo " +
                                                opt_.allowedElements + ")");
        }
        if (t.parameterCount() > maxP || t.isRedundant()) return;
        if (!seen.insert(t.canonical()).second) return;
        list.push_back({expr, std::move(warm)});
    };
    auto sortAll = [&]() {
        std::stable_sort(all.begin(), all.end(), [&](const FitResult& a, const FitResult& b) {
            return score(a) < score(b);
        });
    };

    // -- generación 0: biblioteca --------------------------------------------
    std::vector<Candidate> gen;
    if (opt_.useLibrary)
        for (const auto& e : opt_.library.empty() ? libraryFor(opt_.mode) : opt_.library) {
            try { admit(e, gen, {}); }
            catch (const std::exception& ex) { rep.log.push_back("Biblioteca: '" + e + "' ignorado: " + ex.what()); }
        }
    if (gen.empty()) admit("p(C1,R1)", gen, {});
    auto fitted = evaluate(data, gen, rep.failed, progress, "biblioteca");
    rep.log.push_back("Biblioteca: " + std::to_string(gen.size()) + " topologías ajustadas");
    for (auto& f : fitted) all.push_back(std::move(f));
    sortAll();

    // -- generaciones de mutaciones (beam search) --------------------------------
    for (int g = 1; g <= opt_.searchDepth && all.size() < opt_.maxCandidates; ++g) {
        std::vector<Candidate> next;
        int parents = 0;
        for (const auto& r : all) {
            if (parents >= opt_.beamWidth) break;
            ++parents;
            const Topology t = Topology::fromExpression(r.circuit.expression());
            const auto warm = r.circuit.values();
            for (const auto& n : mutations_.neighbours(t)) {
                try { admit(n.toString(), next, warm); }
                catch (const std::exception&) {}
            }
        }
        if (next.empty()) break;
        auto res = evaluate(data, next, rep.failed, progress, "generación " + std::to_string(g));
        std::ostringstream msg;
        msg << "Generación " << g << ": " << next.size() << " topologías nuevas a partir de los "
            << parents << " mejores";
        rep.log.push_back(msg.str());
        for (auto& f : res) all.push_back(std::move(f));
        sortAll();
    }

    rep.evaluated = static_cast<int>(all.size());
    rep.ranking = std::move(all);
    // mejor = identificable con menor criterio; luego parsimonia dentro de Δ
    double bestScore = 0;
    for (std::size_t i = 0; i < rep.ranking.size(); ++i)
        if (rep.ranking[i].identifiable && rep.ranking[i].success) {
            rep.bestIndex = static_cast<int>(i);
            bestScore = score(rep.ranking[i]);
            break;
        }
    if (rep.bestIndex >= 0) {
        for (std::size_t i = 0; i < rep.ranking.size(); ++i) {
            const auto& r = rep.ranking[i];
            if (!r.identifiable || !r.success || score(r) > bestScore + opt_.parsimonyDelta) continue;
            if (r.nParams < rep.ranking[static_cast<std::size_t>(rep.bestIndex)].nParams) {
                rep.bestIndex = static_cast<int>(i);
            }
        }
        if (score(rep.ranking[static_cast<std::size_t>(rep.bestIndex)]) > bestScore)
            rep.log.push_back("Parsimonia: se elige " + rep.ranking[static_cast<std::size_t>(rep.bestIndex)].circuit.expression() +
                              " (menos parámetros, Δ < " + std::to_string(opt_.parsimonyDelta).substr(0, 4) + ")");
    }
    if (rep.bestIndex < 0 && !rep.ranking.empty()) rep.bestIndex = 0;
    return rep;
}

}  // namespace engenie
