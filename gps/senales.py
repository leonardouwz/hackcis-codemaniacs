"""Convierte los JSON crudos de data/gps/ en una tabla diaria por unidad: data/gps_diario.csv.

Columnas: codigo_unidad, fecha, km, horas_activas, reportes, km_noche, excesos.
Un día sin reportes NO aparece en la tabla (sin señal no es cero km); el modelo lo trata como vacío.

Uso: python gps/senales.py
Si la API devuelve otros nombres de campo, ajusta las listas CAMPOS_* (python gps/descargar.py --muestra los muestra).
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd

RAIZ = Path(__file__).resolve().parents[1]
ENTRADA = RAIZ / "data" / "gps"
SALIDA = RAIZ / "data" / "gps_diario.csv"

CAMPOS_TIEMPO = ["timestamp", "dt_tracker", "fixtime", "devicetime", "gps_time", "datetime", "time", "date", "fecha"]
CAMPOS_VELOCIDAD = ["speed", "velocidad"]
CAMPOS_ODOMETRO = ["io16"]  # metros
CAMPOS_DISTANCIA = ["distance"]  # km por tramo; no usar totaldistance
TZ = "America/Lima"
VEL_MOVIMIENTO = 3  # km/h: debajo de esto la unidad está detenida (no usamos ignition)
VEL_EXCESO = 90
HUECO_MAX = pd.Timedelta(minutes=10)  # un hueco mayor es falta de señal, no tiempo activo


def registros(obj):
    """Devuelve la lista de puntos del JSON, esté donde esté (la lista más larga)."""
    if isinstance(obj, list):
        return obj
    mejor = []
    for v in obj.values() if isinstance(obj, dict) else []:
        cand = registros(v) if isinstance(v, (dict, list)) else []
        if len(cand) > len(mejor):
            mejor = cand
    return mejor


def columna(df, opciones):
    cols = {c.lower().split(".")[-1]: c for c in df.columns}
    for o in opciones:
        if o in cols:
            return cols[o]
    return None


def a_tiempo(s):
    if pd.api.types.is_numeric_dtype(s):
        unidad = "ms" if s.dropna().median() > 1e11 else "s"
        t = pd.to_datetime(s, unit=unidad, utc=True)
    else:
        t = pd.to_datetime(s, utc=True, errors="coerce", format="mixed")
    return t.dt.tz_convert(TZ).dt.tz_localize(None)


def puntos(path):
    df = pd.json_normalize(registros(json.loads(path.read_text(encoding="utf-8"))))
    if df.empty:
        return df
    ct, cv = columna(df, CAMPOS_TIEMPO), columna(df, CAMPOS_VELOCIDAD)
    if ct is None or cv is None:
        raise ValueError(f"{path.name}: no encuentro tiempo/velocidad. Columnas: {list(df.columns)[:30]}")
    out = pd.DataFrame({"t": a_tiempo(df[ct]), "vel": pd.to_numeric(df[cv], errors="coerce")})
    co, cd = columna(df, CAMPOS_ODOMETRO), columna(df, CAMPOS_DISTANCIA)
    out["odo_km"] = pd.to_numeric(df[co], errors="coerce") / 1000 if co else np.nan
    out["dist_km"] = pd.to_numeric(df[cd], errors="coerce") if cd else np.nan
    out["codigo_unidad"] = path.name.split("__")[0]
    return out


def diario(p):
    p = p.dropna(subset=["t"]).drop_duplicates(["codigo_unidad", "t"]).sort_values(["codigo_unidad", "t"])
    p["fecha"] = p["t"].dt.normalize()
    gap = p.groupby("codigo_unidad")["t"].diff()
    p["seg_activo"] = np.where((gap <= HUECO_MAX) & (p["vel"] > VEL_MOVIMIENTO), gap.dt.total_seconds(), 0)
    # km: odómetro (máx - mín del día) si existe; si no, suma de distance
    odo = p.groupby(["codigo_unidad", "fecha"])["odo_km"].agg(lambda s: s.max() - s.min())
    dist = p.groupby(["codigo_unidad", "fecha"])["dist_km"].sum(min_count=1)
    km = odo.where(odo.notna() & (odo >= 0) & (odo < 1500), dist)
    noche = p["t"].dt.hour.isin([22, 23, 0, 1, 2, 3, 4])
    p["dist_noche"] = np.where(noche, p["dist_km"].fillna(0), 0)
    p["frac_noche"] = noche & (p["vel"] > VEL_MOVIMIENTO)
    g = p.groupby(["codigo_unidad", "fecha"])
    d = pd.DataFrame({
        "km": km,
        "horas_activas": g["seg_activo"].sum() / 3600,
        "reportes": g.size(),
        "frac_noche": g["frac_noche"].mean(),
        "excesos": g["vel"].apply(lambda s: int((s > VEL_EXCESO).sum())),
    }).reset_index()
    d["km_noche"] = d["km"] * d.pop("frac_noche")
    return d


def main():
    archivos = [f for f in sorted(ENTRADA.glob("*.json")) if not f.name.startswith("_")]
    if not archivos:
        raise SystemExit("No hay JSON en data/gps/. Corre primero gps/descargar.py")
    p = pd.concat([puntos(f) for f in archivos], ignore_index=True)
    d = diario(p)
    d.to_csv(SALIDA, index=False)
    print(f"{len(d)} días-unidad de {d['codigo_unidad'].nunique()} unidades -> {SALIDA}")


if __name__ == "__main__":
    main()
