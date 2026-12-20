# Simulador de circuitos equivalentes: CNTFUNG

Herramienta para **simular** circuitos equivalentes y **ajustarlos** a los
barridos de impedancia medidos con el Fluke PM6306. La curva teórica del
circuito se grafica sobre la experimental en el panel derecho.

```bash
cd ~/CNTFUNG
python3 -m cntfung.circuitsim          # o bien: python3 -m cntfung sim
python3 -m cntfung.circuitsim --data "Hongo E4 res.csv"
python3 -m cntfung.circuitsim --preset "Placas de cobre en aire (OK)"
```

Al iniciar se carga el circuito encontrado para el **hongo E4** junto con su
barrido (`docs/hongo_E4_impedancia.csv`).

![Simulador](img/simulador_circuito.png)

---

## 1. Circuito equivalente encontrado (hongo E4)

### 1.1 Datos

Los tres archivos `Hongo E4 impedancia.csv`, `Hongo E4 res.csv` y
`con hongo Capacitancia E4.csv` contienen **todas** las magnitudes (el PM6306
mide la Z compleja y de ella calcula C, R, D y Q). Se usaron |Z| y la fase,
que son las que el instrumento mide directamente, y de ellas se reconstruyen
Cp, Rp y D. El equipo estaba en **modo paralelo**: Cp = Im(Y)/ω y
Rp = 1/Re(Y) reproducen exactamente las columnas `capacitance` y `resistance`.

Se descartan los puntos de **50 Hz y 60 Hz**: la fase sale en −131°/+137°,
fuera del rango ±90° posible para un elemento pasivo. Es interferencia de la
red eléctrica.

### 1.2 Comportamiento medido (100 Hz – 1 MHz)

| Magnitud | 100 Hz | 1 kHz | 100 kHz | 1 MHz |
|---|---|---|---|---|
| Cp | 25.4 pF | 18.6 pF | 14.9 pF | 14.6 pF |
| Rp | 93 MΩ | 39 MΩ | 2.8 MΩ | 0.28 MΩ |
| Fase | −56° | −77.5° | −87.8° | −87.8° |
| D | 0.67 | 0.22 | 0.039 | 0.039 |

* **Cp crece hacia bajas frecuencias**, de forma gradual y sin escalón.
  Es dispersión dieléctrica, no una relajación única.
* **D cae de 0.67 a 0.033** y vuelve a subir un poco por encima de 300 kHz.
* Rp no es constante: baja más o menos como f^−0.6.

### 1.3 Modelo: `Rs-p(Cinf,Rp,Q1)`

```
         ┌──── Cinf ────┐
 o── Rs ─┼──── Rp ──────┼──o
         └──── Q1 (CPE)─┘
```

Z(ω) = Rs + 1 / ( jωC∞ + 1/Rp + Q·(jω)ⁿ )

| Parámetro | Valor ajustado | Incertidumbre (1σ) | Significado físico |
|---|---|---|---|
| Rs | 319 Ω | ± 83 Ω (26 %) | Cables y contactos. Solo se nota a > 300 kHz (D_s = ωRsC∞ ≈ 0.028 a 1 MHz) |
| C∞ | **14.18 pF** | ± 0.08 pF (0.5 %) | Capacidad geométrica (polarización electrónica/atómica, rápida) |
| Rp | **170 MΩ** | ± 9 MΩ (5 %) | Fuga de conducción en continua a través de la muestra |
| Q1.Q | 179 pS·sⁿ | ± 17 pS·sⁿ (10 %) | Amplitud de la polarización lenta (iónica/interfacial) del hongo |
| Q1.n | **0.60** | ± 0.012 (2 %) | Exponente del CPE: 1 sería un capacitor ideal y 0 una resistencia |

Calidad del ajuste (29 puntos, 5 parámetros): error RMS de **1.0 % en |Z|**,
**0.6° en fase**, **1.5 % en Cp** y 0.012 en D.

Los otros dos archivos dan el mismo circuito, con valores muy parecidos (las
diferencias están dentro de las incertidumbres):

