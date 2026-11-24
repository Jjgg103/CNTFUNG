// Engenie: pruebas unitarias (sin dependencias; ejecutar `engenie_tests` o `ctest`).
#include <cmath>
#include <random>
#include <fstream>
#include <functional>
#include <iostream>
#include <sstream>
#include <string>
#include <vector>

#include "engenie/Circuit.hpp"
#include "engenie/Engine.hpp"
#include "engenie/Fitter.hpp"
#include "engenie/Json.hpp"
#include "engenie/KramersKronig.hpp"
#include "engenie/LinearAlgebra.hpp"
#include "engenie/ModelSearch.hpp"
#include "engenie/Spectrum.hpp"

using namespace engenie;

// ---- mini framework ----------------------------------------------------------
namespace {
struct TestCase { std::string name; std::function<void()> fn; };
std::vector<TestCase>& registry() { static std::vector<TestCase> r; return r; }
struct Registrar { Registrar(const char* n, std::function<void()> f) { registry().push_back({n, std::move(f)}); } };
struct Failure { std::string msg; };

#define TEST(name) \
    static void name(); \
    static Registrar reg_##name(#name, name); \
    static void name()
#define CHECK(cond) \
    do { if (!(cond)) throw Failure{std::string(__FILE__) + ":" + std::to_string(__LINE__) + "  " #cond}; } while (0)
#define CHECK_NEAR(a, b, rel) \
    do { const double _a = (a), _b = (b); \
         if (!(std::fabs(_a - _b) <= (rel) * std::fabs(_b))) { \
             std::ostringstream _s; _s << __FILE__ << ":" << __LINE__ << "  " #a " = " << _a << " ≠ " << _b; \
             throw Failure{_s.str()}; } } while (0)
#define CHECK_THROWS(expr) \
    do { bool _t = false; try { (void)(expr); } catch (...) { _t = true; } CHECK(_t); } while (0)

constexpr double kPi = 3.14159265358979323846;

ImpedanceSpectrum synthetic(const std::string& expr, const std::map<std::string, double>& v, double noise = 0.0) {
    Circuit c(expr);
    c.setValues(v);
    std::vector<double> f;
    std::vector<std::complex<double>> z;
    std::mt19937 gen(7);
    std::normal_distribution<double> gauss(0.0, 1.0);
    auto rnd = [&]() { return gauss(gen); };
    for (int i = 0; i < 31; ++i) {
        f.push_back(100 * std::pow(1e4, i / 30.0));
        z.push_back(c.impedance(f.back()) * std::complex<double>(1 + noise * rnd(), noise * rnd()));
    }
    return ImpedanceSpectrum(f, z, expr);
}
}  // namespace

// ---- JSON --------------------------------------------------------------------
TEST(json_ida_y_vuelta) {
    Json j = Json::parse(R"J({"a": [1, 2.5, -3e-12, null], "b": {"c": "Ω é \"x\""}, "d": true})J");
    CHECK(j.at("a").size() == 4);
    CHECK_NEAR(j.at("a")[2].asNumber(), -3e-12, 1e-12);
    CHECK(std::isnan(j.at("a")[3].asNumber()));
    CHECK(j.at("b").at("c").asString() == "Ω é \"x\"");
    Json k = Json::parse(j.dump(2));
    CHECK(k.dump() == j.dump());
    CHECK_THROWS(Json::parse("{\"a\": }"));
    CHECK_THROWS(Json::parse("[1, 2"));
}

