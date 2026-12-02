"""Corre el pipeline con datos SINTÉTICOS y arma los insumos del panel web (app/demo/web/).

  python app/demo/simular.py            -> app/demo/web/datos.json + app/demo/web/csv/*.csv

Nada aquí toca datos reales: genera 498 contratos falsos con la misma forma que el Excel
de Millennium (cuotas semanales, pagos al 1 nov) y GPS diario hasta el 8 nov. Como los datos
son inventados, también conocemos la "verdad" al 30 nov y podemos medir Recall@20% real.
"""
import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "modelo"))
import pipeline as P  # noqa: E402

WEB = Path(__file__).parent / "web"
FIN_MES = pd.Timestamp("2026-11-30")
GPS_HASTA = P.CORTE + P.GPS_EXTRA  # 8 nov

# arquetipos: (peso, descripción). La señal GPS se adelanta al atraso en "deterioro".
TIPOS = {
    "puntual": 0.52,      # paga a tiempo, usa el auto normal
    "cronico": 0.13,      # siempre algo tarde, a veces 7+
    "deterioro": 0.17,    # baja su uso del auto y ~1 semana después deja de pagar a tiempo
    "gps_caido": 0.06,    # GPS deja de reportar pero sigue pagando (falsa alarma)
    "recupera": 0.12,     # se atrasaba al inicio y ya se ordenó
}


def generar(n=498, seed=7):
    rng = np.random.default_rng(seed)
    cuotas, gps, tipo = [], [], {}
    dias = pd.date_range("2026-08-03", FIN_MES)
    for i in range(n):
        cli, uni = f"CLI{20000 + i}", f"UNI{5000 + i}"
        t = rng.choice(list(TIPOS), p=list(TIPOS.values()))
        tipo[cli] = t
        venc0 = pd.Timestamp("2026-08-31") + pd.Timedelta(days=int(rng.integers(0, 7)))
        n0 = int(rng.integers(5, 60))  # cuota en la que va el contrato
        # deterioro: el shock (cae el uso) entre mediados de oct y el 6 nov
        shock = pd.Timestamp("2026-10-12") + pd.Timedelta(days=int(rng.integers(0, 26)))
        caida_gps = pd.Timestamp("2026-10-20") + pd.Timedelta(days=int(rng.integers(0, 18)))
        km_base = rng.normal(160, 35)
        for k in range(14):  # cuotas 31 ago -> ~7 dic
            due = venc0 + pd.Timedelta(days=7 * k)
            if t == "puntual":
                atraso = rng.choice([-2, -1, 0, 0, 0, 1, 2, 3, 8], p=[.08, .12, .3, .2, .1, .1, .05, .04, .01])
            elif t == "cronico":
                atraso = int(rng.integers(1, 12))
            elif t == "deterioro":
                atraso = int(rng.integers(-1, 3)) if due < shock + pd.Timedelta(days=5) else (
                    int(rng.integers(7, 25)) if rng.random() < 0.8 else int(rng.integers(2, 6)))
            elif t == "gps_caido":
                atraso = int(rng.integers(-1, 3))
            else:  # recupera
                atraso = int(rng.integers(4, 12)) if due < pd.Timestamp("2026-10-05") else int(rng.integers(-1, 4))
            pagado = due + pd.Timedelta(days=int(atraso))
            n_pagos = 2 if (atraso >= 3 and rng.random() < 0.35) else 1
            primero = pagado - pd.Timedelta(days=int(rng.integers(1, 4))) if n_pagos == 2 else pagado
            coment = f"Fraccionada en {n_pagos} pagos" if n_pagos > 1 else ""
            if pagado > FIN_MES:
                pagado = pd.NaT
            cuotas.append(dict(codigo_cliente=cli, codigo_unidad=uni, n_cuota=n0 + k, fecha_esperada=due,
                               n_pagos=n_pagos, fecha_primer_pago=primero, fecha_completada=pagado,
                               comentario=coment))
        for d in dias:
            if d.dayofweek == 6 and rng.random() < 0.6:
                km = 0.0  # descanso dominical
            else:
                km = max(rng.normal(km_base, 30), 0)
            if t == "deterioro" and d >= shock:
                km *= rng.uniform(0.15, 0.5)
            if (t == "gps_caido" and d >= caida_gps) or rng.random() < 0.04:
                continue  # sin señal ese día
            horas = min(km / 22, 14)
            gps.append([uni, d, round(km, 1), round(horas, 2), int(horas * 60),
                        round(km * rng.uniform(0, 0.25), 1), int(rng.poisson(0.3))])
    q = pd.DataFrame(cuotas)
    g = pd.DataFrame(gps, columns=["codigo_unidad", "fecha", "km", "horas_activas", "reportes", "km_noche", "excesos"])
    return q, g, tipo


def a_excel(q, path):
    """Vista del Excel al 1 nov: lo posterior al corte aparece como 'Sin pagos/No completada'."""
    x = q[q["fecha_esperada"] <= P.CORTE + 14 * P.DIA].copy()
    pp = x["fecha_primer_pago"].where(x["fecha_primer_pago"] <= P.CORTE, "Sin pagos al 1 nov")
    fc = x["fecha_completada"].where(x["fecha_completada"] <= P.CORTE, "No completada al 1 nov")
    out = pd.DataFrame({"a": x.codigo_cliente, "b": x.codigo_unidad, "c": x.n_cuota, "d": x.fecha_esperada,
                        "e": x.n_pagos, "f": pp, "g": fc, "h": None, "i": None, "j": x.comentario})
    out.to_excel(path, index=False)