| Archivo | Rs | C∞ | Rp | Q | n |
|---|---|---|---|---|---|
| Hongo E4 impedancia | 319 Ω | 14.18 pF | 170 MΩ | 179 p | 0.599 |
| Hongo E4 res | 283 Ω | 13.99 pF | 163 MΩ | 186 p | 0.596 |
| con hongo Capacitancia E4 | 260 Ω | 13.98 pF | 165 MΩ | 213 p | 0.591 |

**Interpretación.** Las dos ramas lentas (CPE y Rp) igualan su peso a C∞
alrededor de 50 Hz: |Q(jω)ⁿ|·sin(nπ/2) = ωC∞ en ω ≈ 330 rad/s. Por eso
domina el comportamiento capacitivo ideal (fase cercana a −88°) por encima
de ~10 kHz, mientras que por debajo aparece la dispersión típica de los
materiales biológicos y heterogéneos (respuesta dieléctrica universal de
Jonscher, σ(ω) ∝ ωⁿ). Un CPE con n ≈ 0.6 indica una distribución ancha de
tiempos de relajación.

### 1.4 Por qué este circuito y no otro

Se ajustaron siete candidatos con el mismo método. El **AIC** (criterio de
Akaike) penaliza los parámetros de más: un modelo con un parámetro extra
tiene que bajar el AIC en más de 2 para justificarse.

| Circuito | k | χ²/gl | AIC | |Z| | fase | Cp |
|---|---|---|---|---|---|---|
| **Rs-p(Cinf,Rp,Q1)** | 5 | 1.12e-4 | **−522.7** | 1.01 % | 0.60° | 1.49 % |
| Rs-p(Cinf,Rp,R1-Q1) | 6 | 1.13e-4 | −521.5 | 1.00 % | 0.59° | 1.48 % |
| p(Cinf,Rp,Q1) | 4 | 1.40e-4 | −510.7 | 0.99 % | 0.74° | 1.50 % |
| Rs-p(Cinf,Q1) | 4 | 5.19e-4 | −434.8 | 2.42 % | 1.13° | 3.09 % |
| p(C1,Q1) | 3 | 5.94e-4 | −427.9 | 2.40 % | 1.36° | 3.12 % |
| p(Cinf,Rp,R1-C1) (Debye) | 4 | 1.92e-3 | −358.8 | 4.35 % | 2.36° | 5.22 % |
| p(C1,R1) | 2 | 1.38e-2 | −246.6 | 12.3 % | 5.97° | 15.2 % |

* **C‖R** no puede reproducir la variación de Cp (error del 15 %).
* **Debye** (una sola relajación R1·C1) mejora, pero sigue en el 5 %: la
  dispersión es más ancha que la de un único tiempo de relajación.
* **El CPE** es lo que más mejora el ajuste. Agregar **Rp** reduce el error en
  D a bajas frecuencias, y **Rs** explica la subida de D por encima de 300 kHz.
* Poner una R en serie con el CPE no mejora nada (el AIC sube y R1 queda
  indeterminada).

Para repetir la comparación: botón **«Comparar modelos…»** en la GUI, o desde
la consola:

```bash
python3 scripts/fit_equivalent_circuit.py docs/hongo_E4_impedancia.csv --compare --plot data/ajuste.png
```

![Ajuste](img/ajuste_hongo_E4.png)

### 1.5 Placas en aire (referencia)

El barrido `data/OK.csv` (placas de 28 × 28 mm, 0.11 mm, sin muestra) se
ajusta a `p(C1,R1)` con **C1 = 42.0 pF ± 0.07 pF**. R1 llega al límite
superior de 1 PΩ, es decir, la fuga es inmedible: es un capacitor casi
ideal. El valor teórico es 63.14 pF, y la diferencia se debe a que la
separación efectiva es de ~0.165 mm. Está disponible como predefinido
«Placas de cobre en aire (OK)».

### 1.6 Límites del análisis

* **Rs** tiene una incertidumbre del 26 %: solo influye en los 3 o 4 puntos de
  más alta frecuencia. Para precisarla habría que medir por encima de 1 MHz o
  hacer la compensación «short» del PM6306.
* Los puntos de 100 a 300 Hz son ruidosos (|Z| ≈ 20–50 MΩ, corrientes de
  20–40 nA). Hay un punto anómalo a 300 Hz en los tres archivos.
