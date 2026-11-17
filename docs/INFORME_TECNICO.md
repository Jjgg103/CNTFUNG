# Informe técnico: modelo teórico y verificación experimental

**Proyecto:** CNTFUNG (controlador del medidor RCL Fluke PM6306)
**Fecha:** 17‑11‑2026
**Dispositivo bajo prueba (DUT):** capacitor de 10 nF nominal

> Este informe explica **qué se mide y por qué**: los modelos físicos y
> matemáticos que implementa el código. Cada sección indica el archivo y la
> función donde está implementada. El manual de uso y la descripción de la
> programación están en [`GUIA_TECNICA.md`](GUIA_TECNICA.md).

---

## 1. Resumen

Se desarrolló un controlador en Python para el medidor RCL **Fluke PM6306**.
El PC accede al medidor por GPIB a través de un adaptador **Prologix GPIB‑USB**
(chip FTDI FT232). Para verificarlo se barrió la frecuencia de prueba de
**50 Hz a 1 MHz** (31 puntos logarítmicos, 1 V rms) y se midió la corriente
que atraviesa un capacitor de 10 nF.

| Magnitud | Resultado | Valor ideal / esperado |
|---|---|---|
| Capacidad a 1 kHz | **9,832 nF** | 10 nF ± tolerancia |
| Pendiente log(I/V) vs log(f) | **0,9989** | 1 (20 dB/década) |
| Fase media de Z | **−89,97°** | −90° |
| Resistencia interna de la fuente (deducida) | **100,0 Ω** | n/d |
| ESR del capacitor (deducida, 0,27–1 MHz) | **≈ 0,06–0,10 Ω** | n/d |
| Verificación automática | **OK** | n/d |

El comportamiento medido coincide con el de un capacitor casi ideal
alimentado por una fuente de 100 Ω de resistencia interna.

---

## 2. Cadena de medida

```
 ┌────────┐ USB  ┌─────────────────────┐ GPIB  ┌──────────────┐  4 terminales  ┌──────┐
 │   PC   │─────►│ Prologix GPIB-USB   │──────►│ Fluke PM6306 │───────────────►│ DUT  │
 │ Python │◄─────│ (FTDI FT232, ttyUSB)│◄──────│  dir. GPIB 2 │◄───────────────│10 nF │
 └────────┘      └─────────────────────┘       └──────────────┘                └──────┘
  pyserial         comandos "++..."             mnemónicos propios
                   + reenvío al bus             (no SCPI)
```

* El **FT232** solo convierte USB en un puerto serie virtual. El
  **Prologix** interpreta las líneas que empiezan por `++` (configuración del
  adaptador) y reenvía el resto al instrumento por GPIB (IEEE‑488).
  Implementado en `cntfung/transport.py` → `PrologixGPIB`.
* El **PM6306** aplica al DUT una tensión senoidal de frecuencia *f* y amplitud
  *V₀* (50 mV–2 V rms), mide en fase y cuadratura la tensión **Vx** en bornes
  del DUT y la corriente **Ix** que lo atraviesa, y de ahí calcula la impedancia
  compleja y los parámetros derivados (C, R, D, Q, fase).

---

## 3. Modelo teórico

### 3.1 Capacitor ideal

Para una excitación senoidal $v(t)=\sqrt2\,V\cos(\omega t)$ con $\omega = 2\pi f$,
la ley constitutiva $i = C\,\mathrm{d}v/\mathrm{d}t$ da en notación fasorial:

$$
\underline{Z}_C = \frac{1}{j\omega C}, \qquad
|Z_C| = \frac{1}{2\pi f C}, \qquad
\varphi_Z = -90^\circ
$$

y la corriente eficaz:

$$
\boxed{\,I = \frac{V_x}{|Z_C|} = 2\pi f\, C\, V_x\,}
$$

Consecuencias que el código usa para verificar:

1. **I es proporcional a f.** En escala log‑log, $\log I = \log f + \log(2\pi C V_x)$
   es una recta de **pendiente 1**, es decir, +20 dB/década.
2. **La fase de Z es −90°.** La corriente adelanta 90° a la tensión.
3. **C se recupera de cualquier punto** como $C = I/(2\pi f V_x)$.

Implementado en `cntfung/analysis.py` → `theoretical_current(f, V, C)`.

