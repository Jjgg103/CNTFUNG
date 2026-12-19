# Guía técnica y manual de usuario: CNTFUNG

> Documento de referencia para **usar**, **entender** y **modificar** el
> código. Las rutas `archivo.py → Clase.método` permiten seguir la guía con el
> código abierto en VS Code (Ctrl+P y el nombre del archivo; Ctrl+Shift+O para
> saltar a un símbolo). El modelo físico de las medidas se explica en
> [`INFORME_TECNICO.md`](INFORME_TECNICO.md).

**Contenido**

1. [Requisitos e instalación](#1-requisitos-e-instalación)
2. [Puesta en marcha rápida](#2-puesta-en-marcha-rápida)
3. [Manual de la interfaz gráfica](#3-manual-de-la-interfaz-gráfica)
4. [Línea de comandos y script de verificación](#4-línea-de-comandos-y-script-de-verificación)
5. [Control desde LabVIEW](#5-control-desde-labview)
6. [Uso como librería de Python](#6-uso-como-librería-de-python)
7. [Arquitectura del código](#7-arquitectura-del-código)
8. [Referencia de clases](#8-referencia-de-clases)
9. [Detalles de implementación](#9-detalles-de-implementación)
10. [Referencia de comandos del PM6306](#10-referencia-de-comandos-del-pm6306)
11. [Cómo extender el proyecto](#11-cómo-extender-el-proyecto)
12. [Solución de problemas](#12-solución-de-problemas)

---

## 1. Requisitos e instalación

| Componente | Requisito |
|---|---|
| Hardware | Fluke PM6306 con interfaz GPIB, adaptador Prologix GPIB‑USB (FTDI FT232, `0403:6001`), DUT en los bornes del medidor |
| Sistema | Linux (probado en Debian). En Windows también funciona: el puerto será `COMx` |
| Python | ≥ 3.10 (se usan anotaciones `X \| None`) con Tkinter |
| Paquetes | `pyserial`, `numpy`, `matplotlib` (`requirements.txt`) |
| Permisos | El usuario debe pertenecer al grupo `dialout` para abrir `/dev/ttyUSB0` |

```bash
cd ~/CNTFUNG
pip install -r requirements.txt
groups | grep dialout || sudo usermod -aG dialout $USER   # cerrar sesión después
```

No hace falta driver adicional: Linux reconoce el FT232 con el módulo `ftdi_sio`
y crea `/dev/ttyUSB0`. El enlace estable es
`/dev/serial/by-id/usb-Prologix_Prologix_GPIB-USB_Controller_PXHI4IDD-if00-port0`.

**Configuración del equipo:** el PM6306 debe estar en la **dirección GPIB 2**,
que es la que se usa por defecto. Si se cambia, use `--addr N` o el campo
*GPIB* de la interfaz.

---

## 2. Puesta en marcha rápida

**Desde VS Code:** abra `CNTFUNG.code-workspace` (o la carpeta), vaya a
*Run and Debug* (Ctrl+Shift+D) y elija una configuración:

| Configuración | Qué hace |
|---|---|
| CNTFUNG: Interfaz gráfica (Tkinter) | Abre la GUI |
| CNTFUNG: Servidor LabVIEW (TCP 5025) | Servidor sin GUI para LabVIEW |
| CNTFUNG: Prueba barrido capacitor 10 nF | Prueba de verificación con el equipo |
| CNTFUNG: Prueba 10 nF (simulador, sin hardware) | Igual, pero con el simulador |
| CNTFUNG: Cliente de prueba LabVIEW | Prueba el servidor como lo haría un VI |
| CNTFUNG: Info del instrumento | Muestra los ajustes y una medida |

**Desde la terminal:**

```bash
python3 -m cntfung            # GUI (equivale a: python3 -m cntfung gui)
python3 -m cntfung info       # ajustes y una medida por consola
python3 -m cntfung server     # servidor LabVIEW
python3 scripts/sweep_capacitor_10nF.py
```

Todos los comandos aceptan `--sim` para trabajar **sin hardware**.

---

## 3. Manual de la interfaz gráfica

![GUI](img/gui_prueba_10nF.png)

La ventana tiene dos columnas de controles a la izquierda y el **área de
gráfico** a la derecha.

### 3.1 Conexión

| Control | Función |
|---|---|
| **Puerto** | Puerto serie del adaptador. Se rellena solo si se detecta un FT232; la lista desplegable muestra todos los puertos |
| **GPIB** | Dirección GPIB del instrumento (0–30, por defecto 2) |
| **Simulador** | Usa un PM6306 virtual con un capacitor de 10 nF (sin hardware) |
| **Conectar / Desconectar** | Abre o cierra la comunicación. Al conectar se muestra el `*IDN?` del equipo; al desconectar el equipo vuelve a control local (`++loc`) |

### 3.2 Ajustes de medida

Al conectar se cargan los ajustes que tenga el equipo. **Aplicar** los envía
en este orden: circuito, nivel y frecuencia. Después muestra los valores que
el equipo aplicó realmente.

| Campo | Rango | Nota |
|---|---|---|
| Frecuencia [Hz] | 50 – 1 000 000 | El equipo redondea: por debajo de ~400 Hz solo hay 50, 60, 100, 120, 200, 300 Hz…; por encima, 2–3 cifras significativas |
| Nivel AC [V] | 0,05 – 2,00 | Tensión rms de la fuente (en vacío) |
| Circuito | PAR / SER | Modelo equivalente paralelo o serie (ver informe, §3.2) |

### 3.3 Lectura

Muestra 8 magnitudes con prefijos de ingeniería (`eng()`):
tensión Vx, corriente Ix, |Z|, fase, capacidad, resistencia, D y Q.
`---` indica una magnitud fuera de rango (el equipo no la entrega).

* **Medir:** una lectura.
* **Continuo:** una lectura cada 1,5 s. Se pausa sola durante los barridos.

### 3.4 Barrido de frecuencia

| Campo | Función |
|---|---|
| Inicio / Fin [Hz] | Extremos del barrido (50 Hz – 1 MHz) |
| Puntos | Número de frecuencias pedidas (2–500) |
| Escala | `log` (recomendada) o `lin` |
| Nivel AC [V] | Nivel que se fija antes de empezar el barrido |
| Graficar | Magnitud del eje Y: `current`, `impedance`, `phase`, `capacitance`… |
| C teórica [nF] | Capacidad para la curva teórica |
| Superponer curva teórica | Dibuja I = 2πf·C·Vx y el ajuste por mínimos cuadrados (solo con `current`) |

Botones:

* **Iniciar barrido / Detener:** lanza el barrido en segundo plano. El gráfico
  y la barra de progreso se actualizan punto a punto. Si el equipo redondea
  dos frecuencias pedidas al mismo valor, el punto repetido se omite, así que
  puede haber menos puntos de los pedidos.
* **Prueba capacitor 10 nF:** caso de prueba asignado. Fija 50 Hz – 1 MHz,
  31 puntos log, 1 V, `current`, C teórica de 10 nF, y lanza el barrido. Al
  terminar, la barra de estado muestra el resumen
  (`CapacitorFit.summary()`): C ajustada, pendiente, fase media y error máximo.
* **Guardar CSV…:** exporta el último barrido (columnas en §6.3).

Bajo el gráfico está la barra de Matplotlib (zoom, desplazamiento, guardar
imagen).

Cada punto tarda unos 3 s, así que la prueba de 10 nF dura **1,5–2 min**.
Al terminar el equipo queda en la última frecuencia (1 MHz); los *Ajustes de
medida* se actualizan solos.

### 3.5 Servidor LabVIEW

La casilla **Servidor LabVIEW (TCP 5025)** abre el servidor mientras la GUI
está abierta, solo en este computador (`127.0.0.1`): el servidor no pide
contraseña y acepta `RAW`, así que abrirlo a la red dejaría a cualquiera de la
red manejar el equipo. Para usarlo desde otro computador, arranque
`python3 -m cntfung server --host 0.0.0.0` sabiendo eso. LabVIEW y la GUI pueden
usar el equipo a la vez: cada operación del medidor (una medida, un cambio de
frecuencia con su espera y su lectura) se hace entera antes que la del otro
(ver §9.4). Un barrido de LabVIEW y una medida de la GUI pueden alternarse
entre puntos, pero nunca a mitad de uno.

---

## 4. Línea de comandos y script de verificación

### 4.1 `python3 -m cntfung` (`cntfung/__main__.py`)

```
python3 -m cntfung [gui|server|info] [--port P] [--addr N] [--sim]
                   [--host H] [--tcp-port T]
```

| Opción | Por defecto | Descripción |
|---|---|---|
| `--port` | autodetección | Puerto serie del Prologix |
| `--addr` | 2 | Dirección GPIB |
| `--sim` | no | Simulador |
| `--host` | 127.0.0.1 | Interfaz en la que escucha el servidor; `0.0.0.0` la abre a toda la red, sin contraseña |
| `--tcp-port` | 5025 | Puerto TCP del servidor |

### 4.2 `scripts/sweep_capacitor_10nF.py`

```
python3 scripts/sweep_capacitor_10nF.py [--sim] [--points 31] [--level 1.0]
                                        [--port P] [--addr N]
```

1. Guarda la frecuencia y el nivel actuales del equipo.
2. Barre 50 Hz – 1 MHz (log) y muestra una tabla en pantalla.
3. Analiza el resultado (`fit_capacitor`) e imprime el veredicto.
4. Guarda `data/barrido_10nF_<fecha>.csv` y `.png`.
5. **Restaura** la frecuencia y el nivel originales, aunque haya un error
   (`finally`).
6. Código de salida: `0` si la verificación es correcta y `1` si falla. Sirve
   para automatizar pruebas.

---

## 5. Control desde LabVIEW

Resumen. El detalle está en [`../labview/LEEME_LabVIEW.md`](../labview/LEEME_LabVIEW.md).

1. Arranque `python3 -m cntfung server` (o active la casilla en la GUI).
2. En LabVIEW: **TCP Open Connection** (`127.0.0.1`, 5025) → **TCP Write**
   del comando con `\n` → **TCP Read** en modo **CRLF** → interpretar el texto.
3. Comandos principales: `IDN?`, `FREQ <Hz>`, `LEVEL <V>`, `MODE PAR|SER`,
   `READ <magnitud>`, `MEAS?`, `MEAS? <Hz>`, `SWEEP <f1> <f2> <n> [LOG|LIN]`
   (envía cada fila en cuanto mide el punto y luego `END`), `RAW` / `RAW?`
   (comandos nativos), `QUIT`. Los errores llegan como `ERR <mensaje>`; si un
   `SWEEP` falla a mitad, la línea `ERR` sustituye a `END`. Todo es ASCII: los
   mensajes llegan sin tildes.

---

## 6. Uso como librería de Python

### 6.1 Ejemplo básico

```python
from cntfung import open_meter

meter = open_meter()                  # PM6306 real, puerto autodetectado
# meter = open_meter(simulate=True)   # sin hardware
print(meter.identity)                 # 'FLUKE,PM6306,0,V1.6/0000'

meter.set_mode("PAR")
meter.set_level(1.0)                  # devuelve el nivel aplicado
f = meter.set_frequency(1234)         # devuelve 1200.0 (redondeo del equipo)

i = meter.read("current")             # una magnitud (float, NaN si fuera de rango)
m = meter.measure()                   # todas -> Measurement
m = meter.measure_at(10_000)          # cambia la frecuencia, espera y mide
print(m.capacitance, m.current, m.phase)
meter.close()                         # devuelve el equipo a control local
```

### 6.2 Barrido y análisis

```python
from cntfung import open_meter, FrequencySweep
from cntfung.analysis import fit_capacitor

meter = open_meter()
sweep = FrequencySweep(meter, start=50, stop=1e6, points=31, scale="log", level=1.0)
result = sweep.run(callback=lambda i, m: print(i, m.frequency, m.current))
result.save_csv("data/mi_barrido.csv")

fit = fit_capacitor(result, c_nominal=10e-9)
print(fit.summary(), fit.passed())
f, i = result.column("frequency"), result.column("current")   # numpy arrays
```

`FrequencySweep.iter_run()` es un generador: entrega cada `Measurement` en
cuanto se mide. Así se usa en la GUI y en el servidor. Desde otro hilo,
`sweep.stop()` lo detiene después del punto en curso.

### 6.3 Estructura de datos `Measurement`

| Campo | Unidad | Origen (comando) |
|---|---|---|
| `frequency` | Hz | `FREQ?` (valor aplicado realmente) |
| `level` | V | `AC_LEVEL?` (programado) |
| `voltage` | V | `VOLTAGE?` (en bornes del DUT) |
| `current` | A | `CURR?` |
| `impedance` | Ω | `IMP?` |
| `phase` | ° | `PHASE?` |
| `capacitance` | F | `CAP?` |
| `resistance` | Ω | `RES?` |
| `dissipation` | n/a | `DISS?` |
| `quality` | n/a | `Q?` |
| `timestamp` | s (época Unix) | reloj del PC |

Es el mismo orden que las columnas del CSV y de la respuesta `MEAS?` del
servidor (`Measurement.header()` / `.row()`).

---

## 7. Arquitectura del código

### 7.1 Capas

```
┌─────────────────────────────────────────────────────────────────────────┐
│ Presentación    gui.py (CNTFUNGApp)   labview_server.py   scripts/*.py  │
│                 __main__.py (CLI)     (LabVIEWServer)                   │
├─────────────────────────────────────────────────────────────────────────┤
│ Aplicación      sweep.py (FrequencySweep, SweepResult)                  │
│                 analysis.py (fit_capacitor, theoretical_current)        │
├─────────────────────────────────────────────────────────────────────────┤
│ Driver          pm6306.py (PM6306, Measurement)                         │
│                 conoce los comandos y las peculiaridades del equipo     │
├─────────────────────────────────────────────────────────────────────────┤
│ Transporte      transport.py: Transport (ABC) ◄── PrologixGPIB          │
│                                               ◄── SimulatedPM6306       │
└─────────────────────────────────────────────────────────────────────────┘
```

Cada capa solo usa la de abajo. El driver no sabe si habla con un Prologix o
con el simulador, porque ambos implementan la misma interfaz `Transport`
(**polimorfismo**). La GUI y el servidor no envían comandos del PM6306: llaman
a métodos del driver (**encapsulamiento**).

### 7.2 Diagrama de clases

```
          «abstract»
          Transport ─────────────────────────────── write(), query(), close(), clear()
           ▲      ▲
           │      │
 PrologixGPIB    SimulatedPM6306
  (pyserial)      (modelo C‖Rp + R0)
           ▲
           │ 1  usa
         PM6306 ──────crea────► Measurement (dataclass)
           ▲  ▲
           │  └──────────────── CommandInterpreter ◄── LabVIEWServer(ThreadingTCPServer)
           │                                              └─ _Handler(StreamRequestHandler)
     FrequencySweep ──produce──► SweepResult ──► fit_capacitor() ──► CapacitorFit
           ▲
           │
     CNTFUNGApp(tk.Tk) ── compone ── ConnectionFrame, SettingsFrame,
                                     ReadoutFrame, SweepFrame, PlotFrame
                                     (todas ttk.Frame/LabelFrame)

     CapacitorSweepTest (script) ── usa ── FrequencySweep, fit_capacitor
     LabVIEWStyleClient (script) ── socket TCP ──► LabVIEWServer
```

Conceptos de POO aplicados:

| Concepto | Dónde |
|---|---|
| Abstracción / clase abstracta | `Transport(ABC)` con métodos `@abstractmethod` |
| Herencia y polimorfismo | `PrologixGPIB` y `SimulatedPM6306` son intercambiables; `LabVIEWServer` hereda de `ThreadingTCPServer`; los paneles heredan de `ttk.LabelFrame` |
| Encapsulamiento | Detalles internos con `_` (`_busy_until`, `_wait_ready`, `_REPLY`, `_stop_evt`) |
| Composición | `CNTFUNGApp` compone 5 paneles; `PM6306` contiene un `Transport` |
| Propiedades | `PM6306.frequency`, `.level`, `.mode` (lectura) frente a `set_*` (escritura validada) |
| Dataclasses | `Measurement`, `SweepResult`, `CapacitorFit` |
| Gestor de contexto | `Transport` implementa `__enter__/__exit__` (`with PrologixGPIB() as t:`) |
| Despacho dinámico | `CommandInterpreter.execute` resuelve `cmd_<COMANDO>` con `getattr` |

### 7.3 Archivos

```
CNTFUNG/
├── cntfung/                 paquete Python
│   ├── __init__.py          API pública + open_meter()
│   ├── __main__.py          CLI: python -m cntfung
│   ├── transport.py         Transport, PrologixGPIB
│   ├── simulator.py         SimulatedPM6306
│   ├── pm6306.py            PM6306, Measurement, InstrumentError
│   ├── sweep.py             FrequencySweep, SweepResult
│   ├── analysis.py          theoretical_current, fit_capacitor, CapacitorFit
│   ├── gui.py               interfaz Tkinter
│   └── labview_server.py    servidor TCP
├── scripts/
│   ├── sweep_capacitor_10nF.py   prueba de verificación
│   └── labview_client_test.py    cliente TCP de prueba
├── labview/LEEME_LabVIEW.md      guía para LabVIEW
├── docs/                    este manual, informe técnico, figuras y datos de referencia
├── data/                    salida de los barridos (ignorada por git)
├── .vscode/                 configuraciones de ejecución
└── requirements.txt, README.md, CNTFUNG.code-workspace
```

---

## 8. Referencia de clases

### 8.1 `transport.py`

**`Transport` (ABC):** interfaz mínima de cualquier canal.
* `write(cmd)`: envía un comando sin esperar respuesta.
* `query(cmd) -> str`: envía y devuelve una línea, sin espacios ni fin de
  línea (`""` si no hubo respuesta).
* `clear()`: reinicia los búferes. Opcional; por defecto no hace nada.
* `close()`.

**`PrologixGPIB(port=None, gpib_address=2, read_timeout_ms=1000, settle_s=0.03)`**
* `find_port()` *(estático)*: busca un FTDI `0403:6001`, con prioridad al que
  se anuncia como «Prologix». Lanza `TransportError` si no lo hay.
* `available_ports()` *(estático)*: lista de puertos serie.
* `_configure()`: envía `++savecfg 0`, `++mode 1` (controlador),
  `++addr N`, `++auto 0`, `++eoi 1`, `++eos 2` (LF) y
  `++read_tmo_ms`.
* `write()`: escapa `CR LF ESC +` con `ESC` (requisito del Prologix para los
  datos) y añade `\n`.
* `read()`: envía `++read eoi` y lee una línea.
* `query()`: vacía el búfer de entrada, escribe y lee.
* `clear()`: `++clr` (*Selected Device Clear*).
* `close()`: `++loc` (devuelve el panel frontal) y cierra el puerto.
* Todos los métodos públicos usan un `threading.RLock`.

### 8.2 `simulator.py`

**`SimulatedPM6306(capacitance=10e-9, r_parallel=13.8e6, source_resistance=100, noise=1e-4)`**
* Responde a los mismos comandos que el equipo real, con el formato
  `"<etiqueta> <valor>"`.
* Modelo: $Z = (1/R_p + j\omega C)^{-1}$, con la fuente con $R_0$ y ruido
  gaussiano relativo.
* Frecuencias: redondea a 2 cifras por encima de 1 kHz. Marca ESR = 32 con
  comandos desconocidos o fuera de rango.
* No simula la espera de 1 s tras `FREQ` ni las frecuencias discretas: sirve
  para probar la lógica, no los tiempos.

### 8.3 `pm6306.py`

**`PM6306(transport, retries=5)`**: al construirse hace Device Clear,
`*IDN?` (valida que contenga «PM630») y limpia ESR.

| Miembro | Descripción |
|---|---|
| `identity` | Cadena `*IDN?` |
| `FREQ_MIN/MAX`, `LEVEL_MIN/MAX`, `MODES` | Límites de validación |
| `QUERIES` | Mapa de magnitud a consulta GPIB |
| `FREQ_BUSY_S = 1.2` | Tiempo de bloqueo tras `FREQ` |
| `idn()` | `*IDN?` |
| `clear_errors() -> int` | Lee (y así borra) `*ESR?` |
| `check_errors(ctx)` | Lanza `InstrumentError` si ESR tiene el bit 5 (comando) o el 4 (ejecución) |
| `write(cmd)` | Espera si está ocupado, envía y comprueba errores |
| `raw_query(cmd, retries=None) -> str` | Consulta con reintentos (§9.2) |
| `frequency` / `set_frequency(hz) -> float` | Lee / fija y devuelve la frecuencia aplicada (§9.3) |
| `level` / `set_level(v) -> float` | Nivel AC |
| `mode` / `set_mode("PAR"\|"SER")` | Circuito equivalente |
| `settings() -> dict` | Frecuencia, nivel, modo, parámetro, disparo, promediado, rango |
| `read(magnitud) -> float` | Una magnitud; `NaN` si está fuera de rango |
| `measure(magnitudes=None) -> Measurement` | Todas (o las indicadas) en la frecuencia actual |
| `measure_at(hz, magnitudes=None)` | `set_frequency`, descarta una lectura y llama a `measure` |
| `close()` | Cierra el transporte |

**`InstrumentError`**: el equipo rechazó un comando o no respondió.

### 8.4 `sweep.py`

**`FrequencySweep(meter, start, stop, points, scale="log", level=None, quantities=None)`**
* `frequencies()`: vector de frecuencias pedidas (log o lin, extremos exactos).
* `iter_run()`: generador. Fija el nivel (si se indicó), recorre las
  frecuencias, omite duplicados por redondeo y comprueba `stop()` antes de
  cada punto.
* `run(callback=None) -> SweepResult`.
* `stop()` / `stopped`: detención segura entre hilos (`threading.Event`).

**`SweepResult`**: `measurements`, `column(nombre) -> np.ndarray`,
`save_csv(ruta)` y `len()`.

### 8.5 `analysis.py`

* `theoretical_current(f, V, C)`: $2\pi f C V$.
* `fit_capacitor(result, c_nominal=10e-9) -> CapacitorFit`: mínimos
  cuadrados, pendiente log‑log, fase media y error máximo (informe §3.4–3.6).
  Ignora puntos con `NaN`.
* `CapacitorFit`: `c_fit`, `c_nominal`, `slope`, `phase_mean`,
  `max_rel_err`, `passed(tolerance=0.10)` y `summary()`.

### 8.6 `labview_server.py`

* `CommandInterpreter(meter)`: `execute_iter(línea)` genera las líneas de
  respuesta en cuanto existen (en `SWEEP`, una por punto); `execute(línea) ->
  list[str]` las junta. Convierte el comando en el nombre de un método (`MEAS?`
  → `cmd_MEAS_Q`, `*IDN?` → `cmd_IDN_Q`) y lo llama dentro de un `Lock`.
  Cualquier excepción se devuelve como `ERR …` y el servidor sigue funcionando.
  Todas las líneas pasan por `to_ascii()`, que quita las tildes.
* `LabVIEWServer(meter, host="127.0.0.1", port=5025)`: `ThreadingTCPServer`
  con un hilo por cliente. Avisa en el registro si escucha fuera de este
  computador. `start_background()` lo ejecuta en un hilo
  *daemon*; para pararlo, `shutdown()` y `server_close()`.

### 8.7 `gui.py`

| Clase | Responsabilidad |
|---|---|
| `CNTFUNGApp(tk.Tk)` | Ventana, estado compartido (`meter`, `result`, `sweeping`, `server`), cola de eventos, `run_job()` |
| `ConnectionFrame` | Crea `PrologixGPIB` o `SimulatedPM6306` y `PM6306` |
| `SettingsFrame` | Frecuencia, nivel y circuito (`apply`, `load`) |
| `ReadoutFrame` | 8 magnitudes, medición puntual o continua |
| `SweepFrame` | Parámetros, hilo de barrido, `capacitor_test()`, CSV |
| `PlotFrame` | Figura Matplotlib embebida (`FigureCanvasTkAgg`), `redraw()` |
| `eng(valor, unidad)` | Formato con prefijos SI (n, µ, m, k, M, G) |

---

## 9. Detalles de implementación

### 9.1 Secuencia de una medida a una frecuencia

```
measure_at(1000)
 ├─ set_frequency(1000)
 │   ├─ _wait_ready()                    (respeta una espera anterior)
 │   ├─ write  "FREQ 1000"
 │   ├─ _busy_until = ahora + 1.2 s
 │   ├─ clear_errors() → *ESR?           (espera 1.2 s antes de preguntar)
 │   │      bit 4 → InstrumentError;  bit 5 → frecuencia ajustada (solo log)
 │   └─ FREQ? → "FREQ 1.0E3" → 1000.0    (frecuencia real)
 ├─ read("impedance")                    (lectura descartada)
 └─ measure()
     ├─ FREQ?, AC_LEVEL?
     └─ VOLTAGE?, CURR?, IMP?, PHASE?, CAP?, RES?, DISS?, Q?
            cada una: "<tag> <valor>" → regex _REPLY → float
            respuesta en blanco ×2 → NaN (fuera de rango)
```

Cada consulta GPIB es: `vaciar búfer` → `CMD\n` → `++read eoi\n` → leer
hasta `\n`. Por la pausa de `settle_s = 30 ms` tras cada escritura y el tiempo
de respuesta del equipo, cada consulta cuesta unos 0,1 s.

### 9.2 Consultas robustas (`PM6306.raw_query`)

El PM6306 contesta una **línea en blanco** cuando está ocupado o cuando la
magnitud está fuera de rango. En ese caso:

1. Espera de forma creciente: 0,5 s, 1,0 s, 1,5 s…
2. En el tercer intento hace un Device Clear (`++clr`) por si se perdió la
   sincronización.
3. Lee `*ESR?` para borrar el error de comando que generó la consulta
   rechazada. Si no se borra, el siguiente `write()` lo atribuiría a otro
   comando.
4. Tras `retries` intentos lanza `InstrumentError`. Para magnitudes medidas,
   `read()` usa 2 intentos y devuelve `NaN`.

### 9.3 Frecuencias admitidas

`set_frequency` envía la frecuencia en Hz enteros, sin notación científica,
para no generar un `+` que el Prologix tendría que escapar. Si el equipo marca
ESR = 32 pero no un error de ejecución, la frecuencia se ajustó al valor más
cercano permitido. Se registra con `logging.info` y se devuelve el valor real.
`FrequencySweep.iter_run` omite un punto si su frecuencia real coincide con la
del anterior.

### 9.4 Concurrencia

| Recurso | Protección |
|---|---|
| Puerto serie | `PrologixGPIB._lock` (`RLock`): una transacción `write + ++read + readline` es atómica |
| Operaciones del medidor | `PM6306.lock` (`RLock`): cada método público (`measure`, `measure_at`, `set_frequency`, `raw_query`…) se ejecuta entero; la GUI y el servidor no se mezclan a mitad de una medida |
| Secuencia de comandos del servidor | `CommandInterpreter._lock`: un comando de un cliente (por ejemplo un `SWEEP` completo) se ejecuta entero antes que el de otro cliente de LabVIEW. No bloquea a la GUI, que puede medir entre dos puntos del barrido |
| GUI | Tkinter **no** es seguro entre hilos. Todo acceso al equipo se hace en hilos de trabajo (`run_job`, `SweepFrame._worker`), que solo publican en `CNTFUNGApp.events` (`queue.Queue`). `_poll_events()` vacía la cola cada 100 ms en el hilo de Tk y actualiza los widgets |
| Detención del barrido | `threading.Event` en `FrequencySweep` |

```
 Hilo Tk (GUI)                     Hilo de trabajo
 ─────────────                     ───────────────
 botón ─► run_job(func, on_result) ─► func(meter) ─► events.put(("result", …))
 after(100) ◄─ _poll_events() ◄────────────────────── events (Queue)
         └─► on_result(valor) / on_point / on_done / messagebox de error
```

### 9.5 Formato de respuestas

Expresión regular `^\s*([A-Za-z_]+)\s+(\S+)\s*$`: etiqueta y valor. Ejemplos
reales: `C 9.8317E-9`, `I .111E-3`, `p -89.9`, `FREQ 1.2E3`, `MODE PAR`.
`float()` admite `.111E-3`. Si el valor no es numérico, se devuelve `NaN`.

---

## 10. Referencia de comandos del PM6306

Comandos determinados experimentalmente (firmware V1.6). **No es SCPI.**

| Comando | Tipo | Respuesta / efecto |
|---|---|---|
| `*IDN?` | consulta | `FLUKE,PM6306,0,V1.6/0000` |
| `*ESR?` | consulta | Registro de eventos (se borra al leerlo). 32 = error de comando, 16 = error de ejecución, 4 = error de consulta |
| `*STB?` | consulta | Byte de estado |
| `FREQ <Hz>` / `FREQ?` | ajuste | 50 Hz – 1 MHz. Respuesta `FREQ 1.2E3`. **Equipo ocupado ~1 s** |
| `AC_LEVEL <V>` / `AC_LEVEL?` | ajuste | 0,05–2 V. Respuesta `AC_LEVEL 2.00`. También responde `VOLT?` y `V?` |
| `MODE PAR\|SER` / `MODE?` | ajuste | `MODE PAR` |
| `PARAM <p>` / `PARAM?` | ajuste | Parámetro mostrado en pantalla (`AUTO`, `CUR`…). No afecta a las consultas |
| `CAP?` | medida | `C 9.8317E-9` [F] |
| `RES?` | medida | `R 13.787E6` [Ω] |
| `IMP?` | medida | `Z 17.986E3` [Ω] |
| `PHASE?` | medida | `p -89.9` [°] |
| `DISS?` | medida | `D .001` |
| `Q?` | medida | `Q 771` |
| `CURR?` | medida | `I .111E-3` [A] |
| `VOLTAGE?` | medida | `V 2.000` [V] en el DUT |
| `TRIGGER?` | consulta | `CONTIN` |
| `AVERAGE?` | consulta | `AVERAGE 0` |
| `RANGE_HOLD?` | consulta | `RNG_HOLD OFF` |
| `DC_BIAS?` / `BIAS_VOLT?` | consulta | `DC_BIAS INT` / `BIAS_VOLT 9.3` |

El equipo acepta formas abreviadas o largas: `CAP?` y `CAPACITANCE?`,
`RES?` y `RESISTANCE?`, `IMP?` y `IMPEDANCE?`, `CURR?` y `CURRENT?`. No se
probaron `TRIGGER`, `AVERAGE`, `RANGE_HOLD` ni `DC_BIAS` en escritura
(`AVERAGE 4` devolvió error de ejecución). Use `RAW` / `RAW?` del servidor o
`PM6306.write` / `raw_query` para experimentar.

---

## 11. Cómo extender el proyecto

**Añadir una magnitud medida** (por ejemplo, una inductancia si se encuentra
su comando):
1. `pm6306.py`: añadir `"inductance": "IND?"` a `PM6306.QUERIES` y el campo
   `inductance: float = math.nan` a `Measurement`.
2. `gui.py`: añadir `"inductance": ("Inductancia", "H")` a `LABELS`. La
   lectura y el selector del gráfico la incluyen solos.
3. `simulator.py`: añadir la respuesta a la tabla de `_answer`.

El CSV y la respuesta `MEAS?` del servidor la incluyen automáticamente.

**Añadir un comando al servidor LabVIEW:** crear en `CommandInterpreter` un
método `cmd_NOMBRE(self, arg)` (o `cmd_NOMBRE_Q` para `NOMBRE?`) que devuelva
una cadena o una lista de cadenas. No hay que registrarlo en ningún sitio.

**Otro medio de comunicación** (por ejemplo VISA/NI‑488.2 o un adaptador
GPIB‑Ethernet): crear una subclase de `Transport` con `write`, `query` y
`close`, y pasarla a `PM6306(mi_transporte)`. El resto del código no cambia.

**Otro análisis** (inductor, resistencia, red RC): añadir funciones en
`analysis.py` con la misma estructura que `fit_capacitor` y usarlas desde un
script o desde `PlotFrame.redraw`.

---

## 12. Solución de problemas

| Síntoma | Causa probable | Solución |
|---|---|---|
| `No se encontró ningún FT232/Prologix conectado` | Cable USB desconectado | `lsusb \| grep 0403:6001`; indicar `--port` |
| `Permission denied: '/dev/ttyUSB0'` | Usuario fuera de `dialout` | `sudo usermod -aG dialout $USER` y volver a iniciar sesión |
| `could not open port … busy` | Otra instancia (GUI, servidor, script) tiene el puerto | Cerrar la otra instancia: solo un proceso puede abrir el puerto serie. Para usar a la vez GUI y LabVIEW, active el servidor desde la GUI |
| `El instrumento no responde a *IDN?` | Equipo apagado, dirección GPIB distinta o cable GPIB suelto | Comprobar la dirección en el panel del PM6306; `--addr` |
| `Sin respuesta a 'XXX?'` en ajustes | Bus desincronizado | Desconectar y volver a conectar (se hace un Device Clear); apagar y encender el equipo si persiste |
| Columnas `resistance` y `quality` en `NaN` | Fuera de rango físico (D ≈ 0 → Rp, Q → ∞) | Es normal en un capacitor de bajas pérdidas; ver informe §3.2 |
| Menos puntos de los pedidos | Frecuencias redondeadas al mismo valor | Normal por debajo de ~400 Hz |
| La corriente se aplana por encima de ~150 kHz | Resistencia interna de 100 Ω de la fuente | Física, no es un error (informe §3.3) |
| La GUI no responde al cerrar durante un barrido | Se espera al punto en curso (≤ 3 s) | Esperar |
| En LabVIEW, *TCP Read* devuelve timeout en `SWEEP` | Cada punto tarda unos 3 s | Timeout ≥ 10 s por línea |
