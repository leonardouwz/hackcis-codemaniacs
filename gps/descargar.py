"""Descarga el recorrido GPS de cada unidad desde la API de Millennium Tracker.

Guarda un JSON crudo por unidad y rango en data/gps/. Si el archivo ya existe, no
vuelve a pedirlo: el límite (240 req/min) es compartido por todo el equipo.

Uso:
  python gps/descargar.py --muestra                 # baja 1 unidad e imprime su estructura
  python gps/descargar.py --desde 2026-08-31 --hasta 2026-11-01   # historia (solo si no la tienen)
  python gps/descargar.py --desde 2026-11-02 --hasta 2026-11-08   # semana nueva (token nuevo)

La key va en .env como MILLENNIUM_GPS_API_KEY (nunca en el código).
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

import pandas as pd
import requests

RAIZ = Path(__file__).resolve().parents[1]
DATA = RAIZ / "data"
SALIDA = DATA / "gps"
EXCEL = DATA / "millennium-cuotas-y-pagos-1nov.xlsx"
BASE = "https://millenniumtracker.com/api/integrations/v1/code/"
PAUSA = 0.3  # ~200 req/min, debajo del límite de 240


def leer_key():
    if os.environ.get("MILLENNIUM_GPS_API_KEY"):
        return os.environ["MILLENNIUM_GPS_API_KEY"].strip()
    env = RAIZ / ".env"
    if env.exists():
        for linea in env.read_text(encoding="utf-8").splitlines():
            if linea.startswith("MILLENNIUM_GPS_API_KEY="):
                return linea.split("=", 1)[1].strip()
    sys.exit("Falta MILLENNIUM_GPS_API_KEY en .env (copia .env.example a .env).")


def unidades():
    df = pd.read_excel(EXCEL, sheet_name=0, usecols=[1])
    return sorted(df.iloc[:, 0].dropna().astype(str).unique())


def pedir(code, desde, hasta, key):
    params = {"from": desde, "to": hasta} if desde else {}
    while True:
        r = requests.get(BASE + code, headers={"X-API-Key": key}, params=params, timeout=60)
        if r.status_code == 429:
            time.sleep(int(r.headers.get("Retry-After", 30)))
            continue
        if r.status_code != 200:
            raise RuntimeError(f"{code}: HTTP {r.status_code} {r.text[:300]}")
        return r.json()


def describir(obj, nivel=0, max_nivel=3):
    pad = "  " * nivel
    if isinstance(obj, dict):
        for k, v in list(obj.items())[:40]:
            tipo = type(v).__name__ + (f"[{len(v)}]" if isinstance(v, (list, dict)) else "")
            print(f"{pad}{k}: {tipo}" + ("" if isinstance(v, (list, dict)) else f" = {str(v)[:60]}"))
            if isinstance(v, (list, dict)) and nivel < max_nivel:
                describir(v, nivel + 1, max_nivel)
    elif isinstance(obj, list) and obj:
        print(f"{pad}[0]:")
        describir(obj[0], nivel + 1, max_nivel)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--desde", help="AAAA-MM-DD (parámetro 'from' de la API)")
    ap.add_argument("--hasta", help="AAAA-MM-DD (parámetro 'to' de la API)")
    ap.add_argument("--muestra", action="store_true", help="baja una unidad y muestra su estructura")
    a = ap.parse_args()

    key = leer_key()
    SALIDA.mkdir(parents=True, exist_ok=True)
    codes = unidades()
    if a.muestra:
        crudo = pedir(codes[0], a.desde, a.hasta, key)
        (SALIDA / "_muestra.json").write_text(json.dumps(crudo, ensure_ascii=False), encoding="utf-8")
        describir(crudo)
        return

    sufijo = f"{a.desde or 'todo'}_{a.hasta or 'todo'}"
    fallos = []
    for i, code in enumerate(codes, 1):
        destino = SALIDA / f"{code}__{sufijo}.json"
        if destino.exists():
            continue
        try:
            destino.write_text(json.dumps(pedir(code, a.desde, a.hasta, key), ensure_ascii=False), encoding="utf-8")
        except Exception as e:  # una unidad caída no detiene la descarga
            fallos.append(code)
            print(e)
        if i % 25 == 0:
            print(f"{i}/{len(codes)}")
        time.sleep(PAUSA)
    print(f"Listo. Fallaron {len(fallos)}: {fallos[:10]}")


if __name__ == "__main__":
    main()
