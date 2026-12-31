# CNTFUNG — control del medidor RCL Fluke PM6306 desde Python

[![Pruebas](https://github.com/Jjgg103/CNTFUNG/actions/workflows/pruebas.yml/badge.svg)](https://github.com/Jjgg103/CNTFUNG/actions/workflows/pruebas.yml)

![Ajuste de un circuito equivalente a la impedancia medida de una muestra de hongo, de 100 Hz a 1 MHz](docs/img/ajuste_hongo_E4.png)

Programa en Python que controla un medidor RCL Fluke PM6306 por GPIB, mide barridos de impedancia de 50 Hz a 1 MHz y los convierte en un circuito equivalente. Sirve a un laboratorio que tiene este equipo y quiere medir y analizar desde el computador, con su propia interfaz o desde LabVIEW.

- **Qué hace:** habla con el equipo por un adaptador Prologix GPIB‑USB, grafica las medidas en una interfaz Tkinter y atiende a LabVIEW por un servidor TCP. Un motor en C++ (`Engenie/`) busca el circuito equivalente que mejor explica la medida.
- **Resultado:** la figura es la impedancia medida de una muestra de hongo (E4) con el circuito que ajustó el programa. Con un capacitor de 10 nF, el barrido da C = 9,74 nF, una pendiente de 0,999 en log(I/V) contra log(f) (ideal 1) y una fase media de −89,97° (ideal −90°).
- **Sin equipo:** un simulador del PM6306 permite usar todo el programa y correr las pruebas sin hardware.

> **In English:** Python control software for the Fluke PM6306 RCL meter over GPIB (Prologix adapter): frequency sweeps from 50 Hz to 1 MHz, a Tkinter GUI, a TCP server for LabVIEW, and a C++ engine that fits equivalent circuits to the measured impedance. Includes an instrument simulator, so it runs and is tested without hardware.

**Probarlo sin el equipo:**

```bash
pip install -r requirements.txt pytest
python3 -m cntfung info --sim     # una medida con el simulador
python3 -m cntfung --sim          # la interfaz gráfica
python3 -m pytest tests           # pruebas
```

---

## Detalle del proyecto

**Autor:** Juan José García Gil, con la asistencia de Claude (Anthropic) en el desarrollo.
© 2026 Juan José García Gil.

El dispositivo USB **FTDI FT232 (0403:6001)** es un adaptador
**Prologix GPIB‑USB** (`/dev/ttyUSB0`, firmware 6.107). En el bus GPIB, en la
**dirección 2**, hay un **Fluke PM6306 Programmable Automatic RCL Meter**
(`*IDN?` → `FLUKE,PM6306,0,V1.6/0000`): 50 Hz–1 MHz y 50 mV–2 V.

```
PC ──USB── FT232 (Prologix GPIB-USB) ──GPIB── Fluke PM6306 ──── DUT (10 nF)
```

## Estructura (POO)

| Archivo | Clase(s) | Función |
|---|---|---|
| `cntfung/transport.py` | `Transport` (abstracta), `PrologixGPIB` | Comunicación USB‑serie ↔ GPIB, segura entre hilos |
| `cntfung/simulator.py` | `SimulatedPM6306(Transport)` | Instrumento virtual (C ‖ Rp) para trabajar sin hardware |
| `cntfung/pm6306.py` | `PM6306`, `Measurement`, `InstrumentError` | Driver del instrumento |
| `cntfung/sweep.py` | `FrequencySweep`, `SweepResult` | Barridos lin/log, exportación CSV |
| `cntfung/analysis.py` | `CapacitorFit`, `fit_capacitor()` | Teoría I = 2πfCV y ajuste de C |
| `cntfung/gui.py` | `CNTFUNGApp` y sus paneles (`ConnectionFrame`, `SettingsFrame`, `ReadoutFrame`, `SweepFrame`, `PlotFrame`) | Interfaz Tkinter con gráfico Matplotlib |
| `cntfung/labview_server.py` | `LabVIEWServer`, `CommandInterpreter` | Servidor TCP para LabVIEW |
| `cntfung/circuitsim/` | `EquivalentCircuit`, `CircuitFitter`, `ImpedanceSpectrum`, `CircuitSimulatorApp`… | **Simulador y ajuste de circuitos equivalentes** (ver [`docs/SIMULADOR_CIRCUITOS.md`](docs/SIMULADOR_CIRCUITOS.md)) |
| `cntfung/circuitsim/engine.py` | `EngenieClient`, `EngineResult` | Comunicación JSON con el motor C++ |
| `Engenie/` (C++20, CLion) | `ModelSearch`, `CircuitFitter`, `KramersKronigValidator`, `Engine`… | **Motor que identifica el circuito equivalente** (ver [`Engenie/README.md`](Engenie/README.md)) |
| `scripts/fit_equivalent_circuit.py` | `EquivalentCircuitReport` | Ajuste/comparación de circuitos desde la consola |
| `scripts/sweep_capacitor_10nF.py` | `CapacitorSweepTest` | Prueba de verificación con 10 nF |
| `scripts/labview_client_test.py` | `LabVIEWStyleClient` | Cliente que imita un VI de LabVIEW |

## Uso

```bash
cd ~/CNTFUNG
pip install -r requirements.txt          # pyserial, numpy, matplotlib, scipy (Tkinter viene con Python)

python3 -m cntfung                       # interfaz gráfica
python3 -m cntfung server                # servidor LabVIEW (sin GUI), 127.0.0.1:5025
python3 -m cntfung info                  # ajustes y una medida por consola
python3 -m cntfung sim                   # simulador de circuitos equivalentes (o: python3 -m cntfung.circuitsim)
python3 scripts/sweep_capacitor_10nF.py  # prueba con el capacitor de 10 nF
# cualquier comando admite --sim (sin hardware), --port y --addr
```

Pruebas automáticas (sin hardware, con el simulador):

```bash
pip install pytest
python3 -m pytest tests
```

En VS Code, abra la carpeta (o `CNTFUNG.code-workspace`). En *Run and Debug*
están preconfigurados: GUI, servidor LabVIEW, prueba 10 nF (real/simulada),
cliente LabVIEW e info.

Uso como librería:

```python
from cntfung import open_meter, FrequencySweep
meter = open_meter()                 # autodetecta el FT232/Prologix
meter.set_level(1.0)
m = meter.measure_at(1000)           # Measurement(frequency=1000, current=6.18e-05, ...)
res = FrequencySweep(meter, 50, 1e6, 31, "log").run()
res.save_csv("data/barrido.csv")
meter.close()
```

## Simulador de circuitos equivalentes

`python3 -m cntfung.circuitsim` abre una ventana Tkinter para escribir
circuitos (`Rs-p(Cinf,Rp,Q1)`), simularlos, ajustarlos por mínimos cuadrados
complejos a un CSV del PM6306 y ver en el panel derecho la curva
experimental junto a la teórica. Para el **hongo E4** el circuito encontrado
es:

```
Rs-p(Cinf,Rp,Q1):  Rs = 319 Ω, C∞ = 14.18 pF, Rp = 170 MΩ, CPE Q = 179 pS·sⁿ, n = 0.60
error RMS 1.0 % en |Z|, 0.6° en fase, 1.5 % en Cp (100 Hz – 1 MHz)
```

El botón **«▶ Implementar»** (o F5) ejecuta el motor C++ **Engenie**: valida
los datos con Kramers–Kronig, prueba decenas de topologías y elige la mejor
por BIC. Con el hongo E4 encuentra `R0-p(C1,R1-W1,Q1)`, con un error de 0.36 %
en |Z|, después de excluir el punto anómalo de 300 Hz. Compilación y
protocolo JSON en [`Engenie/README.md`](Engenie/README.md).

Documentación completa, justificación del modelo y manual en
[`docs/SIMULADOR_CIRCUITOS.md`](docs/SIMULADOR_CIRCUITOS.md). Pruebas:
`python3 -m pytest -q tests`.

## Interfaz gráfica

* **Izquierda:** conexión (puerto, dirección GPIB, simulador), ajustes
  (frecuencia, nivel, circuito serie/paralelo), lectura en vivo de 8 magnitudes
  y panel de barrido.
* **Derecha:** área de gráfico Matplotlib con barra de zoom, desplazamiento y
  guardado. Se actualiza punto a punto durante el barrido.
* El botón **«Prueba capacitor 10 nF»** configura el caso de prueba
  (50 Hz–1 MHz, 31 puntos log, 1 V). Grafica la corriente medida junto a la
  curva teórica I = 2πfCV y al ajuste de C, y muestra el resumen en la barra
  de estado.

## Comandos del PM6306 (determinados experimentalmente)

No encontré en línea el *Programmer's Manual* del PM6306: solo hay copias del
manual de usuario tras registro o pago. El conjunto de comandos **no es SCPI**
y se obtuvo interrogando al equipo:

| Ajuste | Consulta | Respuesta de ejemplo |
|---|---|---|
| `FREQ <Hz>` | `FREQ?` | `FREQ 1.2E3` |
| `AC_LEVEL <V>` | `AC_LEVEL?` | `AC_LEVEL 2.00` |
| `MODE PAR\|SER` | `MODE?` | `MODE PAR` |
| | `CAP?` `RES?` `IMP?` `PHASE?` | `C 9.8317E-9` `R 13.787E6` `Z 17.986E3` `p -89.9` |
| | `DISS?` `Q?` `CURR?` `VOLTAGE?` | `D .001` `Q 771` `I .111E-3` `V 2.000` |
| | `PARAM?` `TRIGGER?` `AVERAGE?` `RANGE_HOLD?` `DC_BIAS?` `BIAS_VOLT?` | |
| | `*IDN?` `*ESR?` `*STB?` | |

Comportamientos que el driver ya tiene en cuenta:

1. **Tras `FREQ`, el equipo ignora durante ~1 s cualquier comando.** Responde
   con una línea en blanco y marca `*ESR?` = 32. El driver espera 1,2 s.
2. **Frecuencias discretas por debajo de ~400 Hz** (50, 60, 100, 120, 200,
   300 Hz…). Por encima admite 2–3 cifras significativas. Con un valor no
   admitido aplica el más cercano y marca ESR=32. El driver devuelve la
   frecuencia realmente aplicada y el barrido descarta los puntos repetidos.
3. **Magnitud fuera de rango → respuesta en blanco.** Por ejemplo, Rp y Q de
   un capacitor casi ideal (D ≈ 0). El driver devuelve `NaN`.
4. La fuente tiene impedancia interna (~100 Ω). A alta frecuencia la tensión
   en el DUT cae, así que la teoría se compara con la **V medida**
   (I = 2πf·C·Vx).

## Resultado de la verificación (capacitor 10 nF, 1 V, 50 Hz–1 MHz)

```
C ajustada               : 9.7379 nF   (C a 1 kHz: 9.832 nF; nominal 10 nF)
Pendiente log(I/V)-log(f): 0.9989      (ideal 1.000)
Fase media               : -89.97°     (ideal -90°)
VERIFICACIÓN: OK ✔
```

La corriente crece 20 dB/década, de 3,09 µA a 50 Hz a 9,87 mA a 1 MHz. Por
encima de ~100 kHz se aplana porque la fuente ya no sostiene 1 V sobre una
|Z| de pocas decenas de ohmios. La C aparente baja ligeramente a alta
frecuencia, efecto típico de la inductancia de los cables. Los datos y el
gráfico se guardan en `data/`.

## Ejecutable para Windows 10/11

`packaging/windows/build_windows.sh` genera `dist/CNTFUNG-windows-x64.zip` desde Linux. El paquete
no requiere instalar Python y contiene `CNTFUNG.exe` (medidor), `Simulador.exe` (circuitos
equivalentes), `engenie.exe` (motor C++), un Python 3.12 portátil en `runtime\` y `LEEME.txt`.
Los `.exe` son lanzadores en C compilados con Zig. Llevan el autor en *Propiedades → Detalles* y
ejecutan `runtime\pythonw.exe -I -m cntfung[.circuitsim]` con `CNTFUNG_HOME` = carpeta del
programa.

```bash
pip install ziglang                                   # compilador C/C++ con destino Windows
wine python-3.12.10-amd64.exe /quiet TargetDir='C:\Py312' Include_tcltk=1
wine 'C:\Py312\python.exe' -m pip install pyserial numpy matplotlib scipy
PYWIN=~/.wine/drive_c/Py312 ZIG="python -m ziglang" packaging/windows/build_windows.sh
```

PyInstaller no sirve con Wine 10: numpy ≥ 2 usa `ucrtbase.crealf`, que Wine no implementa. Por eso
se empaqueta un Python portátil. En Windows real esa función existe.

## Documentación

* [`docs/INFORME_TECNICO.md`](docs/INFORME_TECNICO.md): modelo teórico (capacitor ideal y real,
  fuente con resistencia interna, ajuste por mínimos cuadrados) y resultados experimentales.
* [`docs/GUIA_TECNICA.md`](docs/GUIA_TECNICA.md): manual de usuario y guía del código
  (arquitectura, clases, concurrencia, comandos del PM6306, cómo extender, problemas frecuentes).
* [`labview/LEEME_LabVIEW.md`](labview/LEEME_LabVIEW.md): protocolo y VI de ejemplo para LabVIEW.

## Licencia

[MIT](LICENSE) © 2026 Juan José García Gil. Las bibliotecas que usa (NumPy, SciPy, Matplotlib,
pySerial) no están incluidas en el repositorio y conservan sus propias licencias.