* El modelo describe el comportamiento **eléctrico**. Para pasar C∞ a
  permitividad, εr∞ = C∞·d/(ε₀A), se necesita la separación real con el hongo
  entre las placas.

### 1.7 Resultado del motor Engenie (identificación automática)

El motor C++ [`Engenie`](../Engenie/README.md) automatiza y amplía este
análisis:

* **Kramers–Kronig** detecta que el punto de **300 Hz** no es físicamente
  consistente (residuo del 5.3 %, en los tres archivos) y lo excluye.
* **Explora 73 topologías** en 0.5 s.
* Con **BIC** elige `R0-p(C1,R1-W1,Q1)`:

| Parámetro | Valor | ± |
|---|---|---|
| R0 | 293 Ω | 8 % |
| C1 | 14.11 pF | 0.2 % |
| R1 | 155 MΩ | 4 % |
| W1 | 216 MΩ·s^-½ | 30 % |
| Q1 | 157 pS·sⁿ, n = 0.61 | 5 %, 0.9 % |

El error RMS baja a **0.36 % en |Z|** y 0.08° en fase (antes era 1.0 % y
0.6°). La diferencia con §1.3 está en la rama de fuga: en vez de una Rp
pura, el motor encuentra **R1 en serie con un Warburg**, es decir,
conducción DC limitada por difusión iónica. Es un comportamiento típico de
muestras biológicas hidratadas entre electrodos bloqueantes. Ese detalle no
se veía mientras el punto de 300 Hz contaminaba el ajuste. El modelo
`Rs-p(Cinf,Rp,Q1)` sigue siendo una buena descripción simplificada.

Los dos circuitos están disponibles como predefinidos: «Hongo E4 (medido)»
y «Hongo E4 (Engenie)».

---

## 2. Manual de la interfaz

### 2.1 Panel izquierdo

**Pestaña «Circuito»**

* **Predefinido:** carga un circuito guardado en `cntfung/circuitsim/presets/`
  (hongo E4, placas en aire, C‖R, Debye, Randles, RLC). Si el predefinido
  apunta a un archivo de datos, también lo carga.
* **Expresión:** escriba el circuito y pulse *Aplicar* o Enter (notación en
  §3). Los parámetros con el mismo nombre conservan su valor y los nuevos se
  estiman a partir de los datos.
* **Esquema:** dibujo del circuito con los valores actuales.
* **Parámetros:** una fila por parámetro.
  * Campo de valor: admite prefijos SI (`14.2p`, `170M`, `3.3k`, `1e-10`).
    Se aplica con Enter.
  * Deslizador: mueve el valor ±1.5 décadas (o entre 0 y 1 para `n`) y la
    curva teórica se actualiza en vivo. Al soltarlo se vuelve a centrar.
  * **fijo:** el ajuste no modifica ese parámetro.
  * **± %:** incertidumbre estándar del último ajuste.

**Pestaña «Datos y ajuste»**

* **Abrir CSV…:** cualquier barrido guardado por CNTFUNG (*Guardar CSV…* en
  la GUI del medidor o `SweepResult.save_csv`).
* **f mín / f máx:** rango que se usa en el ajuste (por defecto ≥ 100 Hz).
  Los puntos fuera de ese rango o inválidos se dibujan como círculos grises
  huecos.
* **Ponderación:** *Relativa a |Z|* (recomendada), *ln|Z| y fase* o
  *Absoluta*.
* **Arranques:** número de puntos de partida aleatorios para evitar mínimos
  locales.
* **Estimar iniciales:** calcula valores de partida a partir de los datos.
* **Ajustar:** corre el ajuste CNLS en segundo plano y muestra el informe con
  los parámetros, sus incertidumbres, χ²/gl, AIC y los errores RMS en |Z|,
  fase, Cp, Rp y D.
* **Comparar modelos…:** ajusta una lista editable de circuitos y los ordena
  por AIC. Con doble clic se carga el elegido.

![Ajuste](img/simulador_ajuste.png)

* **▶ Implementar (motor Engenie):** ejecuta el motor C++ (ver la pestaña «Motor Engenie» más abajo).

**Pestaña «Simulación»**

* Rango y número de puntos de la curva teórica. Por defecto usa el rango de
  los datos; si no hay datos, simula el circuito solo.