def main():
    q, g, tipo = generar()
    with tempfile.TemporaryDirectory() as t:
        a_excel(q, Path(t) / "x.xlsx")
        g[g["fecha"] <= GPS_HASTA].to_csv(Path(t) / "gps.csv", index=False)
        cuotas = P.cargar_cuotas(Path(t) / "x.xlsx")
        gps = P.cargar_gps(Path(t) / "gps.csv")

    # verdad sintética por cuota: 7+ días o impaga al 30 nov
    verdad = q.assign(y=lambda d: (d.fecha_completada.isna() |
                                  ((d.fecha_completada - d.fecha_esperada).dt.days >= 7)).astype(int))
    verdad = verdad.set_index(["codigo_cliente", "n_cuota"])["y"]

    cortes = list(pd.date_range("2026-09-13", P.CORTE - 7 * P.DIA, freq="7D"))
    hist = pd.concat([P.filas_cuota(cuotas, gps, C, C + P.GPS_EXTRA) for C in cortes], ignore_index=True)
    hist = hist[hist["y_visible"] <= P.FIN_DATOS]
    al_dia = lambda d: ~d["en_mora"].astype(bool)  # noqa: E731
    back = P.validar(hist, sorted(hist["corte"].unique())[-3:], filtro=al_dia)

    nov = P.filas_cuota(cuotas, gps, P.CORTE, GPS_HASTA)
    nov = nov[al_dia(nov)].copy()  # regla del 30 nov: fuera los que ya están en mora
    nov["y"] = [verdad[(c, n)] for c, n in zip(nov.codigo_cliente, nov.n_cuota)]
    nov["tipo"] = nov["codigo_cliente"].map(tipo)
    for nombre, con_gps in [("p_pagos", False), ("p_gps", True)]:
        cols = P.columnas(hist, con_gps)
        nov[nombre] = P.entrenar(hist, cols).predict_proba(nov[cols].astype(float))[:, 1]

    k = int(np.ceil(0.2 * len(nov)))
    for m in ["p_pagos", "p_gps"]:
        nov["top_" + m] = nov[m].rank(ascending=False, method="first") <= k
    top = nov[nov["top_p_gps"]].sort_values("p_gps", ascending=False).copy()
    top[["motivo", "accion"]] = top.apply(lambda r: pd.Series(P.motivo_accion(r)), axis=1)

    # CSVs con el formato de entrega (sintéticos)
    (WEB / "csv").mkdir(parents=True, exist_ok=True)
    nov.assign(probabilidad=nov.p_gps.round(4), fecha_esperada=nov.fecha_esperada.dt.date)[
        ["codigo_cliente", "n_cuota", "fecha_esperada", "probabilidad"]].to_csv(
        WEB / "csv" / "predicciones_cuota_sintetico.csv", index=False)
    top.assign(probabilidad=top.p_gps.round(4), fecha_esperada=top.fecha_esperada.dt.date)[
        ["codigo_cliente", "n_cuota", "fecha_esperada", "probabilidad", "motivo", "accion"]].to_csv(
        WEB / "csv" / "alertas_cuota_sintetico.csv", index=False)

    def rec(m):
        return round(float(nov.loc[nov["top_" + m], "y"].sum() / nov["y"].sum()), 3)

    por_tipo = (nov.groupby("tipo").agg(cuotas=("y", "size"), atrasadas=("y", "sum"),
                                        cap_pagos=("top_p_pagos", lambda s: int((s & nov.loc[s.index, "y"].astype(bool)).sum())),
                                        cap_gps=("top_p_gps", lambda s: int((s & nov.loc[s.index, "y"].astype(bool)).sum())))
                .reset_index())
    motivos = top["motivo"].str.split("; ").explode().str.lower().str.replace(r"\d+", "N", regex=True).value_counts()

    datos = {
        "generado": pd.Timestamp.now(tz="America/Lima").strftime("%Y-%m-%d %H:%M"),
        "n_contratos": int(q.codigo_cliente.nunique()),
        "n_cuotas": int(len(nov)), "n_clientes": int(nov.codigo_cliente.nunique()),
        "k_top": k, "atrasadas": int(nov.y.sum()),
        "recall": {"solo_pagos": rec("p_pagos"), "pagos_gps": rec("p_gps")},
        "backtest": json.loads(back.to_json(orient="records", date_format="iso")),
        "por_tipo": por_tipo.to_dict(orient="records"),
        "motivos": [{"motivo": m, "n": int(n)} for m, n in motivos.items()],
        "cuotas": [{"c": r.codigo_cliente, "n": int(r.n_cuota), "f": r.fecha_esperada.strftime("%d/%m"),
                    "pp": round(r.p_pagos, 4), "pg": round(r.p_gps, 4), "y": int(r.y), "t": r.tipo}
                   for r in nov.itertuples()],
        "alertas": [{"c": r.codigo_cliente, "n": int(r.n_cuota), "f": r.fecha_esperada.strftime("%d/%m"),
                     "p": round(r.p_gps, 3), "m": r.motivo, "a": r.accion, "y": int(r.y), "t": r.tipo}
                    for r in top.itertuples()],
    }
    (WEB / "datos.json").write_text(json.dumps(datos, ensure_ascii=False))
    print(back.to_string(index=False))
    print(f"{len(nov)} cuotas, {nov.y.sum()} atrasadas, Recall@20% nov: {datos['recall']}")
    print(por_tipo.to_string(index=False))
    print(motivos.head(8).to_string())


if __name__ == "__main__":
    main()