> **Importante:** se usa la tensión **medida** en el DUT, $V_x$
> (`Measurement.voltage`), y no la tensión programada $V_0$
> (`Measurement.level`). La sección 3.3 explica por qué.

### 3.2 Capacitor real: pérdidas y circuitos equivalentes

Un capacitor real disipa algo de energía. A una frecuencia dada se representa
con dos modelos equivalentes entre los que el PM6306 permite elegir
(`MODE PAR|SER`, `PM6306.set_mode`):

```
   Paralelo (PAR)                 Serie (SER)
   ┌───┤├───┐ Cp                  ──┤├──/\/\/──
 ──┤        ├──                     Cs    Rs (ESR)
   └──/\/\──┘ Rp
```

| Modelo | Admitancia / impedancia | Factor de disipación |
|---|---|---|
| Paralelo | $\underline{Y} = \dfrac{1}{R_p} + j\omega C_p$ | $D = \dfrac{1}{\omega C_p R_p}$ |
| Serie | $\underline{Z} = R_s + \dfrac{1}{j\omega C_s}$ | $D = \omega C_s R_s$ |

con $Q = 1/D = |\tan\varphi_Z|$ y las equivalencias:

$$
C_s = C_p\,(1+D^2), \qquad R_s = R_p\,\frac{D^2}{1+D^2}
\;\;\Longrightarrow\;\; R_p \approx \frac{1}{\omega^2 C^2 R_s}\quad (D\ll 1)
$$

Para este capacitor $D \le 0{,}006$, así que $C_s \approx C_p$ con un error
menor de 4·10⁻⁵. El modo elegido no afecta a C.

**Consecuencia práctica.** Cuando $D \to 0$, $R_p \to \infty$ y
$Q \to \infty$, y el instrumento no puede representarlos: responde con una
línea en blanco. El driver lo traduce a `NaN` (`PM6306.read`). Por eso en el
barrido a 1 V, `resistance` y `quality` solo tienen valor por encima de unos
300 kHz, donde las pérdidas ya son medibles.

**ESR deducida.** Con los puntos de alta frecuencia en modo paralelo:

| f | Rp medida | D | $R_s = 1/(\omega^2C^2R_p)$ |
|---|---|---|---|
| 267 kHz | 40 799 Ω | 0,001 | 0,091 Ω |
| 371 kHz | 25 390 Ω | 0,002 | 0,076 Ω |
| 517 kHz | 16 790 Ω | 0,002 | 0,059 Ω |
| 719 kHz | 9 328 Ω | 0,002 | 0,056 Ω |
| 1 MHz | 2 804 Ω | 0,006 | 0,099 Ω |

(A 700 Hz el equipo también entregó $R_p$ = 20,5 MΩ. Corresponde a las fugas
del dieléctrico, no a la ESR, que a esa frecuencia es despreciable.)

Una resistencia serie de alrededor de **0,1 Ω** es coherente con la de los
terminales, las conexiones y los cables de prueba.

### 3.3 Efecto de la impedancia interna de la fuente

La fuente del PM6306 no es ideal: tiene una resistencia interna $R_0$. El DUT
forma con ella un divisor de tensión:

```
   V0 (programada)
  ──○───/\/\/\───┬────── Vx (medida)
        R0       │
                ═╪═ Z_C
                 │
  ──○────────────┴──────
```

$$
V_x = V_0\,\frac{|Z_C|}{|R_0 + Z_C|}
\qquad\Rightarrow\qquad
I = \frac{V_0}{|R_0 + Z_C|} = \frac{V_0}{\sqrt{R_0^2 + (2\pi f C)^{-2}}}
$$

Se distinguen dos regímenes, separados por la **frecuencia de esquina**:

$$
f_c = \frac{1}{2\pi R_0 C}
$$

* $f \ll f_c$: $|Z_C| \gg R_0$, $V_x \approx V_0$ y $I \approx 2\pi f C V_0$
  (recta de pendiente 1).
* $f \gg f_c$: $|Z_C| \ll R_0$, $V_x \to 0$ e $I \to V_0/R_0$ (la corriente
  se **satura**).

**Estimación de $R_0$ a partir de los datos.** Como el DUT es casi
puramente reactivo, $|R_0 + Z_C|^2 = R_0^2 + |Z_C|^2$, y entonces:

$$
R_0 = \sqrt{\left(\frac{V_0\,|Z|}{V_x}\right)^2 - |Z|^2}
$$

