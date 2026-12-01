"""Prueba con datos sintéticos (no usa datos reales): python modelo/test_pipeline.py"""
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import pipeline as P  # noqa: E402


def datos_falsos(d, n=80, seed=0):
    rng = np.random.default_rng(seed)
    filas, gps = [], []
    for i in range(n):
        cli, uni = f"CLI{10000 + i}", f"ABCDEF{1000 + i}"
        malo = rng.random() < 0.3
        venc0 = pd.Timestamp("2026-08-31") + pd.Timedelta(days=int(rng.integers(0, 7)))
        for k in range(11):
            due = venc0 + pd.Timedelta(days=7 * k)
            atraso = int(rng.integers(5, 15)) if malo and k > 4 else int(rng.integers(-1, 3))
            comp = due + pd.Timedelta(days=atraso)
            comp = comp if comp <= P.CORTE else "No completada al 1 nov"
            filas.append([cli, uni, 10 + k, due, 1, comp, comp, None, None, None])
        for day in pd.date_range("2026-08-31", "2026-11-08"):
            if rng.random() < 0.1:
                continue  # día sin señal
            km = rng.normal(40 if (malo and day > pd.Timestamp("2026-10-01")) else 150, 20)
            gps.append([uni, day, max(km, 0), 6.0, 300, 10.0, 0])
    pd.DataFrame(filas, columns=P.COLS).to_excel(d / "x.xlsx", index=False)
    pd.DataFrame(gps, columns=["codigo_unidad", "fecha", "km", "horas_activas", "reportes", "km_noche",
                               "excesos"]).to_csv(d / "gps.csv", index=False)


def main():
    with tempfile.TemporaryDirectory() as t:
        d = Path(t)
        datos_falsos(d)
        cuotas = P.cargar_cuotas(d / "x.xlsx")
        gps = P.cargar_gps(d / "gps.csv")

        # corte temporal: cambiar pagos posteriores al corte no cambia las variables
        C = pd.Timestamp("2026-10-04")
        a = P.vars_pagos(cuotas, C)
        alt = cuotas.copy()
        alt.loc[alt["fecha_completada"] > C, "fecha_completada"] = pd.NaT
        alt.loc[alt["fecha_primer_pago"] > C, "fecha_primer_pago"] = pd.NaT
        pd.testing.assert_frame_equal(a, P.vars_pagos(alt, C))

        # GPS: nada posterior a T entra en las variables
        u = cuotas["codigo_unidad"].iloc[0]
        g2 = {u: gps[u][gps[u].index <= C]}
        assert P.vars_gps(gps, u, C) == P.vars_gps(g2, u, C)
        assert np.isnan(P.vars_gps(gps, "NO_EXISTE", C)["km_dia_7"])  # sin señal = vacío

        # filas y objetivos
        cortes = list(pd.date_range("2026-09-13", "2026-10-25", freq="7D"))
        fc = pd.concat([P.filas_cuota(cuotas, gps, c, c + P.GPS_EXTRA) for c in cortes])
        assert fc.groupby(["codigo_cliente", "corte"]).size().max() <= 2
        assert (fc["dias_al_venc"].between(1, 14)).all()
        fc = fc[fc["y_visible"] <= P.FIN_DATOS]
        v = P.validar(fc, cortes[-3:])
        assert len(v) and (v["pagos_gps"] > 0.5).all(), v  # la señal sintética debe encontrarse

        fk = pd.concat([P.filas_contrato(cuotas, gps, c) for c in cortes])
        assert fk["y"].between(0, 1).all() and fk["y"].sum() > 0

        r = fc.iloc[0].to_dict() | {"ratio_km": 0.3, "dias_sin_senal": 0}
        mot, acc = P.motivo_accion(r)
        assert "menos" in mot and "Llamada" in acc
    print("OK")


if __name__ == "__main__":
    main()
