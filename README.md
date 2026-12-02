# Codemaniacs · HackCIS 2026 · Reto Millennium

"Del volante a la cuota": predecir qué contratos y qué cuotas llegarán a 7+ días de atraso, usando historial de pagos y telemetría GPS, con un motivo y una acción de cobranza por alerta.

Desde el cambio de regla del 30 nov hay **dos entregables**:

| | Archivo | Qué es | Datos |
|---|---|---|---|
| 1 | `predicciones_contrato.csv` | Probabilidad por contrato (492 filas) | Solo hasta el 1 nov (reproducible) |
| 2 | `predicciones_cuota.csv` | Probabilidad por cuota (702 filas). Atrasada = 7+ días o impaga al 30 nov. Se mide con Recall@20%. No incluye contratos en mora al corte. | Pagos al 1 nov + GPS hasta el 8 nov |

Cierre: **miércoles 2 de diciembre, 4:00 p.m. (Lima)**.

## Datos (confidenciales, nunca al repo)

El repo es público. Los datos se descargan desde hackcis.lat/mi-inscripcion y van **solo** en `data/` de tu copia local:

```
data/
  millennium-cuotas-y-pagos-1nov.xlsx
  plantilla_predicciones.csv
  plantilla_predicciones_cuota.csv
  gps/            <- lo llena gps/descargar.py (JSON crudo por unidad)
  gps_diario.csv  <- lo genera gps/senales.py
```

`.gitignore` ya excluye `data/`, `.env` y cualquier `.xlsx`/`.csv`. Antes de cada commit revisa `git status`: si aparece un archivo de datos, no lo subas.

API key del GPS: copia `.env.example` a `.env` y pon la key ahí. Nunca en el código ni en el chat.

## Cómo correrlo

```bash
pip install -r requirements.txt

# 1. GPS (una sola vez; el límite de la API es compartido)
python gps/descargar.py --muestra                               # ver la estructura de la respuesta
python gps/descargar.py --desde 2026-08-31 --hasta 2026-11-01   # solo si aún no tienen la historia
python gps/descargar.py --desde 2026-11-02 --hasta 2026-11-08   # semana nueva, con el token nuevo en .env
python gps/senales.py                                           # -> data/gps_diario.csv

# 2. Modelo: valida (Recall@20% con cortes falsos) y genera los CSV en salidas/
python modelo/pipeline.py                  # ambos entregables
python modelo/pipeline.py --entregable 1   # reproduce solo el 1 (GPS cortado al 1 nov)
python modelo/pipeline.py --sin-gps        # modelo base solo pagos, para comparar

python modelo/test_pipeline.py             # prueba con datos sintéticos
```

Salidas (ignoradas por git, se suben en la web): `salidas/predicciones_contrato.csv`, `salidas/predicciones_cuota.csv` y `salidas/alertas_cuota.csv` (top 20% con motivo y acción, para el copiloto).

Sin `data/gps_diario.csv` el modelo corre solo con pagos. Si `gps/senales.py` no reconoce los campos de la API, ajusta las listas `CAMPOS_*` al inicio del archivo según lo que muestre `--muestra`. Revisa también la zona horaria: se asume que las horas de la API vienen en UTC.

**Corte temporal:** las variables de pagos usan solo pagos hechos hasta la fecha de corte, y las de GPS solo días anteriores al vencimiento de cada cuota (y al 1 nov en el entregable 1). `test_pipeline.py` lo comprueba.

## Demo con datos sintéticos

```bash
python app/demo/simular.py   # 498 contratos falsos -> corre el pipeline con y sin GPS -> app/demo/web/datos.json
```

Panel de análisis (solo datos sintéticos): https://codemaniacs-millennium-demo.vercel.app (código en `app/demo/web/`). Sus cifras no son resultados reales.

## Roles y carpetas

| Rol | Carpeta | Qué hace |
|---|---|---|
| 1. Modelo y pagos | `modelo/` | Variables de pagos, modelo de riesgo y el CSV de entrega (`codigo_cliente`, `fecha_corte`, `probabilidad`, 492 filas). |
| 2. GPS y señales | `gps/` | Descarga la telemetría **una sola vez** a `data/` (límite 240 req/min compartido por todo el equipo) y arma señales por contrato. |
| 3. Copiloto y entrega | `app/` | App con agente IA de cobranza, video (≤1 min) y slides (≤7). |

## Flujo de ramas

1. Una rama por rol: `modelo`, `gps`, `app`.
2. `git checkout main && git pull`, luego `git checkout -b <tu-rama>`.
3. Commits pequeños; abre un PR a `main` cuando algo funcione. Otro miembro lo revisa y lo mergea.
4. Cada uno toca solo su carpeta para evitar conflictos.

Plan completo: https://claude.ai/artifact/UoRr1U7JFnSdzQPM8z6Z84
