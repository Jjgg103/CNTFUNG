// Engenie: valor JSON mínimo (sin dependencias externas).
//
// Soporta null, bool, número (double), cadena UTF-8, arreglo y objeto (que
// conserva el orden de inserción). Es suficiente para el protocolo
// Python <-> motor (ver docs/PROTOCOLO_JSON.md).
#pragma once

#include <cstddef>
#include <initializer_list>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace engenie {

class JsonError : public std::runtime_error {
public:
    using std::runtime_error::runtime_error;
};

class Json {
public:
    enum class Type { Null, Bool, Number, String, Array, Object };
    using Array = std::vector<Json>;
    using Object = std::vector<std::pair<std::string, Json>>;

    Json() = default;
    Json(std::nullptr_t) {}
    Json(bool b) : type_(Type::Bool), bool_(b) {}
    Json(double d) : type_(Type::Number), num_(d) {}
    Json(int i) : type_(Type::Number), num_(i) {}
    Json(long i) : type_(Type::Number), num_(static_cast<double>(i)) {}
    Json(std::size_t i) : type_(Type::Number), num_(static_cast<double>(i)) {}
    Json(const char* s) : type_(Type::String), str_(s) {}
    Json(std::string s) : type_(Type::String), str_(std::move(s)) {}
    Json(const std::vector<double>& v);
    Json(const std::vector<std::string>& v);

    static Json array();
    static Json object();

    // -- tipo ----------------------------------------------------------------
    Type type() const { return type_; }
    bool isNull() const { return type_ == Type::Null; }
    bool isBool() const { return type_ == Type::Bool; }
    bool isNumber() const { return type_ == Type::Number; }
    bool isString() const { return type_ == Type::String; }
    bool isArray() const { return type_ == Type::Array; }
    bool isObject() const { return type_ == Type::Object; }

    // -- lectura (lanzan JsonError si el tipo no coincide) --------------------
    bool asBool() const;
    double asNumber() const;
    int asInt() const { return static_cast<int>(asNumber()); }
    const std::string& asString() const;
    const Array& asArray() const;
    const Object& asObject() const;
    std::vector<double> asNumberVector() const;      // null -> NaN

    // -- objeto ----------------------------------------------------------------
    bool contains(const std::string& key) const;
    const Json& at(const std::string& key) const;     // lanza si no existe
    Json& operator[](const std::string& key);         // inserta si no existe
    // valor por defecto si la clave no existe o es null
    double get(const std::string& key, double def) const;
    int get(const std::string& key, int def) const;
    bool get(const std::string& key, bool def) const;
    std::string get(const std::string& key, const char* def) const;

    // -- arreglo ---------------------------------------------------------------
    void push_back(Json v);
    std::size_t size() const;
    const Json& operator[](std::size_t i) const;

    // -- texto -----------------------------------------------------------------
    std::string dump(int indent = -1) const;           // indent < 0: compacto
    static Json parse(const std::string& text);

private:
    void dumpTo(std::string& out, int indent, int level) const;

    Type type_ = Type::Null;
    bool bool_ = false;
    double num_ = 0.0;
    std::string str_;
    Array arr_;
    Object obj_;
};

}  // namespace engenie
