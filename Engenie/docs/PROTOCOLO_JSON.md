# Protocolo JSON Python ↔ Engenie (versión 1)

* **Transporte:** el proceso `engenie` lee **una** petición JSON por stdin (o
  `--input archivo`) y escribe **una** respuesta JSON por stdout (o
  `--output archivo`).
* **Progreso:** por stderr, una línea por evento (salvo con `--quiet`):

  ```
  PROGRESS <etapa>\t<hechos>\t<total>
  ```

  Etapas: `Kramers-Kronig`, `biblioteca`, `generación 1`, `generación 2`…
* **Código de salida:** 0 si `status == "ok"`, 1 si hubo error del motor y 2
  si hay un error de argumentos o de archivos.
* **Unidades:** SI (Hz, Ω, F, H, S·sⁿ). Ángulos en grados. Los `NaN`/`Inf`
  se escriben como `null`. Las cadenas van en UTF-8.
* **Cliente de referencia:** `cntfung/circuitsim/engine.py`
  (`EngenieClient`).

## 1. Petición

```json
{
  "protocol": 1,
  "task": "identify",
  "data": { ... },
  "options": { ... },
  "circuit": { ... },
  "geometry": { "area_m2": 7.84e-4, "gap_m": 1.1e-4 },
  "frequency": [ ... ]
}
```

| Clave | Para | Descripción |
|---|---|---|
| `task` | todas | `identify` (por defecto), `fit`, `simulate`, `validate`, `info` |
| `data` | identify, fit, validate | espectro medido (§1.1) |
| `options` | identify, fit, validate | opciones (§1.2) |
| `circuit` | fit, simulate | circuito y valores (§1.3) |
| `geometry` | identify, fit | opcional: área y separación de la celda → εr, σ |
| `frequency` | simulate | frecuencias en Hz (o `fstart`, `fstop`, `points`) |

### 1.1 `data`

Se usa **una** de estas dos formas:

```json
{"name": "hongo E4", "frequency": [50, 60, 100],
 "z_real": [1.2e6, 3.0e6, 2.9e7], "z_imag": [-8.4e6, -7.7e6, -4.3e7],
 "valid": [true, true, true]}
```

```json
{"frequency": [50, 60, 100], "modulus": [1.12e7, 1.13e7, 5.2e7], "phase_deg": [-131, 137, -56.1]}
```

* Las frecuencias se ordenan automáticamente.
* Un punto es **inválido** si Z no es finita, si |Z| ≤ 0, si f ≤ 0 o si
  |fase| > 90.5°, porque un elemento pasivo no puede tener esa fase (pasa con
  la interferencia de red a 50/60 Hz).
* `valid` (opcional) permite invalidar más puntos.

### 1.2 `options`

| Opción | Defecto | Descripción |
|---|---|---|
| `fmin`, `fmax` | 0, ∞ | rango de frecuencias usado (`null` = sin límite) |
| `weighting` | `"modulus"` | residuos `(Zm−Z)/\|Z\|` · `"logpolar"` (ln\|Z\| y fase) · `"unit"` |
| `starts` | 8 | arranques por ajuste (el 1.º desde los valores iniciales) |
| `seed` | 12345 | semilla de los arranques aleatorios (resultados reproducibles) |
| `max_iterations` | 300 | iteraciones de Levenberg–Marquardt |
| `mode` | `"full"` | versión del motor: `"full"` (R, C, L, Q, W) o `"classic"` (solo circuitos RLC: R, L, C; biblioteca y mutaciones propias, y se descartan las expresiones de `library` con Q o W) |
| `criterion` | `"bic"` | `"bic"`, `"aicc"` o `"aic"` |
| `parsimony_delta` | 2 | entre modelos a menos de Δ del mejor, se elige el de menos parámetros |
| `use_library` | true | ajustar la biblioteca de topologías |
| `library` | (15 incluidas) | lista de expresiones propias para la biblioteca |
| `search_depth` | 2 | generaciones de mutación (0 = solo biblioteca) |
| `beam_width` | 4 | modelos que se mutan en cada generación |
| `max_params` | 8 | máximo de parámetros libres por circuito |
| `max_candidates` | 400 | tope de circuitos evaluados |
| `threads` | 0 | hilos (0 = todos los núcleos) |
| `kk_validation` | true | validar con Kramers–Kronig |
| `kk_threshold_pct` | 1.0 | umbral del residuo RMS de KK (%) |
| `exclude_kk_outliers` | true | excluir del ajuste los puntos sospechosos según KK |
| `top` | 15 | número de modelos que se devuelven en `ranking` |
| `guess` | false | (`fit`) recalcular los valores iniciales a partir de los datos |

