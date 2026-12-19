# Control del PM6306 desde LabVIEW

LabVIEW **no** habla directamente con el instrumento. Python hace de puente
(driver probado con el Prologix y el PM6306) y expone un servidor **TCP en el
puerto 5025** con un protocolo de texto muy simple. Así LabVIEW solo necesita
las funciones nativas *TCP Open / Write / Read / Close*. No hace falta VISA,
ni el driver del Prologix, ni la GUI de Python.

## 1. Arrancar el servidor (sin GUI)

```bash
cd ~/CNTFUNG
python3 -m cntfung server                   # escucha en 127.0.0.1:5025 (solo este PC)
python3 -m cntfung server --tcp-port 6000   # otro puerto
python3 -m cntfung server --sim             # sin hardware (simulador)
```

Para usarlo desde otro computador: `--host 0.0.0.0`. El servidor no pide
contraseña y acepta `RAW`, así que cualquiera de la red podría manejar el equipo.

En VS Code: *Run and Debug* → **CNTFUNG: Servidor LabVIEW (TCP 5025)**.
También se puede activar desde la GUI con la casilla *Servidor LabVIEW*.

## 2. Protocolo

Cada comando es una línea ASCII terminada en `\n` (LF). Cada respuesta es una
línea terminada en `\n`. Los errores empiezan por `ERR`.

| Comando                     | Respuesta                                  |
|-----------------------------|--------------------------------------------|
| `IDN?`                      | `FLUKE,PM6306,0,V1.6/0000`                 |
| `FREQ 10000`                | `OK 10000` (frecuencia realmente aplicada) |
| `FREQ?`                     | `10000`                                    |
| `LEVEL 1.0` / `LEVEL?`      | `OK 1` / `1`                               |
| `MODE PAR` / `MODE?`        | `OK` / `PAR` (circuito paralelo/serie)     |
| `READ current`              | `0.000616` (A)                             |
| `MEAS?`                     | una fila CSV con todas las magnitudes      |
| `MEAS? 1000`                | fija 1 kHz, espera y devuelve la fila CSV  |
| `HEADER?`                   | nombres de las columnas del CSV            |
| `SWEEP 50 1e6 31 LOG`       | 31 filas CSV, cada una al medir su punto, y después `END` (o `ERR …` si falla) |
| `RAW FREQ 500`              | `OK` (comando nativo del PM6306)           |
| `RAW? CAP?`                 | `C 9.8317E-9` (consulta nativa)            |
| `QUIT`                      | cierra la conexión                         |

`READ` admite: `voltage`, `current`, `impedance`, `phase`, `capacitance`,
`resistance`, `dissipation`, `quality`.

Columnas del CSV (`HEADER?`):
`frequency,level,voltage,current,impedance,phase,capacitance,resistance,dissipation,quality,timestamp`

Unidades SI: Hz, V, A, Ω, grados, F. Una magnitud fuera de rango se devuelve
como `nan`. Por ejemplo, Rp y Q de un capacitor casi ideal, cuando D ≈ 0.

## 3. VI de ejemplo (diagrama de bloques)

```
TCP Open Connection (address "127.0.0.1", remote port 5025, timeout 5000)
   │
   ├─► TCP Write  ("SWEEP 50 1000000 31 LOG\n")
   │
   ├─► While Loop ───────────────────────────────────────────────┐
   │      TCP Read (mode = CRLF, bytes to read = 512, timeout 60000)
   │      ¿línea == "END"? → Stop                                │
   │      Spreadsheet String To Array (delimitador ",", %f)      │
   │      → columna 0 = frecuencia, columna 3 = corriente        │
   │      → Build Array / XY Graph (escala log en X e Y)         │
   └─────────────────────────────────────────────────────────────┘
   │
   └─► TCP Write ("QUIT\n") → TCP Close Connection
```

Notas:
* El modo **CRLF** de *TCP Read* termina en LF, así que no hace falta enviar CR.
* Tras cada cambio de frecuencia el PM6306 necesita unos 1,2 s, por lo que cada
  punto de `SWEEP` o `MEAS? <Hz>` tarda unos 2–3 s. Use timeouts de lectura
  ≥ 10 s por línea.
* Por debajo de ~400 Hz el equipo solo admite frecuencias discretas
  (50, 60, 100, 120, 200, 300 Hz…). Use la frecuencia de la respuesta
  (`OK <Hz>` o la columna 0), no la pedida.
* Solo un cliente opera el equipo a la vez (los demás esperan su turno).

## 4. Probar sin LabVIEW

`python3 scripts/labview_client_test.py` hace exactamente lo mismo que el VI
anterior y sirve para comprobar el servidor.
