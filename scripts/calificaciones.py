"""Calificaciones de riesgo de las empresas que emiten ONs, tomadas de los listados públicos de FIX SCR y Moody's Local Argentina.

Escribe data/calificaciones.json con, para cada emisor que aparece en data/ons.json, la calificación de largo plazo de cada
calificadora y la "nota" que usa la página: la más baja de las dos (criterio conservador).
Si alguna calificadora no responde, se conserva lo que había guardado de esa calificadora en la corrida anterior.
"""
import json, os, re, sys, unicodedata, datetime as dt
import requests
from bs4 import BeautifulSoup

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(RAIZ, "data")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8", "Accept-Language": "es-AR,es;q=0.9,en;q=0.8"}

ESCALA = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-",
          "CCC+", "CCC", "CCC-", "CC", "C", "RD", "D", "E"]


def nota(txt):
    """'AA-(arg)' o 'AA-.ar' -> 'AA-'. Devuelve None para escalas que no son de largo plazo (A1+, 1FD, FI3, BV1...)."""
    m = re.match(r"^\s*(AAA|AA|A|BBB|BB|B|CCC|CC|C|RD|D|E)([+-]?)(?=\(|\.|\s|$)", txt or "")
    return (m.group(1) + m.group(2)) if m else None


def grupo(n):
    if not n: return None
    if n == "AAA": return "AAA"
    if n.startswith("AA"): return "AA"
    if n.startswith("BBB"): return "BBB"
    if re.match(r"^A[+-]?$", n): return "A"
    return "BB o menor"


# ---------- nombres: normalización para cruzar el emisor de BYMA con el de cada calificadora
LEGALES = {"sa", "sau", "srl", "sl", "saic", "saai", "sacifia", "saciyf", "sapem", "sgr", "inc", "ltd", "llc", "ex",
           "sucursal", "asociacion", "civil", "cooperativo", "limitado", "limitada"}
VACIAS = {"de", "del", "la", "las", "los", "el", "y", "e"}


def tokens(nombre):
    s = re.sub(r"[\s\u00a0]+", " ", nombre or "")                        # BYMA a veces usa espacios duros (NBSP)
    s = unicodedata.normalize("NFD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\bcia\b\.?", "compania ", s); s = re.sub(r"\bhnos?\b\.?", "hermanos ", s)
    t = [x for x in re.split(r"[^a-z0-9&]+", s) if x]
    out = []
    for x in t:
        if len(x) == 1 or x in LEGALES or x in VACIAS: continue
        if len(x) > 4 and x.endswith("s"): x = x[:-1]          # servicio/servicios, puente/puentes
        out.append(x)
    # "sucursal argentina", "sucursal buenos aires": se van "argentina"/"buenos aires" solo si venían tras "sucursal"
    if "sucursal" in s:
        out = [x for x in out if x not in ("argentina", "bueno", "buenos", "aire", "aires")]
    return out


def siglas(nombre):
    """Siglas entre paréntesis o tras un guion: 'Empresa ... de Salta S.A. (EDESA)' -> {'edesa'}."""
    return {x.lower() for x in re.findall(r"[\(\-]\s*([A-Z]{3,})\s*\)?", nombre or "")}


def cruzar(emisores, lista):
    """emisores: nombres de BYMA. lista: [(nombre calificadora, nota)]. Devuelve {emisor: (nombre calificadora, nota)}."""
    cands = [(n, r, tokens(n), siglas(n)) for n, r in lista]
    res = {}
    for e in emisores:
        te = tokens(e)
        if not te: continue
        exactos = [c for c in cands if c[2] == te]
        if exactos:
            res[e] = exactos[0][:2]; continue
        # contenido: todas las palabras de uno están en el otro; se elige el que menos palabras de más tenga
        se = set(te)
        cont = []
        for n, r, tc, sg in cands:
            sc = set(tc)
            if not sc: continue
            if se <= sc or (sc <= se and len(sc) >= 2) or (len(te) == 1 and te[0] in sg):
                cont.append((len(se ^ sc), n, r))
        if cont:
            cont.sort()
            # si hay empate entre dos empresas distintas no se arriesga
            if len(cont) == 1 or cont[0][0] < cont[1][0]:
                res[e] = (cont[0][1], cont[0][2])
    return res


# ---------- FIX SCR: listado público, filtrado por Argentina y calificación de emisor
def fix():
    out, ultimo = [], ""
    for p in range(1, 40):
        url = ("https://www.fixscr.com/calificaciones?CalificacionesWebSearch%5Bpaises_id%5D=230"
               "&CalificacionesWebSearch%5Btype%5D=1&per-page=70&page=" + str(p))
        r = requests.get(url, headers=UA, timeout=60); r.raise_for_status()
        filas = BeautifulSoup(r.text, "html.parser").select("table tbody tr")
        n = 0
        for tr in filas:
            c = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
            if len(c) < 9: continue
            n += 1
            nombre = c[0] or ultimo; ultimo = nombre
            if re.search(r"retir", c[9] if len(c) > 9 else "", re.I): continue
            nt = nota(c[7])
            if nt: out.append({"nombre": nombre, "nota": nt, "txt": c[7], "fecha": c[1], "persp": c[8]})
        if n < 70: break
    if not out: raise RuntimeError("FIX: no encontré calificaciones")
    return out


