#include "engenie/Engine.hpp"

#include <chrono>
#include <cmath>
#include <optional>
#include <thread>

#include "engenie/Circuit.hpp"
#include "engenie/Fitter.hpp"
#include "engenie/KramersKronig.hpp"
#include "engenie/ModelSearch.hpp"
#include "engenie/Physics.hpp"
#include "engenie/Spectrum.hpp"

namespace engenie {

namespace {

const Json& emptyObject() {
    static const Json e = Json::object();
    return e;
}

const Json& options(const Json& req) { return req.contains("options") ? req.at("options") : emptyObject(); }

FitOptions readFitOptions(const Json& o) {
    FitOptions f;
    f.fmin = o.get("fmin", 0.0);
    f.fmax = o.get("fmax", 1e300);
    f.weighting = parseWeighting(o.get("weighting", "modulus"));
    f.starts = o.get("starts", 8);
    f.seed = static_cast<unsigned>(o.get("seed", 12345));
    f.optimizer.maxIterations = o.get("max_iterations", 300);
    return f;
}

std::optional<Geometry> readGeometry(const Json& req) {
    if (!req.contains("geometry") || !req.at("geometry").isObject()) return std::nullopt;
    const Json& g = req.at("geometry");
    Geometry geo{g.get("area_m2", 0.0), g.get("gap_m", 0.0)};
    if (geo.areaM2 > 0 && geo.gapM > 0) return geo;
    return std::nullopt;
}

/// "circuit": {"expression": "...", "parameters": {"R1": 100 | {"value":..., "fixed":...}}}
Circuit readCircuit(const Json& req) {
    const Json& cj = req.at("circuit");
    Circuit c(cj.at("expression").asString());
    if (cj.contains("parameters"))
        for (const auto& kv : cj.at("parameters").asObject()) {
            Parameter* p = c.find(kv.first);
            if (!p) continue;
            if (kv.second.isNumber()) p->value = p->clip(kv.second.asNumber());
            else if (kv.second.isObject()) {
                if (kv.second.contains("value")) p->value = p->clip(kv.second.at("value").asNumber());
                p->fixed = kv.second.get("fixed", false);
            }
        }
    return c;
}

Json fitWithInterpretation(const FitResult& r, const std::optional<Geometry>& geo) {
    Json j = r.toJson();
    j["interpretation"] = PhysicalInterpreter(geo).interpret(r.circuit).toJson();
    return j;
}

}  // namespace

Json Engine::handle(const Json& request) const {
    const auto t0 = std::chrono::steady_clock::now();
    Json resp = Json::object();
    resp["engine"] = kEngineName;
    resp["version"] = kEngineVersion;
    resp["protocol"] = kProtocolVersion;
    std::string task = "identify";
    try {
        task = request.get("task", "identify");
        resp["task"] = task;
        Json body;
        if (task == "identify") body = identify(request);
        else if (task == "fit") body = fit(request);
        else if (task == "simulate") body = simulate(request);
        else if (task == "validate") body = validate(request);
        else if (task == "info") body = info();
        else throw std::invalid_argument("Tarea desconocida: '" + task + "'");
        resp["status"] = "ok";
        for (const auto& kv : body.asObject()) resp[kv.first] = kv.second;
    } catch (const std::exception& e) {
        resp["task"] = task;
        resp["status"] = "error";
        resp["error"] = e.what();
    }
    const auto ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - t0).count();
    resp["elapsed_ms"] = ms;
    return resp;
}

