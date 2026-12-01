"""Modelo de alerta temprana Millennium: los dos entregables.

  Entregable 1 -> salidas/predicciones_contrato.csv  (por contrato, solo datos hasta el 1 nov)
  Entregable 2 -> salidas/predicciones_cuota.csv     (por cuota, GPS hasta el 8 nov)
  Extra       -> salidas/alertas_cuota.csv          (top 20%: motivo y acción para cobranzas)

Uso:
  python modelo/pipeline.py                 # valida y genera los dos entregables
  python modelo/pipeline.py --entregable 1  # reproduce solo el entregable 1
  python modelo/pipeline.py --sin-gps       # solo historial de pagos (modelo base)

Corte temporal: toda variable se calcula con información <= fecha de corte (pagos) y
< vencimiento de la cuota (GPS). La validación usa cortes falsos de septiembre-octubre.
"""
import argparse
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier

RAIZ = Path(__file__).resolve().parents[1]
DATA = RAIZ / "data"
SALIDAS = RAIZ / "salidas"
EXCEL = DATA / "millennium-cuotas-y-pagos-1nov.xlsx"
PLANTILLA_CONTRATO = DATA / "plantilla_predicciones.csv"
PLANTILLA_CUOTA = DATA / "plantilla_predicciones_cuota.csv"
GPS_DIARIO = DATA / "gps_diario.csv"

CORTE = pd.Timestamp("2026-11-01")
FIN_DATOS = CORTE  # los pagos del Excel llegan hasta aquí
GPS_EXTRA = pd.Timedelta(days=7)  # entregable 2: GPS hasta el 8 nov
DIA = pd.Timedelta(days=1)
COLS = ["codigo_cliente", "codigo_unidad", "n_cuota", "fecha_esperada", "n_pagos",
        "fecha_primer_pago", "fecha_completada", "_d1", "_d2", "comentario"]


# ---------- datos ----------

def cargar_cuotas(path=None):
    df = pd.read_excel(path or EXCEL, sheet_name=0, usecols=range(10), header=0)
    df.columns = COLS
    df = df.drop(columns=["_d1", "_d2"]).dropna(subset=["codigo_cliente"])
    for c in ["fecha_esperada", "fecha_primer_pago", "fecha_completada"]:
        df[c] = pd.to_datetime(df[c], errors="coerce")  # «Sin pagos al 1 nov» -> NaT
    df["comentario"] = df["comentario"].fillna("").astype(str)
    # ponytail: el comentario es el estado al 1 nov; en cortes falsos anteriores filtra un poco de futuro.
    # Solo afecta la validación, no la predicción del 1 nov.
    df["refinanciada"] = df["comentario"].str.startswith("Refinanciada")
    df["fraccionada"] = df["comentario"].str.startswith("Fraccionada")
    return df.sort_values(["codigo_cliente", "fecha_esperada"]).reset_index(drop=True)


def cargar_gps(path=None):
    path = Path(path or GPS_DIARIO)
    if not path.exists():
        return None
    g = pd.read_csv(path, parse_dates=["fecha"])
    return {u: d.set_index("fecha").sort_index() for u, d in g.groupby("codigo_unidad")}


# ---------- variables ----------