# ---------- Moody's Local Argentina: listado público de ratings filtrado por país
def moodys():
    out = []
    for p in range(1, 60):
        r = requests.get("https://moodyslocal.com/es/ratings?pais=ar&page=" + str(p), headers=UA, timeout=60)
        if r.status_code != 200: raise RuntimeError(f"Moody's respondió {r.status_code} ({len(r.text)} bytes)")
        filas = BeautifulSoup(r.text, "html.parser").select("table tbody tr")
        if not filas:
            if p == 1: raise RuntimeError(f"Moody's: la página no trae la tabla ({len(r.text)} bytes, título: {BeautifulSoup(r.text, 'html.parser').title})")
            break
        for tr in filas:
            tds = tr.find_all("td")
            if len(tds) < 6: continue
            a = tds[0].find("a")
            nombre = (a.get_text(" ", strip=True) if a else tds[0].get_text(" ", strip=True))
            tipo = tds[0].get_text(" ", strip=True).replace(nombre, "", 1).strip()
            if not re.search(r"largo plazo", tipo, re.I) or not re.search(r"emisor|deuda|dep[oó]sitos", tipo, re.I): continue
            txt = tds[4].get_text(" ", strip=True)
            nt = nota(txt)
            if nt: out.append({"nombre": nombre, "nota": nt, "txt": txt, "fecha": tds[6].get_text(" ", strip=True) if len(tds) > 6 else "",
                               "persp": tds[5].get_text(" ", strip=True), "tipo": tipo})
        if len(filas) < 25: break
    if not out: raise RuntimeError("Moody's Local: no encontré calificaciones")
    return out


def main():
    os.makedirs(DATA, exist_ok=True)
    with open(os.path.join(DATA, "ons.json"), encoding="utf-8") as f:
        emisores = sorted({r["em"] for r in json.load(f)["rows"] if r.get("em")})
    previo = {}
    p = os.path.join(DATA, "calificaciones.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f: previo = json.load(f)

    fuentes, errores = {}, {}
    for clave, fn in (("fix", fix), ("moodys", moodys)):
        try:
            lista = fn()
            # una entidad puede tener más de una fila (moneda local y extranjera, emisor y deuda): queda la más baja
            peor = {}
            for x in lista:
                if x["nombre"] not in peor or ESCALA.index(x["nota"]) > ESCALA.index(peor[x["nombre"]]["nota"]):
                    peor[x["nombre"]] = x
            fuentes[clave] = {"ok": True, "lista": list(peor.values())}
            print(f"{clave}: {len(peor)} entidades")
        except Exception as e:
            print(f"{clave}: error {e}"); errores[clave] = str(e)[:300]
            base = os.path.join(DATA, "calificaciones_base.json")
            if clave == "moodys" and os.path.exists(base):
                # Moody's no le responde al bot: se usa la foto de su listado (con su fecha a la vista)
                with open(base, encoding="utf-8") as f: b = json.load(f)
                lista = [{"nombre": x["nombre"], "nota": nota(x["txt"]), "txt": x["txt"], "fecha": b["fecha"], "persp": "", "foto": b["fecha"]}
                         for x in b["entidades"] if nota(x["txt"])]
                fuentes[clave] = {"ok": True, "lista": lista}
                print(f"moodys: uso la foto del {b['fecha']} ({len(lista)} entidades)")
            else:
                fuentes[clave] = {"ok": False, "previo": {em: v[clave] for em, v in previo.get("emisores", {}).items() if clave in v}}

    res = {}
    for clave, fu in fuentes.items():
        if fu["ok"]:
            por = {x["nombre"]: x for x in fu["lista"]}
            for em, (nombre, _) in cruzar(emisores, [(x["nombre"], x["nota"]) for x in fu["lista"]]).items():
                x = por[nombre]
                res.setdefault(em, {})[clave] = {"nota": x["nota"], "txt": x["txt"], "persp": x["persp"], "fecha": x["fecha"], "entidad": nombre}
                if x.get("foto"): res[em][clave]["foto"] = x["foto"]
        else:
            for em, v in fu["previo"].items():
                if em in emisores: res.setdefault(em, {})[clave] = v
    # emisores que no califican FIX ni Moody's: la calificación que figura en su último aviso de colocación
    pa = os.path.join(DATA, "calif_avisos.json")
    if os.path.exists(pa):
        with open(pa, encoding="utf-8") as f: av = json.load(f).get("emisores", {})
        faltan = [e for e in emisores if e not in res]
        for em, (nombre, _) in cruzar(faltan, [(n, v["nota"]) for n, v in av.items()]).items():
            res[em] = {"aviso": {**av[nombre], "entidad": nombre}}
    for em, v in res.items():
        notas = [v[k]["nota"] for k in ("fix", "moodys", "aviso") if k in v]
        v["nota"] = max(notas, key=ESCALA.index)
        v["grupo"] = grupo(v["nota"])

    salida = {"generado": dt.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"), "escala": ESCALA, "emisores": res,
              "sin": [e for e in emisores if e not in res], "errores": errores,
              "entidades": {k: len(v["lista"]) for k, v in fuentes.items() if v["ok"]}}
    with open(p, "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Calificaciones: {len(res)} de {len(emisores)} emisores")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        # sin calificaciones la página sigue funcionando: no se corta el bot
        print("Error:", e)
        sys.exit(0)