### 1.3 `circuit`

```json
{"expression": "Rs-p(Cinf,Rp,Q1)",
 "parameters": {"Rs": 300, "Cinf": {"value": 1.4e-11, "fixed": true}, "Q1.Q": 1.8e-10, "Q1.n": 0.6}}
```

Notación: `A-B` es serie y `p(A,B,…)` es paralelo. Elementos: **R**, **C**,
**L**, **Q** (CPE, con parámetros `Qx.Q` y `Qx.n`) y **W** (Warburg). Cada
valor puede ser un número o `{"value": …, "fixed": bool}`.

## 2. Respuesta

Campos comunes:

```json
{"engine": "Engenie", "version": "1.0.0", "protocol": 1, "task": "identify",
 "status": "ok", "elapsed_ms": 512.3}
```

Si hay un error: `"status": "error", "error": "mensaje"`. El motor nunca se
cae con una petición inválida.

### 2.1 `identify`

| Campo | Descripción |
|---|---|
| `points_total` / `points_used` | puntos recibidos / usados en el ajuste |
| `excluded_frequencies` | frecuencias excluidas por violar KK |
| `kk` | validación Kramers–Kronig (§2.3) |
| `evaluated`, `failed` | circuitos ajustados / que fallaron |
| `criterion` | criterio usado |
| `mode` | versión usada (`"full"` o `"classic"`) |
| `log` | bitácora (generaciones, parsimonia) |
| `best` | **modelo elegido** (§2.2) + `interpretation` (§2.4) |
| `best_rank` | su puesto en el ranking |
| `ranking` | los `top` mejores, cada uno con `rank` y `delta` (diferencia de criterio con el 1.º) |

### 2.2 Modelo ajustado (`best`, elementos de `ranking`, respuesta de `fit`)

```json
{
  "expression": "R0-p(C1,R1-W1,Q1)",
  "parameters": {"C1": {"value": 1.411e-11, "stderr": 2.8e-14, "unit": "F", "fixed": false}, "...": {}},
  "success": true, "message": "cambio de costo < ftol",
  "chi2": 4.1e-4, "reduced_chi2": 8.2e-6, "aic": -650.0, "aicc": -648.3, "bic": -637.8,
  "n_points": 28, "n_params": 6, "identifiable": true, "iterations": 7,
  "errors": {"modulus_pct": 0.36, "phase_deg": 0.08, "cp_pct": 0.36, "rp_median_pct": 0.89, "dissipation": 0.0015},
  "warnings": []
}
```

* `stderr`: incertidumbre 1σ, calculada como (JᵀJ)⁻¹·χ²/gl y propagada
  desde el espacio log10.
* `identifiable = false` si algún parámetro está en su límite o tiene una
  incertidumbre mayor al 100 %. La razón aparece en `warnings`.
* `errors`: errores RMS del modelo frente a la medida en las magnitudes del
  PM6306 (modo paralelo).

### 2.3 `kk`

```json
{"valid": true, "n_elements": 15, "mu": 0.83, "rms_pct": 0.86, "max_pct": 5.28,
 "frequency": [...], "residual_real_pct": [...], "residual_imag_pct": [...],
 "suspect_frequencies": [300]}
```

### 2.4 `interpretation`

```json
{"roles": [{"element": "C1", "kind": "capacitor", "role": "Capacidad geométrica (alta frecuencia)", "detail": "..."}],
 "characteristic_frequencies": [{"between": "C1 ‖ Q1", "frequency_hz": 49.9, "meaning": "..."}],
 "material": ["C0 = ε0·A/d (celda vacía) = 63.11 pF", "εr (C1) = C/C0 = 0.2236"],
 "summary": ["Topología: R0-p(C1,R1-W1,Q1)", "..."]}
```

`material` solo aparece si se envió `geometry`.

### 2.5 `simulate`

`{"circuit": {...}, "spectrum": {"frequency", "z_real", "z_imag", "modulus", "phase_deg"}}`

### 2.6 `validate`

`{"kk": {...}}`

### 2.7 `info`

`{"elements": "C, L, Q, R, W", "mutations": [...], "library": [...], "threads": 12, "tasks": [...],
"modes": ["full", "classic"], "classic": {"elements": "C, L, R", "mutations": [...], "library": [...]}}`

## 3. Ejemplos

En [`../examples`](../examples):

* `request_hongo_E4.json` → `response_hongo_E4.json`
* `request_placas_aire.json` → `response_placas_aire.json`, con geometría

```bash
./cmake-build-release/engenie -i examples/request_hongo_E4.json --pretty | less
```
