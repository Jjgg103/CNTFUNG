#include "engenie/Json.hpp"

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <limits>

namespace engenie {

Json::Json(const std::vector<double>& v) : type_(Type::Array) {
    arr_.reserve(v.size());
    for (double d : v) arr_.emplace_back(d);
}

Json::Json(const std::vector<std::string>& v) : type_(Type::Array) {
    arr_.reserve(v.size());
    for (const auto& s : v) arr_.emplace_back(s);
}

Json Json::array() { Json j; j.type_ = Type::Array; return j; }
Json Json::object() { Json j; j.type_ = Type::Object; return j; }

static const char* typeName(Json::Type t) {
    switch (t) {
        case Json::Type::Null: return "null";
        case Json::Type::Bool: return "bool";
        case Json::Type::Number: return "número";
        case Json::Type::String: return "cadena";
        case Json::Type::Array: return "arreglo";
        case Json::Type::Object: return "objeto";
    }
    return "?";
}

#define ENGENIE_EXPECT(cond, wanted) \
    if (!(cond)) throw JsonError(std::string("JSON: se esperaba ") + wanted + " y hay " + typeName(type_))

bool Json::asBool() const { ENGENIE_EXPECT(isBool(), "bool"); return bool_; }
double Json::asNumber() const {
    if (isNull()) return std::numeric_limits<double>::quiet_NaN();
    ENGENIE_EXPECT(isNumber(), "número");
    return num_;
}
const std::string& Json::asString() const { ENGENIE_EXPECT(isString(), "cadena"); return str_; }
const Json::Array& Json::asArray() const { ENGENIE_EXPECT(isArray(), "arreglo"); return arr_; }
const Json::Object& Json::asObject() const { ENGENIE_EXPECT(isObject(), "objeto"); return obj_; }

std::vector<double> Json::asNumberVector() const {
    std::vector<double> out;
    for (const auto& v : asArray()) out.push_back(v.asNumber());
    return out;
}

bool Json::contains(const std::string& key) const {
    if (!isObject()) return false;
    for (const auto& kv : obj_)
        if (kv.first == key) return true;
    return false;
}

const Json& Json::at(const std::string& key) const {
    ENGENIE_EXPECT(isObject(), "objeto");
    for (const auto& kv : obj_)
        if (kv.first == key) return kv.second;
    throw JsonError("JSON: falta la clave '" + key + "'");
}

Json& Json::operator[](const std::string& key) {
    if (isNull()) type_ = Type::Object;
    ENGENIE_EXPECT(isObject(), "objeto");
    for (auto& kv : obj_)
        if (kv.first == key) return kv.second;
    obj_.emplace_back(key, Json());
    return obj_.back().second;
}

double Json::get(const std::string& key, double def) const {
    return contains(key) && !at(key).isNull() ? at(key).asNumber() : def;
}
int Json::get(const std::string& key, int def) const {
    return contains(key) && !at(key).isNull() ? at(key).asInt() : def;
}
bool Json::get(const std::string& key, bool def) const {
    return contains(key) && !at(key).isNull() ? at(key).asBool() : def;
}
std::string Json::get(const std::string& key, const char* def) const {
    return contains(key) && !at(key).isNull() ? at(key).asString() : std::string(def);
}

void Json::push_back(Json v) {
    if (isNull()) type_ = Type::Array;
    ENGENIE_EXPECT(isArray(), "arreglo");
    arr_.push_back(std::move(v));
}

std::size_t Json::size() const {
    if (isArray()) return arr_.size();
    if (isObject()) return obj_.size();
    return 0;
}

const Json& Json::operator[](std::size_t i) const {
    ENGENIE_EXPECT(isArray(), "arreglo");
    if (i >= arr_.size()) throw JsonError("JSON: índice fuera de rango");
    return arr_[i];
}

// --------------------------------------------------------------------------
//  Serialización
// --------------------------------------------------------------------------
static void escapeString(std::string& out, const std::string& s) {
    out += '"';
    for (unsigned char c : s) {
        switch (c) {
            case '"': out += "\\\""; break;
            case '\\': out += "\\\\"; break;
            case '\n': out += "\\n"; break;
            case '\r': out += "\\r"; break;
            case '\t': out += "\\t"; break;
            case '\b': out += "\\b"; break;
            case '\f': out += "\\f"; break;
            default:
                if (c < 0x20) {
                    char buf[8];
                    std::snprintf(buf, sizeof buf, "\\u%04x", c);
                    out += buf;
                } else {
                    out += static_cast<char>(c);   // UTF-8 tal cual
                }
        }
    }
    out += '"';
}

static void newline(std::string& out, int indent, int level) {
    if (indent < 0) return;
    out += '\n';
    out.append(static_cast<std::size_t>(indent * level), ' ');
}

void Json::dumpTo(std::string& out, int indent, int level) const {
    switch (type_) {
        case Type::Null: out += "null"; break;
        case Type::Bool: out += bool_ ? "true" : "false"; break;
        case Type::Number: {
            if (!std::isfinite(num_)) { out += "null"; break; }   // JSON no admite NaN/Inf
            char buf[32];
            if (num_ == std::floor(num_) && std::fabs(num_) < 1e15)
                std::snprintf(buf, sizeof buf, "%.0f", num_);
            else
                std::snprintf(buf, sizeof buf, "%.15g", num_);
            out += buf;
            break;
        }
        case Type::String: escapeString(out, str_); break;
        case Type::Array: {
            out += '[';
            bool flat = true;   // arreglos de números en una sola línea
            for (const auto& v : arr_) flat = flat && (v.isNumber() || v.isNull() || v.isString());
            for (std::size_t i = 0; i < arr_.size(); ++i) {
                if (i) out += indent >= 0 && flat ? ", " : ",";
                if (!flat) newline(out, indent, level + 1);
                arr_[i].dumpTo(out, indent, level + 1);
            }
            if (!flat && !arr_.empty()) newline(out, indent, level);
            out += ']';
            break;
        }
        case Type::Object: {
            out += '{';
            for (std::size_t i = 0; i < obj_.size(); ++i) {
                if (i) out += ',';
                newline(out, indent, level + 1);
                escapeString(out, obj_[i].first);
                out += indent >= 0 ? ": " : ":";
                obj_[i].second.dumpTo(out, indent, level + 1);
            }
            if (!obj_.empty()) newline(out, indent, level);
            out += '}';
            break;
        }
    }
}

std::string Json::dump(int indent) const {
    std::string out;
    dumpTo(out, indent, 0);
    return out;
}

// --------------------------------------------------------------------------
//  Lectura (descendente recursivo)
// --------------------------------------------------------------------------
namespace {

class Reader {
public:
    explicit Reader(const std::string& t) : s_(t) {}

