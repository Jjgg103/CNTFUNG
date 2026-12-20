# Arquitectura del motor Engenie

## 1. Visión general

```
                 ┌────────────────────────────── engenie_core (biblioteca estática) ────────────────────────────┐
 stdin JSON ──▶  │ Json ─▶ Engine::handle ─┬─ identify ─▶ KramersKronigValidator ─▶ ModelSearch ─▶ PhysicalInterpreter │ ─▶ stdout JSON
 (main.cpp)      │                          ├─ fit ──────▶ CircuitFitter ─▶ LevenbergMarquardt                        │
                 │                          ├─ simulate ─▶ Circuit::impedance                                         │
                 │                          └─ validate / info                                                         │
                 └──────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

| Archivo | Clases | Responsabilidad |
|---|---|---|
| `Json.hpp/.cpp` | `Json`, `JsonError` | valor JSON, lectura (descendente recursiva, UTF-8, `\u`) y escritura |
| `LinearAlgebra.hpp/.cpp` | `Matrix`, `solve`, `inverse`, `leastSquares` | Gauss con pivoteo, Gauss-Jordan, QR de Householder |
| `Circuit.hpp/.cpp` | `Parameter`, `CircuitNode`, `Element` (+5), `Composite`, `Series`, `Parallel`, `ElementFactory`, `CircuitParser`, `Circuit` | modelo de circuitos |
| `Spectrum.hpp/.cpp` | `ImpedanceSpectrum` | datos medidos y magnitudes del PM6306 (Cp, Rp, D) |
| `Optimizer.hpp/.cpp` | `LeastSquaresProblem`, `LevenbergMarquardt`, `OptimizerResult` | mínimos cuadrados no lineales con límites |
| `Fitter.hpp/.cpp` | `CircuitFitter`, `FitResult`, `FitOptions`, `ErrorSummary` | ajuste CNLS, incertidumbres, AIC/AICc/BIC, identificabilidad |
| `KramersKronig.hpp/.cpp` | `KramersKronigValidator`, `KramersKronigResult` | validación Lin-KK |
| `ModelSearch.hpp/.cpp` | `Topology`, `Mutation` (+6), `MutationSet`, `ModelSearch`, `SearchReport` | identificación estructural |
| `Physics.hpp/.cpp` | `PhysicalInterpreter`, `Geometry`, `Interpretation` | papel físico, frecuencias características, εr, σ |
| `Engine.hpp/.cpp` | `Engine` | fachada: petición JSON → respuesta JSON |
| `app/main.cpp` |  | ejecutable de línea de comandos |

## 2. Modelo de circuitos (patrón Composite)

```
CircuitNode (abstracta)
├── Element (abstracta): nombre + vector<Parameter>
│   ├── Resistor               Z = R
│   ├── Capacitor              Z = 1/(jωC)
│   ├── Inductor               Z = jωL
│   ├── ConstantPhaseElement   Z = 1/(Q·(jω)ⁿ)
│   └── Warburg                Z = σ(1−j)/√ω
└── Composite (abstracta): vector<unique_ptr<CircuitNode>>
    ├── Series                 Z = Σ Zᵢ
    └── Parallel               1/Z = Σ 1/Zᵢ