// ---- álgebra lineal --------------------------------------------------------------
TEST(algebra_lineal) {
    Matrix a(3, 3);
    double v[9] = {4, 1, 2, 1, 5, 3, 2, 3, 6};
    for (int i = 0; i < 9; ++i) a(i / 3, i % 3) = v[i];
    Vector x = solve(a, {1, 2, 3});
    Vector b = a * x;
    CHECK_NEAR(b[0], 1, 1e-12); CHECK_NEAR(b[1], 2, 1e-12); CHECK_NEAR(b[2], 3, 1e-12);
    Matrix inv = inverse(a), id = a * inv;
    CHECK_NEAR(id(0, 0), 1, 1e-12);
    CHECK(std::fabs(id(0, 1)) < 1e-12);
    // mínimos cuadrados: recta y = 2x + 1
    Matrix m(5, 2);
    Vector y(5);
    for (int i = 0; i < 5; ++i) { m(i, 0) = i; m(i, 1) = 1; y[i] = 2 * i + 1; }
    Vector p = leastSquares(m, y);
    CHECK_NEAR(p[0], 2, 1e-12); CHECK_NEAR(p[1], 1, 1e-12);
}

// ---- elementos y parser ---------------------------------------------------------
TEST(elementos_basicos) {
    const double w = 2 * kPi * 1e3;
    CHECK_NEAR(Resistor("R1", 100).impedance(w).real(), 100, 1e-15);
    CHECK_NEAR(Capacitor("C1", 1e-9).impedance(w).imag(), -1 / (w * 1e-9), 1e-12);
    CHECK_NEAR(Inductor("L1", 1e-3).impedance(w).imag(), w * 1e-3, 1e-12);
    // CPE con n = 1 es un capacitor
    auto zq = ConstantPhaseElement("Q1", 1e-9, 1.0).impedance(w);
    CHECK_NEAR(zq.imag(), -1 / (w * 1e-9), 1e-9);
    CHECK(std::fabs(zq.real()) < 1e-6 * std::fabs(zq.imag()));
}

TEST(parser_ida_y_vuelta) {
    for (std::string e : {"R1", "R1-C1", "p(C1,R1)", "Rs-p(Cinf,Rp,Q1)", "R0-p(Cdl,Rct-W1)", "p(R1-C1,p(R2,C2))-L1"})
        CHECK(Circuit(e).expression() == e);
    for (std::string e : {"", "p(C1)", "R1-", "X1", "R1-R1", "p(C1,R1", "R1)"})
        CHECK_THROWS(Circuit(e));
}

TEST(serie_y_paralelo) {
    Circuit c("p(C1,R1)");
    c.setValues({{"C1", 1e-9}, {"R1", 1e3}});
    const double f = 1e5, w = 2 * kPi * f;
    const auto expected = 1.0 / (1.0 / 1e3 + std::complex<double>(0, w * 1e-9));
    CHECK_NEAR(std::abs(c.impedance(f)), std::abs(expected), 1e-12);
    Circuit copy = c;                         // copia profunda
    copy.find("R1")->value = 5;
    CHECK_NEAR(c.find("R1")->value, 1e3, 1e-15);
}

// ---- espectro -----------------------------------------------------------------------
TEST(magnitudes_pm6306) {
    auto s = synthetic("p(C1,R1)", {{"C1", 15e-12}, {"R1", 1e8}});
    for (std::size_t i = 0; i < s.size(); ++i) {
        CHECK_NEAR(s.cp(i), 15e-12, 1e-9);
        CHECK_NEAR(s.rp(i), 1e8, 1e-9);
    }
    Json j = Json::parse(R"J({"frequency":[100,50,60],"modulus":[1e6,1e6,1e6],"phase_deg":[-80,-131,137]})J");
    auto d = ImpedanceSpectrum::fromJson(j);
    CHECK(d.frequency()[0] == 50);           // ordenado
    CHECK(d.selection(0, 1e9).size() == 1);  // 50 y 60 Hz inválidos (|fase| > 90°)
}

// ---- ajuste ---------------------------------------------------------------------------
TEST(ajuste_recupera_parametros) {
    std::map<std::string, double> truth{{"Rs", 300}, {"Cinf", 14e-12}, {"Rp", 1.7e8}, {"Q1.Q", 1.8e-10}, {"Q1.n", 0.6}};
    auto data = synthetic("Rs-p(Cinf,Rp,Q1)", truth, 0.002);
    Circuit c("Rs-p(Cinf,Rp,Q1)");
    c.guessFrom(data, 0, 1e300);
    FitOptions fo;
    FitResult r = CircuitFitter(data, fo).fit(c);
    auto v = r.circuit.values();
    CHECK_NEAR(v["Cinf"], 14e-12, 0.02);
    CHECK_NEAR(v["Rp"], 1.7e8, 0.05);
    CHECK_NEAR(v["Q1.n"], 0.6, 0.05);
    CHECK(r.errors.modulusPct < 0.5);
}