    Json document() {
        Json v = value();
        skip();
        if (p_ != s_.size()) fail("texto sobrante");
        return v;
    }

private:
    [[noreturn]] void fail(const std::string& what) const {
        throw JsonError("JSON inválido en la posición " + std::to_string(p_) + ": " + what);
    }
    void skip() {
        while (p_ < s_.size() && (s_[p_] == ' ' || s_[p_] == '\n' || s_[p_] == '\r' || s_[p_] == '\t')) ++p_;
    }
    char peek() { skip(); return p_ < s_.size() ? s_[p_] : '\0'; }
    void expect(char c) {
        if (peek() != c) fail(std::string("se esperaba '") + c + "'");
        ++p_;
    }
    bool literal(const char* word) {
        std::size_t n = std::char_traits<char>::length(word);
        if (s_.compare(p_, n, word) == 0) { p_ += n; return true; }
        return false;
    }

    Json value() {
        char c = peek();
        if (c == '{') return object();
        if (c == '[') return array();
        if (c == '"') return Json(string());
        if (c == '-' || (c >= '0' && c <= '9')) return number();
        if (literal("true")) return Json(true);
        if (literal("false")) return Json(false);
        if (literal("null")) return Json();
        if (literal("NaN")) return Json();            // tolerancia: Python json.dumps
        if (literal("Infinity")) return Json(std::numeric_limits<double>::infinity());
        fail("valor inesperado");
    }

