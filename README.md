# Codemaniacs · HackCIS 2026 · Reto Millennium

"Del volante a la cuota": predecir qué contratos llegarán a 7+ días de atraso en las próximas 2 semanas, usando historial de pagos y telemetría GPS, con una razón y una acción de cobranza por contrato.

Cierre: **miércoles 2 de diciembre, 4:00 p.m. (Lima)**.

## Datos (confidenciales, nunca al repo)

El repo es público. Los datos se descargan desde hackcis.lat/mi-inscripcion y van **solo** en `data/` de tu copia local:

```
data/
  millennium-cuotas-y-pagos-1nov.xlsx
  plantilla_predicciones.csv
```

`.gitignore` ya excluye `data/`, `.env` y cualquier `.xlsx`/`.csv`. Antes de cada commit revisa `git status`: si aparece un archivo de datos, no lo subas.

API key del GPS: copia `.env.example` a `.env` y pon la key ahí. Nunca en el código ni en el chat.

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