def vars_pagos(cuotas, C):
    """Variables por cliente con lo que se sabía al corte C (pagos hechos <= C)."""
    q = cuotas.copy()
    q["completada_al"] = q["fecha_completada"].where(q["fecha_completada"] <= C)
    q["primer_pago_al"] = q["fecha_primer_pago"].where(q["fecha_primer_pago"] <= C)
    h = q[q["fecha_esperada"] <= C].copy()
    # atraso observado: real si ya se completó; si no, días que lleva abierta (cota inferior)
    fin = h["completada_al"].fillna(C)
    h["atraso"] = (fin - h["fecha_esperada"]).dt.days
    h.loc[h["refinanciada"] & h["completada_al"].isna(), "atraso"] = np.nan  # no es impaga
    h["abierta"] = h["completada_al"].isna() & ~h["refinanciada"]
    h["dias_1er_pago"] = (h["primer_pago_al"] - h["fecha_esperada"]).dt.days

    def por_cliente(x):
        a = x["atraso"].dropna()
        u4 = a.tail(4)
        return pd.Series({
            "n_hist": len(x),
            "n_cuota_actual": x["n_cuota"].max(),
            "atraso_ult": a.iloc[-1] if len(a) else np.nan,
            "atraso_medio_4": u4.mean(),
            "atraso_max_4": u4.max(),
            "atraso_medio": a.mean(),
            "tendencia_atraso": a.tail(2).mean() - a.iloc[:-2].mean() if len(a) > 2 else np.nan,
            "frac_tarde_1": (a >= 1).mean() if len(a) else np.nan,
            "frac_tarde_3": (a >= 3).mean() if len(a) else np.nan,
            "frac_tarde_7": (a >= 7).mean() if len(a) else np.nan,
            "dias_1er_pago_4": x["dias_1er_pago"].tail(4).mean(),
            "cuotas_abiertas": x["abierta"].sum(),
            "pagos_parciales": (x["abierta"] & x["primer_pago_al"].notna()).sum(),
            "fraccionadas": x["fraccionada"].sum(),
            "refinanciadas": x["refinanciada"].sum(),
            # regla del 30 nov: en mora = alguna cuota vencida hace 7+ días sin completar
            "en_mora": bool(((x["fecha_esperada"] <= C - 7 * DIA) & x["completada_al"].isna()).any()),
        })

    f = h.groupby("codigo_cliente").apply(por_cliente, include_groups=False)
    fut = q[q["fecha_esperada"] > C]
    f["adelantos"] = fut[fut["primer_pago_al"].notna()].groupby("codigo_cliente").size()
    f["adelantos"] = f["adelantos"].fillna(0)
    return f


def vars_gps(gps, unidad, T):
    """Uso del vehículo en los 7 días previos a T vs. sus 4 semanas anteriores. Sin señal = vacío."""
    nan = dict.fromkeys(GPS_VARS, np.nan)
    if gps is None or unidad not in gps:
        return nan
    d = gps[unidad]
    d = d[d.index <= T]
    if d.empty:
        return nan
    u7 = d[d.index > T - 7 * DIA]
    base = d[(d.index > T - 35 * DIA) & (d.index <= T - 7 * DIA)]
    act7 = (u7["km"] > 5).mean() if len(u7) else np.nan
    actb = (base["km"] > 5).mean() if len(base) else np.nan
    km7, kmb = u7["km"].mean(), base["km"].mean()
    return {
        "dias_senal_7": len(u7),
        "dias_sin_senal": (T - d.index.max()).days,
        "km_dia_7": km7,
        "km_dia_base": kmb,
        "ratio_km": km7 / kmb if kmb and kmb > 0 else np.nan,
        "frac_activo_7": act7,
        "delta_activo": act7 - actb,
        "horas_dia_7": u7["horas_activas"].mean(),
        "ratio_horas": u7["horas_activas"].mean() / base["horas_activas"].mean()
        if len(base) and base["horas_activas"].mean() > 0 else np.nan,
        "frac_noche_7": u7["km_noche"].sum() / u7["km"].sum() if u7["km"].sum() > 0 else np.nan,
        "excesos_7": u7["excesos"].sum() if len(u7) else np.nan,
    }


GPS_VARS = ["dias_senal_7", "dias_sin_senal", "km_dia_7", "km_dia_base", "ratio_km", "frac_activo_7",
            "delta_activo", "horas_dia_7", "ratio_horas", "frac_noche_7", "excesos_7"]


# ---------- filas y objetivos ----------

def filas_cuota(cuotas, gps, C, gps_hasta):
    """Una fila por cada una de las 2 cuotas que vencen en (C, C+14]. Objetivo: 7+ días o impaga."""
    fp = vars_pagos(cuotas, C)
    prox = cuotas[(cuotas["fecha_esperada"] > C) & (cuotas["fecha_esperada"] <= C + 14 * DIA)].copy()
    prox["orden"] = prox.groupby("codigo_cliente").cumcount() + 1
    prox = prox[prox["orden"] <= 2]
    filas = []
    for r in prox.itertuples():
        T = min(r.fecha_esperada - DIA, gps_hasta)  # GPS solo antes del vencimiento
        x = {"codigo_cliente": r.codigo_cliente, "n_cuota": r.n_cuota, "fecha_esperada": r.fecha_esperada,
             "corte": C, "orden": r.orden, "dias_al_venc": (r.fecha_esperada - C).days,
             "dia_semana": r.fecha_esperada.dayofweek,
             "pagada_al_corte": float(pd.notna(r.fecha_completada) and r.fecha_completada <= C),
             "pago_parcial_al_corte": float(pd.notna(r.fecha_primer_pago) and r.fecha_primer_pago <= C),
             **vars_gps(gps, r.codigo_unidad, T)}
        # objetivo (solo se usa para entrenar/validar)
        atraso = (r.fecha_completada - r.fecha_esperada).days if pd.notna(r.fecha_completada) else np.inf
        x["y"] = 0.0 if r.refinanciada else float(atraso >= 7)
        x["y_visible"] = r.fecha_esperada + 7 * DIA  # cuándo se conoce el objetivo
        filas.append(x)
    df = pd.DataFrame(filas)
    return df.join(fp, on="codigo_cliente") if len(df) else df


