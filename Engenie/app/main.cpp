// Engenie: programa de línea de comandos.
//
//   engenie [--input FILE|-] [--output FILE|-] [--pretty] [--quiet] [--classic]
//   engenie --version
//   engenie --demo                 # identifica un circuito sintético (prueba rápida)
//   --classic                      # versión «classic»: solo circuitos RLC (R, L, C)
//
// Lee una petición JSON (stdin por defecto) y escribe la respuesta JSON
// (stdout por defecto). El progreso se escribe en stderr, una línea por
// evento:  PROGRESS <etapa>\t<hechos>\t<total>
#include <cmath>
#include <random>
#include <fstream>
#include <iostream>
#include <iterator>
#include <sstream>
#include <string>

#include "engenie/Circuit.hpp"
#include "engenie/Engine.hpp"
#include "engenie/Spectrum.hpp"

using namespace engenie;

namespace {

void usage() {
    std::cerr << "Uso: engenie [--input FILE|-] [--output FILE|-] [--pretty] [--quiet] [--classic]\n"
                 "       engenie --version | --demo [--classic] | --help\n"
                 "  --classic  versión «classic»: identifica solo circuitos RLC (R, L, C)\n"
                 "Lee una petición JSON y escribe la respuesta JSON (ver docs/PROTOCOLO_JSON.md).\n";
}

std::string readAll(std::istream& in) {
    return std::string(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
}

/// Petición de demostración: datos sintéticos de Rs-p(Cinf,Rp,Q1) con 0.5 % de ruido.
Json demoRequest() {
    Circuit truth("Rs-p(Cinf,Rp,Q1)");
    truth.setValues({{"Rs", 300}, {"Cinf", 14e-12}, {"Rp", 1.7e8}, {"Q1.Q", 1.8e-10}, {"Q1.n", 0.6}});
    std::vector<double> f, re, im;
    std::mt19937 gen(7);
    std::normal_distribution<double> gauss(0.0, 1.0);
    auto noise = [&]() { return gauss(gen); };
    for (int i = 0; i < 31; ++i) {
        const double fi = 100 * std::pow(1e4, i / 30.0);
        const auto z = truth.impedance(fi) * std::complex<double>(1 + 0.005 * noise(), 0.005 * noise());
        f.push_back(fi);
        re.push_back(z.real());
        im.push_back(z.imag());
    }
    Json req = Json::object();
    req["task"] = "identify";
    Json d = Json::object();
    d["name"] = "demo Rs-p(Cinf,Rp,Q1)";
    d["frequency"] = Json(f);
    d["z_real"] = Json(re);
    d["z_imag"] = Json(im);
    req["data"] = d;
    Json o = Json::object();
    o["top"] = 5;
    req["options"] = o;
    return req;
}

}  // namespace

int main(int argc, char** argv) {
    std::string input = "-", output = "-";
    bool pretty = false, quiet = false, demo = false, classic = false;
    for (int i = 1; i < argc; ++i) {
        const std::string a = argv[i];
        if ((a == "--input" || a == "-i") && i + 1 < argc) input = argv[++i];
        else if ((a == "--output" || a == "-o") && i + 1 < argc) output = argv[++i];
        else if (a == "--pretty") pretty = true;
        else if (a == "--quiet") quiet = true;
        else if (a == "--classic") classic = true;
        else if (a == "--demo") { demo = true; pretty = true; }
        else if (a == "--version") { std::cout << kEngineName << ' ' << kEngineVersion << '\n'; return 0; }
        else if (a == "--help" || a == "-h") { usage(); return 0; }
        else { usage(); return 2; }
    }

    Json request;
    try {
        if (demo) request = demoRequest();
        else if (input == "-") request = Json::parse(readAll(std::cin));
        else {
            std::ifstream in(input);
            if (!in) { std::cerr << "No se puede abrir " << input << '\n'; return 2; }
            request = Json::parse(readAll(in));
        }
        if (classic) {
            if (!request.contains("options") || !request.at("options").isObject()) request["options"] = Json::object();
            request["options"]["mode"] = "classic";
        }
    } catch (const std::exception& e) {
        Json err = Json::object();
        err["engine"] = kEngineName;
        err["status"] = "error";
        err["error"] = std::string("Petición inválida: ") + e.what();
        std::cout << err.dump(pretty ? 2 : -1) << '\n';
        return 1;
    }

    Engine engine(quiet ? Engine::Progress{} : Engine::Progress([](const std::string& stage, int done, int total) {
        std::cerr << "PROGRESS " << stage << '\t' << done << '\t' << total << std::endl;
    }));
    const Json response = engine.handle(request);
    const std::string text = response.dump(pretty ? 2 : -1);
    if (output == "-") std::cout << text << '\n';
    else {
        std::ofstream out(output);
        if (!out) { std::cerr << "No se puede escribir " << output << '\n'; return 2; }
        out << text << '\n';
    }
    return response.get("status", "error") == "ok" ? 0 : 1;
}
