#!/usr/bin/env bash
# Empaqueta CNTFUNG para Windows 10/11 (x64) desde Linux.
# Autor: Juan José García Gil. Desarrollado con la asistencia de Claude (Anthropic).
#
# Requisitos:
#   ZIG      comando de Zig, p. ej. "python -m ziglang" (pip install ziglang)
#   PYWIN    carpeta de un Python 3.12 de Windows x64 con las dependencias instaladas
#            (pip install pyserial numpy matplotlib scipy). Se puede obtener con Wine:
#            wine python-3.12.x-amd64.exe /quiet TargetDir=C:\Py312 Include_tcltk=1
# Resultado: dist/CNTFUNG-windows-x64.zip
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; ROOT="$(cd "$HERE/../.." && pwd)"
ZIG="${ZIG:-zig}"; PYWIN="${PYWIN:?Defina PYWIN con la carpeta del Python de Windows}"
WORK="$ROOT/build/windows"; APP="$WORK/CNTFUNG"; OUT="$ROOT/dist"
VERSION="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$ROOT/cntfung/__init__.py")"
rm -rf "$WORK"; mkdir -p "$APP" "$OUT"

recurso() {  # recurso <nombre> <archivo> <descripción> <salida.rc>
    sed "s|@NOMBRE@|$1|; s|@ARCHIVO@|$2|; s|@DESCRIPCION@|$3|" "$HERE/version.rc" > "$4"
}

echo "== 1. Motor Engenie (C++20 → engenie.exe)"
recurso engenie engenie.exe "Engenie: motor de identificación de circuitos equivalentes" "$WORK/engenie.rc"
$ZIG c++ -target x86_64-windows-gnu -std=c++20 -O2 -DNDEBUG -s -I"$ROOT/Engenie/include" \
    "$ROOT"/Engenie/src/*.cpp "$ROOT/Engenie/app/main.cpp" "$WORK/engenie.rc" -o "$APP/engenie.exe"

echo "== 2. Lanzadores (CNTFUNG.exe, Simulador.exe)"
lanzador() {  # lanzador <nombre> <módulo> <descripción>
    recurso "$1" "$1.exe" "$3" "$WORK/$1.rc"
    $ZIG cc -target x86_64-windows-gnu -O2 -s -municode -Wl,--subsystem,windows \
        -DMODULO="L\"$2\"" -DTITULO="L\"$1\"" "$HERE/launcher.c" "$WORK/$1.rc" -o "$APP/$1.exe"
}
lanzador CNTFUNG   cntfung            "CNTFUNG: control del medidor RCL Fluke PM6306"
lanzador Simulador cntfung.circuitsim "CNTFUNG: simulador de circuitos equivalentes"

echo "== 3. Python portátil (runtime\\)"
RT="$APP/runtime"
cp -r "$PYWIN" "$RT"
rm -rf "$RT"/{Doc,include,libs,Scripts,NEWS.txt} "$RT"/Lib/{test,idlelib,ensurepip,turtledemo} "$RT/python.exe"
SP="$RT/Lib/site-packages"
rm -rf "$SP"/{pip,pip-*,PyInstaller,pyinstaller-*,_pyinstaller_hooks_contrib,pyinstaller_hooks_contrib-*,altgraph,altgraph-*,pefile*,ordlookup,pywin32_ctypes*,win32ctypes,setuptools,setuptools-*,_distutils_hack,distutils-precedence.pth}
find "$SP" -type d \( -name tests -o -name testing \) -path "*/numpy/*" -prune -exec rm -rf {} + 2>/dev/null || true
find "$SP/scipy" -type d -name tests -prune -exec rm -rf {} + 2>/dev/null || true
cp -r "$ROOT/cntfung" "$SP/cntfung"
find "$SP/cntfung" -name __pycache__ -prune -exec rm -rf {} +

echo "== 4. Datos y documentación"
mkdir -p "$APP/data" "$APP/docs"
cp "$ROOT"/docs/*.csv "$APP/docs/"
cp "$ROOT/LICENSE" "$APP/"
sed "s/@VERSION@/$VERSION/" "$HERE/LEEME.txt" > "$APP/LEEME.txt"
sed -i 's/$/\r/' "$APP/LEEME.txt"          # saltos de línea de Windows para el Bloc de notas

(cd "$WORK" && rm -f "$OUT/CNTFUNG-windows-x64.zip" && zip -qr9 "$OUT/CNTFUNG-windows-x64.zip" CNTFUNG)
echo "Listo: $OUT/CNTFUNG-windows-x64.zip ($(du -h "$OUT/CNTFUNG-windows-x64.zip" | cut -f1); $(du -sh "$APP" | cut -f1) descomprimido)"
