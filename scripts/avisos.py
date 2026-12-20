"""Avisos de pago de las ONs (hechos relevantes publicados en BYMA) con su PDF.

- Lee los hechos relevantes de la última semana que publica BYMA y se queda con los "Aviso de pago de
  Obligaciones Negociables" de las ONs que están en data/ons.json.
- Del título saca el ticker y la fecha de pago ("Aviso de pago de Obligaciones Negociables - YMC1O - CLASE I - 28/12/2026").
- BYMA no deja enlazar sus PDF desde otros sitios, así que el bot los descarga y los publica en data/avisos/.
  BYMA corta si se pide más de un PDF por minuto: se baja de a uno, con pausa, unos pocos por corrida;
  los que faltan quedan pendientes para la próxima.
- Se guardan en data/avisos.json los avisos cuya fecha de pago es de los últimos 20 días en adelante.
- Además, de cada aviso de suscripción / resultado de colocación de ONs se lee la calificación de riesgo
  que figura en el PDF (FIX "AA(arg)", Moody's "AA.ar", etc.) y se guarda por emisor en data/calif_avisos.json.
  Ese PDF no se publica: se lee y se descarta.
"""
import json, os, re, sys, time
from datetime import datetime, timedelta, timezone
import io
import requests

ART = timezone(timedelta(hours=-3))
BYMA = "https://open.bymadata.com.ar/vanoms-be-core/rest/api/bymadata/free/"
UA = {"User-Agent": "Mozilla/5.0"}
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(RAIZ, "data")
CARPETA = os.path.join(DATA, "avisos")
MAX_PDF = int(os.environ.get("MAX_PDF", "2"))     # PDF por corrida
PAUSA = 65                                        # segundos entre descargas
GUARDA_DIAS = 20


def req(metodo, url, **kw):
    try:
        return requests.request(metodo, url, **kw)
    except requests.exceptions.SSLError:
        requests.packages.urllib3.disable_warnings()
        return requests.request(metodo, url, verify=False, **kw)


def tickers():
    """Tickers de las ONs del tablero y, para cada especie en dólares (D/C), la ON en pesos (O) a la que pertenece."""
    with open(os.path.join(DATA, "ons.json"), encoding="utf-8") as f:
        j = json.load(f)
    base = {r["tk"]: r["tk"] for r in j["rows"]}
    for e in j.get("esp", []):
        if e.get("tk") and e.get("base"): base[e["tk"]] = e["base"]
    return base


def hechos():
    r = req("POST", BYMA + "bnown/relevant-facts", json={"filter": True, "page": 1, "pageSize": 500}, timeout=30,
            headers={**UA, "Content-Type": "application/json", "Options": "noticias", "Origin": "https://open.bymadata.com.ar"})
    r.raise_for_status()
    return r.json().get("data", [])


def colocaciones(H):
    """Avisos de suscripción, resultado de colocación y suplementos de ONs: ahí figura la calificación."""
    out = []
    for x in H:
        tit = re.sub(r"\s+", " ", (x.get("referencia") or "")).strip()
        if not x.get("descarga") or not re.search(r"obligaci", tit, re.I): continue
        if not re.search(r"aviso de (suscripci|resultado)|suplemento de (prospecto|precio)", tit, re.I): continue
        if re.search(r"fideicomiso", tit, re.I): continue
        out.append({"id": x["descarga"], "ext": (x.get("tipoArchivo") or "pdf").lower(), "emisor": (x.get("emisor") or "").strip(),
                    "pub": x["fecha"][:10], "titulo": tit})
    return out


ESCALA = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-", "B+", "B", "B-",
          "CCC+", "CCC", "CCC-", "CC", "C", "RD", "D", "E"]
PATRONES = [("FIX u otra (arg)", re.compile(r"\b(AAA|AA|A|BBB|BB|B|CCC|CC|C|D)\s?([+-]?)\s?\(arg\)")),
            ("Moody's Local", re.compile(r"\b(AAA|AA|A|BBB|BB|B|CCC|CC|C)([+-]?)\.ar\b"))]


def calificacion_pdf(contenido):
    """Lee el texto del PDF y devuelve las calificaciones de largo plazo que encuentra (sin repetir)."""
    from pypdf import PdfReader
    txt = " ".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(contenido)).pages[:12])
    txt = re.sub(r"\s+", " ", txt)
    vistas = []
    for fuente, pat in PATRONES:
        for m in pat.finditer(txt):
            nota = m.group(1) + m.group(2)
            if nota in ESCALA:
                t = m.group(0).replace(" ", "")
                if t not in [v["txt"] for v in vistas]: vistas.append({"nota": nota, "txt": t, "fuente": fuente})
    return vistas