def filas_contrato(cuotas, gps, C):
    """Una fila por contrato. Objetivo: alguna cuota llega a 7+ días de atraso dentro de (C, C+14]."""
    fp = vars_pagos(cuotas, C)
    unidad = cuotas.groupby("codigo_cliente")["codigo_unidad"].first()
    q = cuotas[~cuotas["refinanciada"]]
    llega = q["fecha_esperada"] + 7 * DIA
    atrasada = q["fecha_completada"].isna() | ((q["fecha_completada"] - q["fecha_esperada"]).dt.days >= 7)
    pos = q[(llega > C) & (llega <= C + 14 * DIA) & atrasada]["codigo_cliente"].unique()
    df = fp.copy()
    df["corte"] = C
    g = pd.DataFrame([vars_gps(gps, unidad[c], C) for c in df.index], index=df.index)
    df = df.join(g)
    df["y"] = df.index.isin(pos).astype(float)
    df["y_visible"] = C + 14 * DIA
    return df.reset_index()


# ---------- modelo ----------

def columnas(df, con_gps):
    excluir = {"codigo_cliente", "n_cuota", "fecha_esperada", "corte", "y", "y_visible", "en_mora"}
    return [c for c in df.columns if c not in excluir and (con_gps or c not in GPS_VARS)]


def entrenar(df, cols):
    m = HistGradientBoostingClassifier(max_iter=250, learning_rate=0.05, max_depth=3,
                                       min_samples_leaf=25, l2_regularization=1.0, random_state=0)
    return m.fit(df[cols].astype(float), df["y"])


def recall_top(y, p, frac=0.2):
    k = int(np.ceil(frac * len(y)))
    top = np.argsort(-np.asarray(p))[:k]
    return np.asarray(y)[top].sum() / max(np.asarray(y).sum(), 1)


def validar(filas, cortes_test, filtro=None):
    """Backtest: para cada corte, entrena solo con objetivos ya visibles en esa fecha."""
    res = []
    for C in cortes_test:
        tr = filas[filas["y_visible"] <= C]
        te = filas[filas["corte"] == C]
        if filtro is not None:
            te = te[filtro(te)]
        if tr["y"].nunique() < 2 or te["y"].sum() == 0:
            continue
        fila = {"corte": C.date(), "n": len(te), "atrasos": int(te["y"].sum())}
        for nombre, con_gps in [("solo_pagos", False), ("pagos_gps", True)]:
            cols = columnas(filas, con_gps)
            fila[nombre] = round(recall_top(te["y"], entrenar(tr, cols).predict_proba(te[cols].astype(float))[:, 1]), 3)
        res.append(fila)
    return pd.DataFrame(res)


# ---------- motivos y acciones para cobranzas ----------

def motivo_accion(r):
    m = []
    if r.get("dias_sin_senal", 0) >= 3:
        m.append(f"GPS sin señal hace {int(r['dias_sin_senal'])} días")
    if pd.notna(r.get("ratio_km")) and r["ratio_km"] < 0.7:
        m.append(f"usa el vehículo {int(round((1 - r['ratio_km']) * 100))}% menos que en su mes previo")
    if pd.notna(r.get("delta_activo")) and r["delta_activo"] <= -0.25:
        m.append("trabajó menos días esta semana")
    if pd.notna(r.get("tendencia_atraso")) and r["tendencia_atraso"] >= 2:
        m.append(f"paga cada vez más tarde (+{int(r['tendencia_atraso'])} días en las últimas cuotas)")
    if r.get("pagos_parciales", 0) > 0 or r.get("fraccionadas", 0) > 0:
        m.append("tiene cuotas fraccionadas o pagos parciales")
    if pd.notna(r.get("frac_tarde_3")) and r["frac_tarde_3"] >= 0.3:
        m.append(f"pagó tarde {int(round(r['frac_tarde_3'] * 100))}% de sus cuotas")
    if not m:
        m.append("patrón de pago similar al de clientes que luego se atrasaron")

    texto = "; ".join(m[:3])
    if "sin señal" in texto:
        accion = "Verificar el GPS y contactar al conductor; no asumir que dejó de trabajar."
    elif "vehículo" in texto or "menos días" in texto:
        accion = "Llamada de apoyo antes del vencimiento: preguntar por el vehículo y el trabajo, ofrecer reprogramar."
    elif "fraccionadas" in texto:
        accion = "Proponer un plan de pago formal antes del vencimiento."
    else:
        accion = "Recordatorio 2 días antes del vencimiento y compromiso de pago."
    return texto[0].upper() + texto[1:], accion


