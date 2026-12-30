"""Descarga precios y titulares y los guarda en datos.json. Solo datos públicos."""
import datetime as dt, email.utils, json, os, pathlib, urllib.parse, urllib.request, zoneinfo
import xml.etree.ElementTree as ET

RAIZ = pathlib.Path(__file__).parent
MADRID = zoneinfo.ZoneInfo("Europe/Madrid")
CINTA = [("EURUSD=X", "EUR / USD", 5), ("NVDA", "NVIDIA", 2), ("MSFT", "Microsoft", 2),
         ("AAPL", "Apple", 2), ("^GSPC", "S&P 500", 2), ("EEM", "ETF emergentes", 2)]
UMBRAL = 2.0


def baja(url):
    peticion = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(peticion, timeout=30) as r:
        return r.read()


def serie(simbolo, rango):
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(simbolo)}"
           f"?range={rango}&interval=1d")
    r = json.loads(baja(url))["chart"]["result"][0]
    zona = zoneinfo.ZoneInfo(r["meta"]["exchangeTimezoneName"])
    cierres = r["indicators"]["quote"][0]["close"]
    return {str(dt.datetime.fromtimestamp(t, zona).date()): c
            for t, c in zip(r["timestamp"], cierres) if c}


def titulares():
    q = urllib.parse.quote('"S&P 500" OR "mercados emergentes" when:2d')
    raiz = ET.fromstring(baja(f"https://news.google.com/rss/search?q={q}&hl=es&gl=ES&ceid=ES:es"))
    salida = []
    for item in raiz.iter("item"):
        fecha = email.utils.parsedate_to_datetime(item.findtext("pubDate")).astimezone(MADRID)
        fuente = item.findtext("source") or ""
        titulo = item.findtext("title").removesuffix(f" - {fuente}")
        salida.append({"titulo": titulo, "url": item.findtext("link"), "fuente": fuente,
                       "fecha": str(fecha.date())})
    return sorted(salida, key=lambda n: n["fecha"], reverse=True)[:10]


def main():
    fondos = json.loads((RAIZ / "fondos.json").read_text())
    ruta = RAIZ / "datos.json"
    datos = json.loads(ruta.read_text()) if ruta.exists() else {}
    precios = datos.setdefault("precios", {})
    fallos, movimientos, fondos_mal = [], [], 0

    for isin, fondo in fondos.items():
        historia = precios.setdefault(isin, {})
        try:
            nuevos = serie(fondo["yahoo"], "1mo" if historia else "5y")
        except Exception as e:
            fallos.append(f"{fondo['corto']}: {e}")
            fondos_mal += 1
            continue
        for fecha, valor in sorted(nuevos.items()):
            if fecha in historia:
                continue
            previas = [f for f in historia if f < fecha]
            if previas:
                cambio = (valor / historia[max(previas)] - 1) * 100
                if abs(cambio) > 12:  # dato sospechoso
                    fallos.append(f"{fondo['corto']}: salto del {cambio:.1f} % el {fecha}")
                    fondos_mal += 1
                    continue
                if abs(cambio) >= UMBRAL and max(historia) < fecha and len(historia) > 30:
                    movimientos.append(f"{fondo['corto']} {cambio:+.2f} % ({fecha})")
            historia[fecha] = round(valor, 4)
        precios[isin] = dict(sorted(historia.items()))

    anterior = {x["n"]: x for x in datos.get("cinta", [])}
    cinta = []
    for simbolo, nombre, dec in CINTA:
        try:
            s = serie(simbolo, "10d")
            a, b = sorted(s)[-2:]
            cinta.append({"n": nombre, "p": round(s[b], dec), "c": round(s[b] - s[a], dec),
                          "pc": round((s[b] / s[a] - 1) * 100, 2), "d": dec, "f": b})
        except Exception as e:
            fallos.append(f"{nombre}: {e}")
            if nombre in anterior:
                cinta.append(anterior[nombre])
    datos["cinta"] = cinta
    datos["fondos"] = fondos

    try:
        datos["noticias"] = titulares() or datos.get("noticias", [])
    except Exception as e:
        print("Aviso: sin titulares:", e)

    if fondos_mal < len(fondos):
        datos["actualizado"] = dt.datetime.now(MADRID).isoformat(timespec="minutes")
    ruta.write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")) + "\n")

    tema = os.environ.get("NTFY_TOPIC")
    if tema and movimientos:
        aviso = urllib.request.Request(f"https://ntfy.sh/{urllib.parse.quote(tema)}",
                                       data="; ".join(movimientos).encode(),
                                       headers={"Title": "Mi cartera"})
        urllib.request.urlopen(aviso, timeout=30).close()

    for f in fallos:
        print("Fallo:", f)
    # Si falla algún fondo, la tarea termina en rojo y GitHub avisa por correo.
    if fondos_mal:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
