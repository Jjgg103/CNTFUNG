# Engenie: motor de identificación de circuitos equivalentes (C++20)

**Autor:** Juan José García Gil, con la asistencia de Claude (Anthropic) en el desarrollo.

**Engenie** recibe un barrido de impedancia (|Z|, fase o Z compleja frente a
la frecuencia), medido con el Fluke PM6306, y **encuentra el circuito
equivalente** que mejor lo explica. Para eso:

1. **Valida los datos con Kramers–Kronig** (método Lin-KK). Si los datos son
   causales, lineales y estables tiene sentido modelarlos; los puntos que
   violan KK se excluyen del ajuste.
2. **Ajusta una biblioteca** de 15 topologías típicas (dieléctricos,
   electroquímica, RLC) por mínimos cuadrados complejos (CNLS,
   Levenberg–Marquardt propio).
3. **Busca nuevas topologías** aplicando mutaciones a los mejores modelos:
   R en serie, C/R en paralelo, C→CPE, rama R-C/R-Q, arco p(R,C) y Warburg.
   Es una búsqueda en haz (*beam search*), con deduplicación por forma
   canónica y ajuste multihilo.
4. **Elige el modelo** con menor **BIC** (o AIC/AICc) entre los
   **identificables**, es decir, aquellos cuyos parámetros quedan
   determinados por los datos, aplicando parsimonia (Δ < 2 → menos
   parámetros).
5. **Interpreta la física** del resultado: papel de cada elemento, frecuencias
   características y, si se da la geometría de la celda, εr y σ del material.

Se comunica con Python (el simulador de `cntfung/circuitsim`) mediante
**JSON** por stdin/stdout. En la GUI del simulador, el botón **«Implementar»**
lanza el motor y carga el circuito encontrado.

```
Python (Tkinter)  ── petición JSON ──▶  engenie (C++)  ── respuesta JSON ──▶  Python
cntfung/circuitsim/engine.py           Engenie/app/main.cpp
                                       PROGRESS … por stderr ─▶ barra de progreso
```

## Compilar

### En CLion

1. *File → Open…* y elegir la carpeta `~/CNTFUNG/Engenie` (CLion detecta
   `CMakeLists.txt` y `CMakePresets.json`).
2. Activar los perfiles **release** y **debug** cuando CLion lo pregunte
   (*Settings → Build, Execution, Deployment → CMake*).
3. Configuraciones de ejecución que aparecen solas:
   * `engenie`: el motor. Para probarlo desde CLion, en *Program arguments*
     ponga `--input examples/request_hongo_E4.json --pretty` y en
     *Working directory* la carpeta del proyecto.
   * `engenie_tests`: pruebas unitarias.
4. La GUI de Python usa `cmake-build-release/engenie`, así que compile al
   menos el perfil **release**.

### En terminal

```bash
cd ~/CNTFUNG/Engenie
cmake --preset release            # o: cmake -S . -B cmake-build-release -DCMAKE_BUILD_TYPE=Release
cmake --build --preset release
ctest --preset release            # 14 pruebas + demo
```

Requisitos: compilador C++20 (GCC ≥ 10, Clang ≥ 12) y CMake ≥ 3.20. **No
tiene dependencias externas**: el JSON y el álgebra lineal son propios. Si
no hay `cmake` en el PATH, se puede usar el que trae CLion:
`~/Descargas/clion-2025.3.2/bin/cmake/linux/x64/bin/cmake`.

La GUI de Python también lo compila sola: si al pulsar **Implementar** no
encuentra el ejecutable, ofrece compilarlo. También se puede usar
*Motor → Compilar motor*.

## Versión «classic» (solo RLC)

Con `"mode": "classic"` en las opciones (o `--classic` en la línea de
comandos, o *Versión del motor → Classic* en la GUI), el motor hace la misma
búsqueda pero **solo con R, L y C**: sin CPE ni Warburg. Usa una biblioteca
propia de 15 topologías RLC (RC, RL, RLC serie/paralelo, tanque LC, bobina
real, Debye, dos arcos…) y mutaciones que solo añaden R, L o C. Sirve cuando
se quiere un circuito con componentes reales. Con dispersión ancha (como la
del hongo) necesita varios arcos RC para imitar un CPE.