# ---------- principal ----------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entregable", choices=["1", "2", "ambos"], default="ambos")
    ap.add_argument("--sin-gps", action="store_true")
    a = ap.parse_args()

    cuotas = cargar_cuotas()
    gps = None if a.sin_gps else cargar_gps()
    print(f"{cuotas['codigo_cliente'].nunique()} contratos, {len(cuotas)} cuotas, GPS: {'sí' if gps else 'no'}")
    SALIDAS.mkdir(exist_ok=True)
    con_gps = gps is not None
    # cortes falsos semanales (domingos) con al menos 2 semanas de historia
    cortes = list(pd.date_range("2026-09-13", CORTE - 7 * DIA, freq="7D"))

    if a.entregable in ("1", "ambos"):
        hist = pd.concat([filas_contrato(cuotas, gps, C) for C in cortes], ignore_index=True)
        hist = hist[hist["y_visible"] <= FIN_DATOS]
        print("\nEntregable 1 - Recall@20% por contrato (backtest):")
        print(validar(hist, sorted(hist["corte"].unique())[-3:]).to_string(index=False))
        cols = columnas(hist, con_gps)
        nov = filas_contrato(cuotas, gps, CORTE)  # GPS cortado en el 1 nov
        nov["probabilidad"] = entrenar(hist, cols).predict_proba(nov[cols].astype(float))[:, 1]
        plantilla = pd.read_csv(PLANTILLA_CONTRATO, encoding="utf-8-sig")
        out = plantilla.drop(columns="probabilidad").merge(
            nov[["codigo_cliente", "probabilidad"]], on="codigo_cliente", how="left")
        assert out["probabilidad"].notna().all(), "faltan contratos de la plantilla"
        out.to_csv(SALIDAS / "predicciones_contrato.csv", index=False)
        print(f"-> salidas/predicciones_contrato.csv ({len(out)} filas)")

    if a.entregable in ("2", "ambos"):
        hist = pd.concat([filas_cuota(cuotas, gps, C, C + GPS_EXTRA) for C in cortes], ignore_index=True)
        hist = hist[hist["y_visible"] <= FIN_DATOS]
        print("\nEntregable 2 - Recall@20% por cuota, solo clientes al día (backtest):")
        print(validar(hist, sorted(hist["corte"].unique())[-3:], filtro=lambda d: ~d["en_mora"].astype(bool)).to_string(index=False))
        cols = columnas(hist, con_gps)
        nov = filas_cuota(cuotas, gps, CORTE, CORTE + GPS_EXTRA)
        nov["probabilidad"] = entrenar(hist, cols).predict_proba(nov[cols].astype(float))[:, 1]
        plantilla = pd.read_csv(PLANTILLA_CUOTA, encoding="utf-8-sig")
        out = plantilla.drop(columns="probabilidad").merge(
            nov[["codigo_cliente", "n_cuota", "probabilidad"]], on=["codigo_cliente", "n_cuota"], how="left")
        assert out["probabilidad"].notna().all(), "faltan cuotas de la plantilla"
        out.to_csv(SALIDAS / "predicciones_cuota.csv", index=False)
        print(f"-> salidas/predicciones_cuota.csv ({len(out)} filas)")

        # alertas: top 20% con motivo y acción, para el copiloto de cobranzas
        top = nov.merge(out[["codigo_cliente", "n_cuota"]], on=["codigo_cliente", "n_cuota"])
        top = top.nlargest(int(np.ceil(0.2 * len(top))), "probabilidad")
        top[["motivo", "accion"]] = top.apply(lambda r: pd.Series(motivo_accion(r)), axis=1)
        top[["codigo_cliente", "n_cuota", "fecha_esperada", "probabilidad", "motivo", "accion"]].to_csv(
            SALIDAS / "alertas_cuota.csv", index=False)
        print(f"-> salidas/alertas_cuota.csv ({len(top)} alertas)")


if __name__ == "__main__":
    main()