* **Evaluar en una frecuencia:** |Z|, fase, Cp, Rp, Cs, Rs y D del modelo.
* **Exportar curva teórica CSV:** guarda todas esas magnitudes del modelo.

**Pestaña «Motor Engenie»**

* **Criterio:** BIC (recomendado), AICc o AIC.
* **Generaciones de mutación**, modelos mutados por generación, máximo de
  parámetros y arranques por ajuste.
* **Validar Kramers–Kronig y excluir puntos que lo violan.**
* **Geometría de la celda** (opcional): con el área y la separación, el motor
  calcula εr y σ.
* **▶ Implementar** (también F5 o *Motor → Implementar*). Si el motor no está
  compilado, ofrece compilarlo con el CMake de CLion. La barra muestra el
  progreso y la bitácora, cada etapa.
* Al terminar, el mejor circuito se **carga solo** en el simulador (esquema,
  parámetros con ±, curva teórica) y se abre una ventana con el **ranking**
  de circuitos, la validación KK y la interpretación física. Con doble clic
  se carga cualquier otro circuito del ranking.

![Motor](img/engenie_resultado.png)

### 2.2 Panel derecho

El selector **Vista** cambia entre:

| Vista | Contenido |
|---|---|
| Resumen | Cp, Rp, \|Z\| y fase (2×2) |
| Capacidad Cp y disipación D | las dos magnitudes de la medida «Capacitancia» |
| Resistencia Rp | la de la medida «res» |
| Bode | \|Z\| y fase (medida «impedancia») |
| Serie: Cs y Rs | equivalentes en modo serie |
| Nyquist | −Z'' frente a Z' |
| Residuos | (Z_modelo − Z_medida)/\|Z\| en %, parte real e imaginaria |

Puntos azules: experimental. Línea roja: modelo. La barra de Matplotlib
permite hacer zoom, desplazarse y guardar la imagen. También se puede usar
*Archivo → Guardar figura…*.

![Nyquist](img/simulador_nyquist.png)

### 2.3 Menú Archivo

Abrir datos (Ctrl+O), abrir/guardar circuito JSON (Ctrl+S), exportar curva
teórica, guardar figura. El JSON guarda la expresión, los valores, qué
parámetros están fijos, las incertidumbres, el archivo de datos y el rango de
frecuencias. Para crear un predefinido nuevo, guarde el circuito en
`cntfung/circuitsim/presets/`.

---

## 3. Notación de circuitos

| Expresión | Significado |
|---|---|
| `R1`, `Cinf`, `Q1` | elemento: **letra del tipo** + identificador único |
| `A-B-C` | en serie |
| `p(A,B,C)` | en paralelo (la `p` minúscula está reservada) |

| Letra | Elemento | Impedancia | Parámetros |
|---|---|---|---|
| R | resistencia | Z = R | `R1` (Ω) |
| C | capacitor | Z = 1/(jωC) | `C1` (F) |
| L | inductor | Z = jωL | `L1` (H) |
| Q | elemento de fase constante | Z = 1/(Q(jω)ⁿ) | `Q1.Q` (S·sⁿ), `Q1.n` (0–1) |
| W | Warburg semi-infinito | Z = σ(1−j)/√ω | `W1` (Ω·s^−½) |

Ejemplos: `p(C1,R1)`, `Rs-p(Cinf,Rp,Q1)`, `R0-p(Cdl,Rct-W1)` (Randles),
`R1-L1-C1` (RLC serie), `p(R1-C1,R2-C2,Cinf)` (dos relajaciones de Debye).

---

## 4. Método de ajuste

Mínimos cuadrados no lineales complejos (CNLS) con
`scipy.optimize.least_squares` (*trust region reflective*, con límites):

* Residuos (ponderación por defecto): rᵢ = (Z_modelo − Z_medida)/|Z_medida|,
  parte real e imaginaria. Así cada punto pesa lo mismo aunque |Z| vaya de
  10 kΩ a 50 MΩ.
* R, C, L, Q y W se ajustan en log10, que es invariante de escala; n se ajusta
  de forma lineal en [0, 1]. Las resistencias tienen un límite de 1 PΩ.
* Se hacen varios arranques: el primero desde los valores actuales y los
  demás con perturbaciones de ±1 década. Se queda el de menor costo.