| f [kHz] | 51 | 71 | 99 | 138 | 192 | 267 | 371 | 517 | 719 | 1000 |
|---|---|---|---|---|---|---|---|---|---|---|
| $R_0$ [Ω] | 100,4 | 100,2 | 100,0 | 99,9 | 99,9 | 99,9 | 99,9 | 100,0 | 99,9 | 99,9 |

Resulta $R_0 = 100{,}0 \pm 0{,}2$ Ω, y con ello
$f_c = 1/(2\pi\cdot 100\,\Omega \cdot 9{,}83\,\text{nF}) \approx$ **162 kHz**.
Es exactamente donde la curva medida se aparta de la recta (figura 1). El
límite de saturación $V_0/R_0 = 10$ mA coincide con los 9,87 mA medidos a
1 MHz.

Por eso la comparación teórica usa $I = 2\pi f C V_x$ con la tensión medida:
así el modelo es válido en todo el rango sin tener que conocer $R_0$.
El simulador (`cntfung/simulator.py`) incluye este mismo modelo
($R_0 = 100$ Ω) y reproduce la saturación.

### 3.4 Estimación de C por mínimos cuadrados

Con $x_i = 2\pi f_i V_{x,i}$, el modelo es lineal y sin término independiente:
$I_i = C\,x_i + \varepsilon_i$. Minimizando $\sum_i (I_i - C x_i)^2$ se obtiene:

$$
\hat C_{LS} = \frac{\sum_i x_i I_i}{\sum_i x_i^2}
$$

Implementado en `analysis.fit_capacitor` → `CapacitorFit.c_fit`.

**Observación sobre la ponderación.** Este estimador da a cada punto un peso
proporcional a $x_i^2$, de modo que lo dominan los puntos de alta frecuencia.
Allí los parásitos (inductancia y capacitancia de cables, exactitud del
equipo a 1 MHz) hacen que la C aparente baje (sección 4). Comparación de
estimadores sobre los mismos datos:

| Estimador | Resultado |
|---|---|
| $\hat C_{LS}$ (implementado) | 9,738 nF |
| media de $I_i/x_i$ (peso relativo uniforme) | 9,812 nF |
| media de $I_i/x_i$ con f ≤ 10 kHz | 9,831 nF |
| $1/(2\pi f\,|Z|)$ con f ≤ 10 kHz | 9,832 nF |
| lectura directa `CAP?` a 1 kHz | 9,832 nF |

Para caracterizar el **valor del componente** conviene usar la lectura a
baja o media frecuencia (≈ 9,83 nF, −1,7 % del nominal, dentro de cualquier
tolerancia comercial de ±5 % o ±10 %). $\hat C_{LS}$ sirve para comprobar
que todo el barrido es coherente con un único modelo capacitivo.

### 3.5 Estimación de la pendiente

Se ajusta una recta por mínimos cuadrados a $\log_{10}(I/V_x)$ frente a
$\log_{10} f$ (`numpy.polyfit`, grado 1). Dividir por $V_x$ elimina la
saturación de la sección 3.3. La pendiente ideal es exactamente 1; se midió
**0,9989**.

### 3.6 Error relativo frente al valor nominal

$$
e_i = \frac{I_i - 2\pi f_i C_{nom} V_{x,i}}{2\pi f_i C_{nom} V_{x,i}}
$$

Se informa $\max|e_i|$ (4,3 %). Lo domina la diferencia entre el valor real
(9,83 nF) y el nominal (10 nF), que aporta −1,7 %, más la resolución de 3
cifras con que el PM6306 entrega la corriente (`I .111E-3`).

### 3.7 Criterio de aceptación

`CapacitorFit.passed(tolerance=0.10)` da la prueba por buena si:

$$
\left|\frac{\hat C_{LS}}{C_{nom}} - 1\right| < 10\,\% \quad\text{y}\quad |m - 1| < 0{,}05
$$

---

## 4. Resultados experimentales

Condiciones: $V_0$ = 1,00 V rms, modo PAR, 31 frecuencias pedidas en
progresión logarítmica de 50 Hz a 1 MHz. Las frecuencias se redondean a los
valores admitidos por el instrumento (sección 5). Duración: unos 90 s.
Datos completos en [`barrido_10nF_real.csv`](barrido_10nF_real.csv).

![Figura 1: corriente y fase medidas frente a la teoría](img/barrido_10nF_real.png)

