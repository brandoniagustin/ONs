"""Guarda el cierre diario de las obligaciones negociables del Tablero de Renta Fija de BYMA.

Fuente: https://www.iamc.com.ar/ (Resumen Diario de Mercado de BYMA). La página trae un bloque
JSON con todas las ONs que operan: datos de emisión, flujo de fondos, precio, TIR, duration, etc.
Escribe data/ons.json (último cierre) y data/historia.json (TIR y precio diarios por ON).
"""
import json, re, sys, os, datetime as dt
import requests

URL = "https://www.iamc.com.ar/"
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(RAIZ, "data")
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36",
      "Accept-Language": "es-AR,es;q=0.9"}

# campos de cada ON que usa la página (el resto se descarta para que el archivo pese menos)
CAMPOS = ["tk", "seg", "em", "de", "sec", "ley", "me", "mp", "isin", "mto", "fe", "fv", "est", "idx", "mg", "fc", "pc",
          "cup", "cy", "ai", "vr", "fam", "pam", "pxa", "px", "par", "vt", "ytm", "dm", "cx", "wal", "adtvu", "vol", "vn",
          "plz", "fx", "fxr", "pxd", "dytm", "amo", "ren", "adtve"]
CAMPOS_ESP = ["tk", "base", "esp", "pxa", "px", "ytm", "dm", "par", "vol", "vn", "fx", "fxr"]


def bajar():
    r = requests.get(URL, headers=UA, timeout=60)
    r.raise_for_status()
    html = r.text
    for m in re.finditer(r"<script[^>]*>(.*?)</script>", html, re.S):
        t = m.group(1).strip()
        if t.startswith('{"on"'):
            return json.loads(t)
    raise RuntimeError("No encontré el bloque de datos en iamc.com.ar")


def cargar(nombre, defecto):
    p = os.path.join(DATA, nombre)
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    return defecto


def guardar(nombre, obj):
    with open(os.path.join(DATA, nombre), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def main():
    os.makedirs(DATA, exist_ok=True)
    j = bajar()
    on = j["on"]
    rows = [{k: r.get(k) for k in CAMPOS} for r in on["rows"]]
    esp = [{k: e.get(k) for k in CAMPOS_ESP} for e in on.get("esp", [])]
    ref = [{"tk": r["tk"], "ley": r.get("ley"), "ytm": r.get("ytm"), "dm": r.get("dm"), "px": r.get("px")}
           for r in j.get("tp", {}).get("rows", []) if r.get("seg") == "sob"]
    salida = {"fecha": on["fecha"], "fecha_liq": on.get("fecha_liq"), "fx": on.get("fx"), "embi": on.get("embi"),
              "rows": rows, "esp": esp, "hist": on.get("hist"), "histi": on.get("histi"), "ref": ref,
              "generado": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")}
    guardar("ons.json", salida)

    # historia propia: TIR y precio de cada ON en cada cierre (se acumula día a día)
    h = cargar("historia.json", {"fechas": [], "ons": {}})
    f = on["fecha"]
    if f not in h["fechas"]:
        h["fechas"].append(f)
        h["fechas"].sort()
    for r in rows:
        if r.get("ytm") is None:
            continue
        h["ons"].setdefault(r["tk"], {})[f] = [r["ytm"], r["px"]]
    guardar("historia.json", h)
    print(f"ONs: {len(rows)} al {f} ({sum(1 for r in rows if r['seg']=='hd')} en dólares)")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("Error:", e)
        sys.exit(1)