```

* `clone()` hace copias profundas. `Circuit` tiene semántica de valor: su
  constructor de copia clona el árbol y reconstruye los punteros a
  parámetros. Así cada hilo de la búsqueda trabaja sobre su propia copia.
* `ElementFactory` (singleton) crea elementos a partir de su letra. Un
  elemento nuevo se agrega con `registerType('K', ...)` y queda disponible en
  el parser, el ajuste y la búsqueda.
* `Parameter` guarda el valor, los límites, la unidad, si está fijo, si el
  ajuste es en escala log10 y su `stderr_`. Las resistencias tienen un límite
  de 1 PΩ (no medible con el PM6306), lo que permite detectar R → ∞.

## 3. Ajuste: `CircuitFitter` + `LevenbergMarquardt`

* **Variables:** x = log10(valor) para R, C, L, Q y W (invariante de escala,
  porque recorren muchas décadas); n del CPE se ajusta lineal en [0, 1].
* **Residuos** (`modulus`): rᵢ = (Z_modelo − Z_medida)/|Z_medida|, parte real
  e imaginaria, 2N residuos.
* **Levenberg–Marquardt:** se resuelve (JᵀJ + λ·diag(JᵀJ))·δ = −Jᵀr. El
  jacobiano es por diferencias centradas. Los límites se imponen proyectando
  cada paso. λ se divide entre 3 si el paso mejora y se multiplica por 4 si
  empeora. Se detiene por ftol, xtol, gradiente o porque ningún paso mejora.
* **Varios arranques:** el primero desde la estimación inicial
  (`Circuit::guessFrom`) o los valores heredados; los demás con ±1 década
  aleatoria (±0.2 en n). Se queda el de menor costo.
* **Incertidumbres:** cov(x) = (JᵀJ)⁻¹·χ²/gl, con σ_valor = valor·ln10·σ_x.
* **Identificabilidad:** un parámetro en su límite (±0.01 década), o con
  incertidumbre > 100 %, hace que el modelo sea **no identificable**: los
  datos no lo determinan, señal de un elemento sobrante.
* **Criterios** (n = 2N residuos, k parámetros libres):
  * AIC = n·ln(χ²/n) + 2k
  * AICc = AIC + 2k(k+1)/(n−k−1)
  * BIC = n·ln(χ²/n) + k·ln n (por defecto)

  Con ~30 frecuencias, AIC tiende a añadir elementos que ajustan ruido; BIC
  penaliza ln(58) ≈ 4 por parámetro y es *consistente* (elige el modelo real
  cuando hay suficientes datos).

## 4. Validación Kramers–Kronig (Lin-KK)

Se ajusta por mínimos cuadrados **lineales** (QR) el modelo

Z(ω) = R0 + jωL + 1/(jωC) + Σₖ Rₖ/(1 + jωτₖ),

con τₖ equiespaciados en escala log desde 1/ω_max hasta 1/ω_min, más media
década a cada lado. Como cada término cumple KK, el residuo mide cuánto se
apartan los datos de un sistema lineal, causal y estable. El número de
elementos M crece hasta que μ = 1 − Σ|Rₖ<0|/Σ|Rₖ>0| < 0.85 (criterio de
Schönleber para evitar sobreajuste).

* `valid` = residuo RMS < 1 %.
* **Puntos sospechosos:** |residuo| > 3·RMS y > 1 %. Si
  `exclude_kk_outliers` está activo, se excluyen del ajuste. En el hongo E4,
  el punto de 300 Hz da un residuo de 5.3 % en los tres archivos.

## 5. Identificación estructural: `ModelSearch`

```
biblioteca (15 topologías) ─▶ ajustar en paralelo ─▶ ordenar por criterio
        ▲                                                │
        │            ┌──── tomar los beam_width mejores ◀┘
        │            ▼
        │      MutationSet::neighbours()  ─▶ normalizar ─▶ forma canónica ─▶ ¿vista? / ¿redundante? / ¿k > máx?
        │            │                                                         │ no
        └── repetir search_depth veces ◀── ajustar en paralelo (arranque en caliente) ◀┘
