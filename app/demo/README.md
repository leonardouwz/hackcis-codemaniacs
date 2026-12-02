# Demo con datos sintéticos

`python app/demo/simular.py` genera 498 contratos falsos con la forma del Excel de Millennium, corre `modelo/pipeline.py` (solo pagos y pagos + GPS) y escribe:

- `web/datos.json`: insumo del panel (`web/index.html`).
- `web/csv/*.csv`: CSVs de prueba con el formato de entrega (ignorados por git; el panel también los descarga).

Ningún dato real pasa por aquí: el panel se publica tal cual en Vercel (raíz `app/demo/web`).