    Json object() {
        expect('{');
        Json o = Json::object();
        if (peek() == '}') { ++p_; return o; }
        while (true) {
            if (peek() != '"') fail("se esperaba una clave");
            std::string k = string();
            expect(':');
            o[k] = value();
            char c = peek();
            if (c == ',') { ++p_; continue; }
            if (c == '}') { ++p_; return o; }
            fail("se esperaba ',' o '}'");
        }
    }

    Json array() {
        expect('[');
        Json a = Json::array();
        if (peek() == ']') { ++p_; return a; }
        while (true) {
            a.push_back(value());
            char c = peek();
            if (c == ',') { ++p_; continue; }
            if (c == ']') { ++p_; return a; }
            fail("se esperaba ',' o ']'");
        }
    }

    Json number() {
        skip();
        if (s_.compare(p_, 9, "-Infinity") == 0) {
            p_ += 9;
            return Json(-std::numeric_limits<double>::infinity());
        }
        const char* start = s_.c_str() + p_;
        char* end = nullptr;
        double d = std::strtod(start, &end);
        if (end == start) fail("número mal formado");
        p_ += static_cast<std::size_t>(end - start);
        return Json(d);
    }

    static void appendUtf8(std::string& out, unsigned cp) {
        if (cp < 0x80) out += static_cast<char>(cp);
        else if (cp < 0x800) {
            out += static_cast<char>(0xC0 | (cp >> 6));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        } else if (cp < 0x10000) {
            out += static_cast<char>(0xE0 | (cp >> 12));
            out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        } else {
            out += static_cast<char>(0xF0 | (cp >> 18));
            out += static_cast<char>(0x80 | ((cp >> 12) & 0x3F));
            out += static_cast<char>(0x80 | ((cp >> 6) & 0x3F));
            out += static_cast<char>(0x80 | (cp & 0x3F));
        }
    }

    unsigned hex4() {
        if (p_ + 4 > s_.size()) fail("\\u incompleto");
        unsigned v = 0;
        for (int i = 0; i < 4; ++i) {
            char c = s_[p_++];
            v <<= 4;
            if (c >= '0' && c <= '9') v |= static_cast<unsigned>(c - '0');
            else if (c >= 'a' && c <= 'f') v |= static_cast<unsigned>(c - 'a' + 10);
            else if (c >= 'A' && c <= 'F') v |= static_cast<unsigned>(c - 'A' + 10);
            else fail("dígito hexadecimal inválido");
        }
        return v;
    }

    std::string string() {
        expect('"');
        std::string out;
        while (true) {
            if (p_ >= s_.size()) fail("cadena sin cerrar");
            char c = s_[p_++];
            if (c == '"') return out;
            if (c != '\\') { out += c; continue; }
            if (p_ >= s_.size()) fail("escape incompleto");
            char e = s_[p_++];
            switch (e) {
                case '"': out += '"'; break;
                case '\\': out += '\\'; break;
                case '/': out += '/'; break;
                case 'b': out += '\b'; break;
                case 'f': out += '\f'; break;
                case 'n': out += '\n'; break;
                case 'r': out += '\r'; break;
                case 't': out += '\t'; break;
                case 'u': {
                    unsigned cp = hex4();
                    if (cp >= 0xD800 && cp <= 0xDBFF && s_.compare(p_, 2, "\\u") == 0) {
                        p_ += 2;
                        unsigned lo = hex4();
                        cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00);
                    }
                    appendUtf8(out, cp);
                    break;
                }
                default: fail("escape desconocido");
            }
        }
    }

    const std::string& s_;
    std::size_t p_ = 0;
};

}  // namespace

Json Json::parse(const std::string& text) { return Reader(text).document(); }

}  // namespace engenie