```

* **`Topology`:** árbol solo con la estructura y los nombres, fácil de
  transformar.
  * `normalize()` aplana serie(serie) y p(p).
  * `canonical()` cambia cada nombre por la letra de su tipo y ordena los
    hijos, porque serie y paralelo son conmutativos. Así `p(R1,C1)-R0` y
    `R5-p(C2,R7)` dan la misma forma y se ajustan una sola vez.
  * `isRedundant()` rechaza dos R/C/L directamente en paralelo o en la misma
    serie: su suma es un único elemento y sus valores no son identificables.
* **Mutaciones** (`Mutation`, patrón Strategy):

  | Clase | Transformación |
  |---|---|
  | `AddSeriesElement('R')`, `('L')` | X → R-X, L-X (si no existe ya en la raíz) |
  | `ParallelWithElement('R')`, `('C')` | elemento E → p(E,R), p(E,C) |
  | `AddParallelBranch` | p(…) → p(…,R), p(…,C), p(…,Q), p(…,R-C), p(…,R-Q) |
  | `CapacitorToCPE` | C → Q |
  | `AddSeriesArc` | X → X-p(R,C), X-p(R,Q) |
  | `AddWarburg` | rama R de un paralelo → R-W |

* **Versión «classic»** (`SearchOptions::mode = SearchMode::Classic`, opción
  JSON `"mode": "classic"`): solo circuitos RLC. `ModelSearch` usa
  `classicLibrary()` y `MutationSet::classic()` y fija
  `allowedElements = "RLC"`, de modo que se descarta cualquier candidato con
  Q o W (también los de una `library` propia). Mutaciones de esta versión:

  | Clase | Transformación |
  |---|---|
  | `AddSeriesElement('R')`, `('L')`, `('C')` | X → R-X, L-X, C-X |
  | `ParallelWithElement('R')`, `('C')`, `('L')` | elemento E → p(E,R), p(E,C), p(E,L) |
  | `AddParallelBranch("RCL", "CL")` | p(…) → p(…,R), p(…,C), p(…,L), p(…,R-C), p(…,R-L) |
  | `AddSeriesArc("CL")` | X → X-p(R,C), X-p(R,L) |

* **Arranque en caliente:** el hijo hereda los valores ya ajustados del padre
  para los elementos que comparte con él. Los elementos nuevos parten de la
  estimación inicial.
* **Paralelismo:** un *pool* de `std::thread` toma candidatos de un índice
  atómico. `CircuitFitter::fit` es `const` y cada tarea usa su propia copia
  del circuito, así que no hay estado compartido mutable.
* **Elección:** el mejor es el identificable con menor criterio. Después se
  aplica parsimonia: si otro identificable está a menos de Δ (2) y tiene
  menos parámetros, se elige ese.

## 6. Interpretación física: `PhysicalInterpreter`

Analiza la posición de cada elemento:

| Posición | Elemento | Papel asignado |
|---|---|---|
| serie en la raíz | R / L / C / Q | cables y contactos / inductancia parásita (aviso si > 10 µH) / bloqueo / polarización de electrodo |
| rama directa del 1.er paralelo | C | capacidad geométrica (alta frecuencia) |
| | R | conducción DC (fuga) |
| | Q | polarización lenta distribuida; n se clasifica (≈1 capacitor, 0.6–0.75 Jonscher, ≈0.5 difusión, < 0.45 conducción) |
| rama serie dentro de un paralelo | R-C / R-Q / R-W | relajación de Debye (τ = RC) / Cole-Cole / Randles (transferencia de carga + difusión) |

Frecuencias características:

* R‖C: 1/(2πRC)
* R‖Q: (1/RQ)^(1/n)/2π
* C‖Q (cruce): (Q·sin(nπ/2)/C)^(1/(1−n))/2π
* Rs·C: 1/(2πRsC)

Si hay `geometry`: C0 = ε0A/d, εr = C/C0, σ = d/(RA) y el aporte del CPE a
ε' a 1 kHz.

## 7. Cómo ampliar el motor

* **Nuevo elemento:** subclase de `Element` (constructor con
  `addParameter`, `impedance`, `clone`, `prefix`, `kind`) más
  `ElementFactory::instance().registerType('K', …)`. Para usarlo también en
  Python, agregue la clase equivalente en `cntfung/circuitsim/elements.py`.
* **Nueva mutación:** subclase de `Mutation` y `MutationSet::add(...)` en
  `MutationSet::standard()`.
* **Nueva topología en la biblioteca:** `ModelSearch::defaultLibrary()`, o
  desde Python con la opción `library`.
* **Nueva tarea:** método en `Engine` y una rama en `Engine::handle`.
  Documéntela en `PROTOCOLO_JSON.md`.

## 8. Pruebas

`tests/test_main.cpp` incluye un mini framework (`TEST`, `CHECK`,
`CHECK_NEAR`, `CHECK_THROWS`) y 14 pruebas: JSON, álgebra lineal, elementos,
parser, serie/paralelo y copia profunda, magnitudes del PM6306, recuperación
de parámetros, parámetros fijos, detección de parámetros no determinados,
KK con datos válidos y no causales, forma canónica y mutaciones,
identificación de un circuito sintético, protocolo y el ejemplo real del
hongo E4. `ctest` ejecuta además `engenie --demo`.

Del lado de Python, `tests/test_engenie.py` prueba la comunicación JSON:
simulación idéntica en C++ y Python, identificación, datos reales, errores y
ejecución por línea de comandos.