TEST(parametro_fijo) {
    auto data = synthetic("p(C1,R1)", {{"C1", 1e-11}, {"R1", 1e7}});
    Circuit c("p(C1,R1)");
    c.guessFrom(data, 0, 1e300);
    c.find("R1")->value = 2e7;
    c.find("R1")->fixed = true;
    FitResult r = CircuitFitter(data, FitOptions{}).fit(c);
    CHECK(r.circuit.find("R1")->value == 2e7);
    CHECK(r.nParams == 1);
}

TEST(parametro_no_determinado) {
    // capacitor ideal ajustado con C‖R: R se va al límite -> no identificable
    auto data = synthetic("C1", {{"C1", 42e-12}}, 0.002);
    Circuit c("p(C1,R1)");
    c.guessFrom(data, 0, 1e300);
    FitResult r = CircuitFitter(data, FitOptions{}).fit(c);
    CHECK(!r.identifiable);
}

// ---- Kramers-Kronig --------------------------------------------------------------
TEST(kramers_kronig) {
    auto good = synthetic("Rs-p(Cinf,Rp,Q1)",
                          {{"Rs", 300}, {"Cinf", 14e-12}, {"Rp", 1.7e8}, {"Q1.Q", 1.8e-10}, {"Q1.n", 0.6}});
    auto r = KramersKronigValidator().validate(good);
    std::cout << "      KK: M=" << r.nElements << " mu=" << r.mu << " rms=" << r.rmsPct << "%\n";
    CHECK(r.valid);
    CHECK(r.rmsPct < 0.2);
    // datos no causales: parte imaginaria con el signo cambiado en la mitad superior
    std::vector<double> f = good.frequency();
    std::vector<std::complex<double>> z = good.z();
    for (std::size_t i = 15; i < z.size(); ++i) z[i] = std::complex<double>(z[i].real() * 3, z[i].imag() * 0.5);
    auto bad = KramersKronigValidator().validate(ImpedanceSpectrum(f, z));
    CHECK(bad.rmsPct > r.rmsPct * 5);
}

// ---- búsqueda estructural ----------------------------------------------------------
TEST(topologia_canonica) {
    CHECK(Topology::fromExpression("p(R1,C1)").canonical() == Topology::fromExpression("p(C2,R7)").canonical());
    CHECK(Topology::fromExpression("R1-p(C1,R2)").canonical() == Topology::fromExpression("p(R2,C1)-R1").canonical());
    CHECK(Topology::fromExpression("p(C1,R1)").canonical() != Topology::fromExpression("C1-R1").canonical());
    CHECK(Topology::fromExpression("p(C1,R1,R2)").isRedundant());
    CHECK(!Topology::fromExpression("Rs-p(Cinf,Rp,Q1)").isRedundant());
    auto n = MutationSet::standard().neighbours(Topology::fromExpression("p(C1,R1)"));
    CHECK(n.size() > 5);
}

TEST(identifica_circuito_sintetico) {
    std::map<std::string, double> truth{{"Rs", 300}, {"Cinf", 14e-12}, {"Rp", 1.7e8}, {"Q1.Q", 1.8e-10}, {"Q1.n", 0.6}};
    auto data = synthetic("Rs-p(Cinf,Rp,Q1)", truth, 0.003);
    SearchOptions so;
    so.fit.starts = 4;
    so.searchDepth = 1;
    SearchReport rep = ModelSearch(so).run(data);
    CHECK(rep.bestIndex >= 0);
    const auto& best = rep.ranking[static_cast<std::size_t>(rep.bestIndex)];
    for (std::size_t i = 0; i < 4 && i < rep.ranking.size(); ++i)
        std::cout << "      " << i + 1 << ". " << rep.ranking[i].circuit.expression() << "  AIC=" << rep.ranking[i].aic
                  << (rep.ranking[i].identifiable ? "" : "  (no identificable)") << '\n';
    CHECK(Topology::fromExpression(best.circuit.expression()).canonical() ==
          Topology::fromExpression("Rs-p(Cinf,Rp,Q1)").canonical());
}