Json Engine::identify(const Json& req) const {
    ImpedanceSpectrum data = ImpedanceSpectrum::fromJson(req.at("data"));
    const Json& o = options(req);
    SearchOptions so;
    so.mode = parseMode(o.get("mode", "full"));
    so.fit = readFitOptions(o);
    so.useLibrary = o.get("use_library", true);
    so.searchDepth = o.get("search_depth", 2);
    so.beamWidth = o.get("beam_width", 4);
    so.maxParams = static_cast<std::size_t>(o.get("max_params", 8));
    so.maxCandidates = static_cast<std::size_t>(o.get("max_candidates", 400));
    so.threads = static_cast<unsigned>(o.get("threads", 0));
    so.criterion = parseCriterion(o.get("criterion", "bic"));
    so.parsimonyDelta = o.get("parsimony_delta", 2.0);
    if (o.contains("library") && o.at("library").isArray())
        for (const auto& e : o.at("library").asArray()) so.library.push_back(e.asString());
    const auto geo = readGeometry(req);

    Json out = Json::object();
    const auto sel = data.selection(so.fit.fmin, so.fit.fmax);
    out["points_used"] = static_cast<int>(sel.size());
    out["points_total"] = static_cast<int>(data.size());

    Json excluded = Json::array();
    if (o.get("kk_validation", true)) {
        if (progress_) progress_("Kramers-Kronig", 0, 1);
        const auto kk = KramersKronigValidator(o.get("kk_threshold_pct", 1.0)).validate(data.subset(sel));
        out["kk"] = kk.toJson();
        // los puntos que violan KK no son físicamente consistentes: se excluyen del ajuste
        if (o.get("exclude_kk_outliers", true) && !kk.suspectFrequencies.empty()) {
            data = data.excluding(kk.suspectFrequencies);
            excluded = Json(kk.suspectFrequencies);
        }
    }
    out["excluded_frequencies"] = excluded;
    out["points_used"] = static_cast<int>(data.selection(so.fit.fmin, so.fit.fmax).size());

    ModelSearch search(so);
    SearchReport rep = search.run(data, progress_ ? ModelSearch::Progress(progress_) : nullptr);
    out["evaluated"] = rep.evaluated;
    out["failed"] = rep.failed;
    out["criterion"] = toString(so.criterion);
    out["mode"] = toString(so.mode);
    out["log"] = Json(rep.log);
    if (rep.bestIndex < 0) throw std::runtime_error("Ningún circuito pudo ajustarse a los datos");

    out["best"] = fitWithInterpretation(rep.ranking[static_cast<std::size_t>(rep.bestIndex)], geo);
    out["best_rank"] = rep.bestIndex + 1;
    const int topN = o.get("top", 15);
    Json ranking = Json::array();
    for (std::size_t i = 0; i < rep.ranking.size() && static_cast<int>(i) < topN; ++i) {
        Json r = rep.ranking[i].toJson();
        r["rank"] = static_cast<int>(i + 1);
        auto sc = [&](const FitResult& f) {
            return so.criterion == Criterion::BIC ? f.bic : so.criterion == Criterion::AICc ? f.aicc : f.aic;
        };
        r["delta"] = sc(rep.ranking[i]) - sc(rep.ranking[0]);
        ranking.push_back(r);
    }
    out["ranking"] = ranking;
    return out;
}

Json Engine::fit(const Json& req) const {
    const ImpedanceSpectrum data = ImpedanceSpectrum::fromJson(req.at("data"));
    const FitOptions fo = readFitOptions(options(req));
    Circuit c = readCircuit(req);
    if (options(req).get("guess", false)) c.guessFrom(data, fo.fmin, fo.fmax);
    CircuitFitter fitter(data, fo);
    Json out = Json::object();
    out["best"] = fitWithInterpretation(fitter.fit(c), readGeometry(req));
    return out;
}

Json Engine::simulate(const Json& req) const {
    Circuit c = readCircuit(req);
    std::vector<double> f;
    if (req.contains("frequency")) f = req.at("frequency").asNumberVector();
    else {
        const double f0 = req.get("fstart", 50.0), f1 = req.get("fstop", 1e6);
        const int n = req.get("points", 200);
        for (int i = 0; i < n; ++i) f.push_back(f0 * std::pow(f1 / f0, n > 1 ? double(i) / (n - 1) : 0.0));
    }
    Json out = Json::object();
    out["circuit"] = c.toJson();
    out["spectrum"] = ImpedanceSpectrum::fromCircuit(c, f).toJson();
    return out;
}

Json Engine::validate(const Json& req) const {
    const ImpedanceSpectrum data = ImpedanceSpectrum::fromJson(req.at("data"));
    const FitOptions fo = readFitOptions(options(req));
    Json out = Json::object();
    out["kk"] = KramersKronigValidator(options(req).get("kk_threshold_pct", 1.0))
                    .validate(data.subset(data.selection(fo.fmin, fo.fmax)))
                    .toJson();
    return out;
}

Json Engine::info() const {
    Json out = Json::object();
    out["elements"] = ElementFactory::instance().prefixes();
    out["mutations"] = Json(MutationSet::standard().names());
    out["library"] = Json(ModelSearch::defaultLibrary());
    out["threads"] = static_cast<int>(std::thread::hardware_concurrency());
    out["tasks"] = Json(std::vector<std::string>{"identify", "fit", "simulate", "validate", "info"});
    out["modes"] = Json(std::vector<std::string>{"full", "classic"});
    Json classic = Json::object();
    classic["elements"] = "C, L, R";
    classic["mutations"] = Json(MutationSet::classic().names());
    classic["library"] = Json(ModelSearch::classicLibrary());
    out["classic"] = classic;
    return out;
}

}  // namespace engenie