def avisos_byma(base, H):
    out = []
    for x in H:
        tit = re.sub(r"\s+", " ", (x.get("referencia") or "")).strip()
        if not re.search(r"aviso de pago", tit, re.I) or not re.search(r"obligaci", tit, re.I) or not x.get("descarga"):
            continue
        partes = [p.strip() for p in tit.split(" - ")]
        tk = next((base[p] for p in partes if p in base), None)
        if not tk:
            continue                                   # ON que no está en el tablero (PyME, otra serie, etc.)
        fp = re.findall(r"(\d{2})/(\d{2})/(\d{4})", tit)
        fpago = f"{fp[-1][2]}-{fp[-1][1]}-{fp[-1][0]}" if fp else None
        pub = datetime.strptime(x["fecha"][:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=ART)
        out.append({"id": x["descarga"], "ext": (x.get("tipoArchivo") or "pdf").lower(), "tk": tk, "fpago": fpago,
                    "pub": pub.isoformat(), "rect": bool(re.search(r"rectificativ", tit, re.I)),
                    "emisor": (x.get("emisor") or "").strip(), "titulo": tit})
    return out


def archivo(a):
    return f"{a['id']}.{a['ext']}"


def descargar(id_):
    return req("GET", BYMA + f"sba/download/{id_}", timeout=(10, 40),
               headers={**UA, "Options": "notices-and-events", "Origin": "https://open.bymadata.com.ar"})


def bajar(avisos):
    os.makedirs(CARPETA, exist_ok=True)
    pend = sorted([a for a in avisos if not os.path.exists(os.path.join(CARPETA, archivo(a)))],
                  key=lambda a: (a["fpago"] or "9999", a["pub"]))          # primero los que pagan antes
    n = 0
    for i, a in enumerate(pend[:MAX_PDF]):
        if i: time.sleep(PAUSA)
        try:
            r = descargar(a["id"])
        except Exception as e:
            print(f"PDF {a['id']} falló: {e}"); break
        if r.status_code != 200 or (a["ext"] == "pdf" and r.content[:5] != b"%PDF-"):
            print(f"PDF {a['id']}: BYMA respondió {r.status_code}; queda para la próxima"); break
        with open(os.path.join(CARPETA, archivo(a)), "wb") as f:
            f.write(r.content)
        n += 1
    return n, len(pend) - n


def calificar(nuevas, cupo):
    """Lee la calificación de los avisos de colocación pendientes (usa lo que queda del cupo de descargas)."""
    ruta = os.path.join(DATA, "calif_avisos.json")
    doc = {"procesados": [], "pendientes": [], "emisores": {}}
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f: doc.update(json.load(f))
    hechos_ids = set(doc["procesados"]) | {p["id"] for p in doc["pendientes"]}
    doc["pendientes"] += [c for c in nuevas if c["id"] not in hechos_ids]
    doc["pendientes"].sort(key=lambda c: c["pub"], reverse=True)          # primero los más nuevos
    hechos_n = 0
    for c in list(doc["pendientes"])[:max(0, cupo)]:
        if hechos_n: time.sleep(PAUSA)
        try:
            r = descargar(c["id"])
        except Exception as e:
            print(f"Colocación {c['id']} falló: {e}"); break
        hechos_n += 1
        if r.status_code != 200:
            print(f"Colocación {c['id']}: BYMA respondió {r.status_code}; queda para la próxima"); break
        try:
            vistas = calificacion_pdf(r.content) if r.content[:5] == b"%PDF-" else []
        except Exception as e:
            print(f"Colocación {c['id']}: no se pudo leer el PDF ({e})"); vistas = []
        doc["pendientes"] = [p for p in doc["pendientes"] if p["id"] != c["id"]]
        doc["procesados"].append(c["id"])
        if vistas and c["emisor"]:
            peor = max(vistas, key=lambda v: ESCALA.index(v["nota"]))
            previo = doc["emisores"].get(c["emisor"])
            if not previo or previo["fecha"] <= c["pub"]:                   # queda el aviso más reciente
                doc["emisores"][c["emisor"]] = {"nota": peor["nota"], "txt": " · ".join(v["txt"] for v in vistas),
                                                "fecha": c["pub"], "titulo": c["titulo"]}
    doc["procesados"] = doc["procesados"][-3000:]
    doc["pendientes"] = doc["pendientes"][:300]
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, separators=(",", ":"))
    print(f"Calificaciones en avisos de colocación: {hechos_n} leídos, {len(doc['pendientes'])} pendientes, {len(doc['emisores'])} emisores")


def main():
    os.makedirs(DATA, exist_ok=True)
    ruta = os.path.join(DATA, "avisos.json")
    previo = []
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f: previo = json.load(f).get("avisos", [])
    todos = {a["id"]: a for a in previo}
    H = []
    try:
        H = hechos()
        for a in avisos_byma(tickers(), H):
            todos[a["id"]] = a
    except Exception as e:
        print(f"BYMA hechos relevantes falló: {e}")
    hoy = datetime.now(ART).date()
    corte = (hoy - timedelta(days=GUARDA_DIAS)).isoformat()
    avisos = sorted([a for a in todos.values() if (a.get("fpago") or a["pub"][:10]) >= corte],
                    key=lambda a: (a.get("fpago") or "", a["pub"]))
    bajados, pendientes = bajar(avisos)
    # los PDF de avisos que ya no se muestran se borran
    vivos = {archivo(a) for a in avisos}
    for f in os.listdir(CARPETA) if os.path.isdir(CARPETA) else []:
        if f not in vivos: os.remove(os.path.join(CARPETA, f))
    for a in avisos:
        a["pdf"] = ("data/avisos/" + archivo(a)) if os.path.exists(os.path.join(CARPETA, archivo(a))) else None
    with open(ruta, "w", encoding="utf-8") as f:
        json.dump({"actualizado": datetime.now(ART).isoformat(timespec="seconds"), "avisos": avisos}, f,
                  ensure_ascii=False, separators=(",", ":"))
    print(f"Avisos de pago: {len(avisos)} ({bajados} PDF nuevos, {pendientes} pendientes)")
    # con lo que queda del cupo de descargas, se leen calificaciones de avisos de colocación
    if bajados: time.sleep(PAUSA)
    try:
        calificar(colocaciones(H), MAX_PDF - bajados)
    except Exception as e:
        print(f"Calificaciones de avisos: error {e}")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("Error:", e)
        sys.exit(0)        # sin avisos la página funciona igual