* Incertidumbres: cov = (JᵀJ)⁻¹·χ²/gl, propagadas desde log10.
* AIC = 2N·ln(χ²/2N) + 2k, donde N es el número de frecuencias y k el de
  parámetros libres.

---

## 5. Arquitectura del código (POO)

```
cntfung/circuitsim/
├── elements.py    Parameter · CircuitNode (ABC) ─┬─ Element ─┬─ Resistor, Capacitor,
│                                                 │           └─ Inductor, CPE, Warburg
│                                                 └─ Composite ─┬─ Series
│                                                               └─ Parallel
├── parser.py      CircuitParser, CircuitSyntaxError     (texto → árbol)
├── model.py       EquivalentCircuit                     (árbol + parámetros + JSON + estimación)
├── spectrum.py    ImpedanceSpectrum                     (CSV PM6306, Cp, Rp, Cs, Rs, D, …)
├── fitting.py     CircuitFitter, FitResult, compare_models
├── plotting.py    PlotView (ABC) ─┬─ GridView, NyquistView, ResidualView ; SpectrumPlotter
├── schematic.py   SchematicRenderer                     (esquema en tk.Canvas)
├── units.py       eng(), parse_value()                  (prefijos SI)
├── engine.py      EngenieClient, EngineResult, RankedModel   (JSON ↔ motor C++ Engenie)
├── gui.py         CircuitSimulatorApp(tk.Tk), CircuitTab, DataFitTab, SimulationTab, EngineTab,
│                  ParameterTable/ParameterRow, PlotPanel, ModelComparisonDialog, EngineResultDialog
├── presets/*.json circuitos predefinidos
└── __main__.py    python -m cntfung.circuitsim
scripts/fit_equivalent_circuit.py   ajuste/comparación/figura desde la consola
tests/test_circuitsim.py            24 pruebas (pytest)
tests/test_engenie.py               7 pruebas de la comunicación con el motor
```

Patrones usados:

* **Composite:** `Series` y `Parallel` contienen nodos y calculan Z de forma
  recursiva.
* **Registro de subclases:** cada `Element` se registra por su letra en
  `Element.registry` (`__init_subclass__`), y el parser lo usa.
* **Strategy:** las vistas de gráfico (`PlotView`) se intercambian en
  `SpectrumPlotter`.
* La GUI ajusta en un hilo, sobre una **copia** del circuito, y recoge el
  resultado con `after()` + `queue`. La ventana no se congela.

### 5.1 Uso como librería

```python
from cntfung.circuitsim import EquivalentCircuit, ImpedanceSpectrum, CircuitFitter

data = ImpedanceSpectrum.from_pm6306_csv("docs/hongo_E4_impedancia.csv")
circ = EquivalentCircuit("Rs-p(Cinf,Rp,Q1)")
circ.guess_from(data, fmin=100)
res = CircuitFitter(circ, data, fmin=100).fit()
print(res.report())
print(circ.values())            # {'Rs': 319.1, 'Cinf': 1.418e-11, ...}

sim = ImpedanceSpectrum.from_circuit(circ, [1e3, 1e4])
print(sim.cp, sim.rp, sim.dissipation)
```

### 5.2 Agregar un elemento nuevo

Basta con una subclase de `Element`. Se registra sola y queda disponible en
el parser, la GUI, el esquema (como caja con su letra) y el ajuste:

```python
class ColeCole(Element):          # ejemplo: letra K
    prefix, kind = "K", "Cole-Cole"
    _param_specs = (("R", 1e6, "Ω", 0, 1e15, True),
                    ("tau", 1e-3, "s", 0, np.inf, True),
                    ("a", 0.8, "", 0, 1, False))
    def impedance(self, omega):
        r, tau, a = (p.value for p in self._params)
        return r / (1 + (1j * omega * tau) ** a)
```

---

## 6. Pruebas

```bash
python3 -m pytest -q tests
```

Cubren: elementos, serie/paralelo, ida y vuelta del parser, errores de
sintaxis, magnitudes del PM6306 frente a las columnas del CSV, recuperación
de parámetros sintéticos con ruido, parámetros fijos, el ajuste del hongo E4,
JSON, predefinidos y unidades.