TEST(version_classic_solo_rlc) {
    // las mutaciones classic nunca introducen CPE ni Warburg
    for (const auto& n : MutationSet::classic().neighbours(Topology::fromExpression("R0-p(C1,R1)"))) {
        const std::string e = n.toString();
        CHECK(e.find('Q') == std::string::npos && e.find('W') == std::string::npos);
    }
    // datos de un RLC: el modo classic lo recupera y no usa más que R, L y C
    auto data = synthetic("p(C1,R1-L1)", {{"C1", 1e-9}, {"R1", 50}, {"L1", 1e-3}}, 0.003);
    SearchOptions so;
    so.mode = SearchMode::Classic;
    so.fit.starts = 4;
    so.searchDepth = 1;
    so.library = {"p(C1,R1-L1)", "R0-p(C1,R1,Q1)"};   // la segunda se descarta (Q1)
    SearchReport rep = ModelSearch(so).run(data);
    CHECK(rep.bestIndex >= 0);
    for (const auto& r : rep.ranking)
        for (const Element* e : r.circuit.elements()) CHECK(std::string("RLC").find(e->prefix()) != std::string::npos);
    CHECK(Topology::fromExpression(rep.ranking[static_cast<std::size_t>(rep.bestIndex)].circuit.expression()).canonical() ==
          Topology::fromExpression("p(C1,R1-L1)").canonical());
    // protocolo: options.mode
    Json bad = Engine().handle(Json::parse(R"J({"task":"identify","data":{"frequency":[1,2],"z_real":[1,1],"z_imag":[0,0]},"options":{"mode":"otro"}})J"));
    CHECK(bad.at("status").asString() == "error");
}

// ---- protocolo ------------------------------------------------------------------------
TEST(protocolo_errores_y_simulacion) {
    Engine e;
    Json bad = e.handle(Json::parse(R"J({"task":"nada"})J"));
    CHECK(bad.at("status").asString() == "error");
    Json sim = e.handle(Json::parse(
        R"J({"task":"simulate","circuit":{"expression":"p(C1,R1)","parameters":{"C1":1e-9,"R1":1000}},"frequency":[1000]})J"));
    CHECK(sim.at("status").asString() == "ok");
    CHECK(sim.at("spectrum").at("modulus").size() == 1);
}

TEST(protocolo_hongo_E4) {
    std::ifstream in(std::string(ENGENIE_SOURCE_DIR) + "/examples/request_hongo_E4.json");
    if (!in) return;   // el ejemplo es opcional
    std::stringstream ss;
    ss << in.rdbuf();
    Json req = Json::parse(ss.str());
    req["options"]["search_depth"] = 1;
    Json resp = Engine().handle(req);
    CHECK(resp.at("status").asString() == "ok");
    const Json& best = resp.at("best");
    CHECK(best.at("errors").at("modulus_pct").asNumber() < 2.0);
    CHECK(best.at("identifiable").asBool());
}

int main() {
    int failed = 0;
    for (const auto& t : registry()) {
        try {
            t.fn();
            std::cout << "[ OK ] " << t.name << '\n';
        } catch (const Failure& f) {
            ++failed;
            std::cout << "[FALLA] " << t.name << "  " << f.msg << '\n';
        } catch (const std::exception& e) {
            ++failed;
            std::cout << "[FALLA] " << t.name << "  excepción: " << e.what() << '\n';
        }
    }
    std::cout << registry().size() - static_cast<std::size_t>(failed) << '/' << registry().size() << " pruebas correctas\n";
    return failed ? 1 : 0;
}