*Figura 1.* Arriba: corriente medida (puntos), teoría con 10 nF (línea) y
ajuste (trazos). Abajo: fase de Z.

Extracto:

| f [Hz] | Vx [V] | Ix [A] | 2πfC·Vx (10 nF) | \|Z\| [Ω] | Fase [°] | C [nF] |
|---|---|---|---|---|---|---|
| 50 | 1,000 | 3,09·10⁻⁶ | 3,14·10⁻⁶ | 323 550 | −90,0 | 9,838 |
| 1 000 | 1,000 | 6,18·10⁻⁵ | 6,28·10⁻⁵ | 16 188 | −90,0 | 9,832 |
| 9 800 | 0,998 | 6,04·10⁻⁴ | 6,15·10⁻⁴ | 1 652 | −90,0 | 9,828 |
| 99 200 | 0,853 | 5,22·10⁻³ | 5,32·10⁻³ | 163,4 | −90,0 | 9,819 |
| 1 000 000 | 0,164 | 9,87·10⁻³ | 1,03·10⁻² | 16,62 | −89,7 | 9,574 |

**Variación de la C aparente con la frecuencia:** 9,838 nF (50 Hz) → 9,829
(7 kHz) → 9,809 (192 kHz) → 9,574 nF (1 MHz). Es estable al 0,1 % hasta
unos 10 kHz y baja un 2,6 % a 1 MHz. Esta caída es típica de los elementos
parásitos del montaje (cables y fijación) y de la menor exactitud del equipo
en el extremo alto. No se hizo corrección de abierto/corto, que el PM6306
permite desde el panel frontal.

**Fase:** −90,0° en casi todo el rango y −89,7° a 1 MHz, coherente con
$\varphi = -90^\circ + \arctan D$ y D = 0,006.

![Figura 2: interfaz gráfica tras ejecutar la prueba](img/gui_prueba_10nF.png)

*Figura 2.* La interfaz gráfica tras pulsar «Prueba capacitor 10 nF» con el
equipo real.

---

## 5. Comportamiento del instrumento que condiciona el modelo de software

No fue posible conseguir el *Programmer's Manual* del PM6306. Los comandos y
estas características se determinaron de forma experimental (firmware V1.6):

| Observación | Consecuencia en el código |
|---|---|
| Comandos propios, no SCPI (`FREQ`, `AC_LEVEL`, `MODE`, `CAP?`, `CURR?`…). Respuesta `"<etiqueta> <valor>"` | Expresión regular `PM6306._REPLY` y tabla `PM6306.QUERIES` |
| Tras `FREQ`, el equipo ignora todo comando durante ≈ 1 s (responde en blanco y marca ESR = 32) | `FREQ_BUSY_S = 1.2`; `_busy_until` y `_wait_ready()` bloquean el envío |
| Por debajo de ≈ 400 Hz solo hay frecuencias discretas (50, 60, 100, 120, 200, 300 Hz…). Ante otro valor aplica la más cercana y marca ESR = 32 | `set_frequency` devuelve la frecuencia **real** y no lo trata como error; el barrido descarta duplicados |
| Las magnitudes fuera de rango se responden en blanco | `read()` devuelve `NaN` tras 2 intentos |
| Si una respuesta llega tarde, queda en el búfer y desfasa las siguientes | `query()` vacía el búfer antes de enviar; Device Clear (`++clr`) para resincronizar |

---

## 6. Limitaciones y mejoras posibles

1. **Ponderación del ajuste.** Un estimador ponderado
   ($\hat C = \sum (I_i/x_i)/N$) o limitado a $f < f_c$ caracteriza mejor el
   componente que $\hat C_{LS}$.
2. **Corrección de abierto/corto.** Mejoraría la exactitud por encima de
   100 kHz.
3. **Resolución de la corriente.** El equipo entrega Ix con 3 cifras. Para
   calcular C es más preciso usar $1/(2\pi f |Z|)$ o la lectura directa `CAP?`
   (5 cifras).
4. **Tiempo de barrido.** Unos 2,9 s por punto: 1,2 s de espera tras `FREQ` y
   10 consultas GPIB.
5. **Comandos no explorados:** promediado (`AVERAGE`), disparo (`TRIGGER`) y
   polarización DC (`DC_BIAS`, `BIAS_VOLT`). Se consultan pero no se modifican.