## Usar

```bash
./cmake-build-release/engenie --demo                                   # datos sintéticos
./cmake-build-release/engenie --classic -i examples/request_hongo_E4.json --pretty   # solo RLC
./cmake-build-release/engenie -i examples/request_hongo_E4.json --pretty
cat peticion.json | ./cmake-build-release/engenie > respuesta.json
```

Desde Python:

```python
from cntfung.circuitsim import ImpedanceSpectrum
from cntfung.circuitsim.engine import EngenieClient

data = ImpedanceSpectrum.from_pm6306_csv("docs/hongo_E4_impedancia.csv")
res = EngenieClient().identify(data, fmin=100, geometry={"area_m2": 784e-6, "gap_m": 0.11e-3})
print(res.report())
circuit = res.best_circuit()          # EquivalentCircuit del simulador
```

Desde la GUI: `python3 -m cntfung.circuitsim` → abrir un CSV → **▶
Implementar** (pestaña *Datos y ajuste*, pestaña *Motor Engenie* o F5).

## Resultado con los barridos del hongo E4

| | |
|---|---|
| Kramers–Kronig | datos **válidos** (residuo RMS 0.86 %); **300 Hz** sospechoso (5.3 %), excluido |
| Circuitos evaluados | 73 en 0.5 s (12 hilos) |
| **Circuito** | **`R0-p(C1,R1-W1,Q1)`** |
| Error RMS | \|Z\| 0.36 %, fase 0.08°, Cp 0.36 %, D 0.0015 |

| Parámetro | Valor | ± | Papel físico |
|---|---|---|---|
| R0 | 293 Ω | 8 % | cables / contactos |
| C1 | 14.11 pF | 0.2 % | capacidad geométrica (alta frecuencia) |
| R1 | 155 MΩ | 4 % | conducción DC… |
| W1 | 216 MΩ·s^-½ | 30 % | …limitada por difusión iónica (Warburg) |
| Q1 | 157 pS·sⁿ, n = 0.61 | 5 %, 0.9 % | dispersión dieléctrica ancha (Jonscher) |

Con los tres CSV del hongo (impedancia, res y capacitancia) se obtiene la
misma estructura de base, con C1 = 13.7–14.1 pF, R1 = 118–155 MΩ y
n = 0.61–0.64. En dos de ellos el motor añade además L1 ≈ 50 µH, que
reproduce la subida de Cp en 1 MHz. La interpretación lo marca como probable
artefacto del instrumento: hay que hacer la compensación short/open.

Con las placas en aire (`OK.csv`) el motor elige simplemente **`C1` =
42.0 pF**, y con la geometría 28×28 mm / 0.11 mm calcula εr = 0.67 < 1. Eso
confirma que la separación real es mayor que 0.11 mm.

## Documentación

* [`docs/ARQUITECTURA.md`](docs/ARQUITECTURA.md): clases, algoritmos (LM,
  Lin-KK, búsqueda, criterios) y cómo ampliar el motor.
* [`docs/PROTOCOLO_JSON.md`](docs/PROTOCOLO_JSON.md): formato de peticiones y
  respuestas.
* [`examples/`](examples): peticiones y respuestas reales.

## Estructura

```
Engenie/
├── CMakeLists.txt, CMakePresets.json    proyecto CLion / CMake
├── include/engenie/*.hpp                API pública
├── src/*.cpp                            implementación
├── app/main.cpp                         ejecutable `engenie` (JSON stdin → stdout)
├── tests/test_main.cpp                  pruebas unitarias (sin dependencias)
├── examples/                            request_*.json / response_*.json
└── docs/                                ARQUITECTURA.md, PROTOCOLO_JSON.md
```
