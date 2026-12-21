import os
import re
import time
import html
import hashlib
import unicodedata
from datetime import datetime, timezone, timedelta
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse
import feedparser
import requests
from bs4 import BeautifulSoup

TELEGRAM_TOKEN = (os.environ.get("TELEGRAM_TOKEN") or "").strip()
CHAT_ID = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
SHEETS_URL = (os.environ.get("GOOGLE_SHEETS_WEBAPP_URL") or "").strip()

RSS_FILE = "rss_urls.txt"
TZ_AR = timezone(timedelta(hours=-3))
HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
}

TRACKING_PARAMS = {
    "fbclid", "gclid", "yclid", "ref", "source", "mc_cid", "mc_eid",
    "oc", "ved", "usg", "si", "igshid", "feature"
}

MESES_ES = {
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
    "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9,
    "octubre": 10, "noviembre": 11, "diciembre": 12
}

PALABRAS_EXCLUIDAS = [
    "fotograf", "deport", "fútbol", "futbol", "poesía", "poesia", "teatro",
    "accidente", "policial", "violencia", "música", "musica", "literario",
    "escultura", "danza", "carnaval", "farándula", "espectáculo", "homicidio",
    "robo", "hurto", "curso legal", "en el curso de", "tomó su curso",
    "curso de las acciones", "dólar", "dolar", "cripto", "bitcoin", "horóscopo",
    "tasa de desempleo", "desocupación", "desocupacion", "paritarias",
    "paro docente", "paro general", "huelga", "indec", "plan social"
]

PALABRAS_OPORTUNIDAD = [
    "beca", "becas", "convocatoria", "inscripcion", "inscripción",
    "taller", "curso", "capacitacion", "capacitación", "hackathon", "concurso",
    "bootcamp", "seminario", "webinar", "movilidad",
    "empleo", "empleos", "pasantia", "pasantía", "pps", "practica supervisada",
    "práctica supervisada", "busqueda laboral", "búsqueda laboral",
    "oferta laboral", "ofertas laborales", "vacante", "vacantes",
    "se busca", "incorporara", "incorporará", "seleccionara", "seleccionará",
    "cv", "curriculum", "currículum", "postularse", "postulacion", "postulación",
    "jovenes profesionales", "jóvenes profesionales", "personal tecnico", "personal técnico",
    "financiamiento", "subsidio", "aportes no reembolsables", "anr",
    "credito fiscal", "crédito fiscal", "fomento", "incubadora", "incubacion",
    "incubación", "aceleradora", "emprendedores", "ronda de negocios",
    "proyecto de investigacion", "proyecto de investigación",
    "proyecto tecnologico", "proyecto tecnológico", "registro nacional"
]

PALABRAS_AREA = [
    "economia del conocimiento", "economía del conocimiento",
    "ley de economia del conocimiento", "industria del conocimiento",
    "biotecnologia", "biotecnología", "biotech", "nanotecnologia", "nanotecnología",
    "fintech", "edtech", "agtech", "govtech", "healthtech", "videojuegos",
    "industria 4.0", "transformacion digital", "transformación digital",
    "innovacion tecnologica", "innovación tecnológica", "transferencia tecnologica",
    "i+d", "investigacion y desarrollo", "startup", "startups", "base tecnologica",
    "cluster tecnologico", "clúster tecnológico",
    "ingenieria", "ingeniería", "ingeniero", "ingeniera", "ingenieros",
    "tecnico", "técnico", "tecnica", "técnica", "tecnicos", "técnicos", "tecnicatura",
    "electronica", "electrónica", "sistemas embebidos", "embebido", "embebidos",
    "microcontrolador", "microcontroladores", "esp32", "stm32", "arduino",
    "fpga", "pcb", "firmware", "vhdl", "verilog", "hardware", "iot",
    "internet de las cosas", "mecatronica", "mecatrónica", "automatizacion",
    "automatización", "robotica", "robótica", "telecomunicaciones", "sensores",
    "instrumentacion", "instrumentación",
    "mecanica", "mecánica", "electromecanica", "electromecánica",
    "electrica", "eléctrica", "electricista", "alta tension", "media tension",
    "tableros electricos", "mantenimiento", "mantenimiento industrial", "planta industrial",
    "energia renovable", "energías renovables",
    "civil", "obra civil", "construccion", "construcción", "maestro mayor de obras",
    "hidraulica", "hidráulica", "vial", "estructuras", "topografia", "topografía",
    "sistemas", "sistemas de informacion", "informatica", "informática",
    "software", "programacion", "programación", "programador", "desarrollador",
    "developer", "fullstack", "backend", "frontend", "devops", "ciberseguridad", "it",
    "ia", "inteligencia artificial", "machine learning", "deep learning",
    "vision artificial", "redes neuronales", "llm", "ciencia de datos", "analisis de datos",
    "seguridad e higiene", "higiene y seguridad", "prevencion de riesgos",
    "seguridad laboral", "seguridad industrial"
]

PALABRAS_TUCUMAN = [
    "tucuman", "tucumán", "san miguel de tucuman", "san miguel de tucumán",
    "utn frt", "utn-frt", "facultad regional tucuman", "facultad regional tucumán",
    "unt", "universidad nacional de tucuman", "universidad nacional de tucumán",
    "facet", "unsta", "uspt", "copit", "sidetec", "colegio de ingenieros",
    "idep", "instituto de desarrollo productivo", "seciti",
    "cluster tecnologico tucuman", "polo tecnologico tucuman",
    "conicet tucuman", "cerela", "proimi", "insibio", "inbiofal",
    "inta famailla", "eeaoc", "yerba buena", "tafi viejo", "tafí viejo",
    "banda del rio sali", "concepcion tucuman", "monteros", "aguilares", "lules",
    "alderetes", "bella vista tucuman", "parque industrial tucuman"
]

# Detección opcional de notas municipales/sanitarias en SMT para Mapa Baldíos y Dengue
PALABRAS_MAPA_DENGUE = [
    "dengue", "aedes", "descacharreo", "descacharrado", "fumigacion", "fumigación",
    "basural", "basurales", "baldio", "baldío", "baldios", "baldíos",
    "residuos", "agua estancada", "perdida de agua", "foco sanitario",
    "cloaca", "cloacal", "desague", "desagüe", "pastizal", "pastizales"
]

PALABRAS_SMT = [
    "san miguel de tucuman", "san miguel de tucumán", "capital tucuman",
    "smt", "municipalidad de san miguel"
]

PALABRAS_CONFIANZA_TOTAL = [
    "utn frt", "utn-frt", "facet", "sidetec", "copit", "idep",
    "cluster tecnologico tucuman", "conicet tucuman", "beca ypf", "becas ypf"
]

STOP_WORDS = {
    "de", "la", "que", "el", "en", "y", "a", "los", "del", "se", "las", "por",
    "un", "para", "con", "no", "una", "su", "al", "lo", "como", "mas", "pero",
    "sus", "le", "ya", "o", "este", "si", "porque", "esta", "entre", "cuando",
    "muy", "sin", "sobre", "tambien", "me", "hasta", "hay", "donde", "quien",
    "desde", "nos", "durante", "uno", "ni", "contra", "ese", "eso", "ante",
    "ellos", "e", "esto", "mi", "antes", "algunos", "unos", "otro", "otras"
}

BASURA_MEDIOS_PATTERNS = [
    r'\s*(?:Leer|Ver|Seguí|Segui|Mir[áa])\s+(?:más|mas|nota|completo|completa|también|tambien).*$',
    r'\s*Te puede interesar:.*$',
    r'\s*Compart[íi](?:r)?\s+esta\s+nota.*$',
    r'\s*Suscribite.*$',
    r'\s*Todos los derechos reservados.*$',
    r'\s*[\·\|]\s*Fuente:.*$',
]


def normalizar_texto(texto):
    texto = (texto or "").lower()
    return unicodedata.normalize("NFD", texto).encode("ascii", "ignore").decode("utf-8")


def contiene_termino_exacto(texto_norm, lista_terminos):
    for termino in lista_terminos:
        termino_norm = normalizar_texto(termino)
        if re.search(r'\b' + re.escape(termino_norm) + r'\b', texto_norm):
            return True
    return False


def limpiar_html(raw_html):
    """Limpia etiquetas HTML, entidades (&nbsp;, &middot;, etc.) y cortes basura de medios."""
    if not raw_html:
        return ""
    texto = html.unescape(raw_html)
    soup = BeautifulSoup(texto, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "aside"]):
        tag.decompose()
    limpio = soup.get_text(" ", strip=True)
    limpio = html.unescape(limpio)  # Segunda pasada por doble escape de Google Alerts
    limpio = re.sub(r'[\xa0\u200b\u200c\ufeff]+', ' ', limpio)
    limpio = re.sub(r'\s*[\·•]\s*', ' — ', limpio)
    limpio = re.sub(r'\s+', ' ', limpio).strip()
    for pat in BASURA_MEDIOS_PATTERNS:
        limpio = re.sub(pat, '', limpio, flags=re.IGNORECASE).strip()
    limpio = re.sub(r'(\.\.\.|…)+$', '', limpio).strip()
    return limpio


def limpiar_coletillas_titulo(titulo):
    titulo = limpiar_html(titulo)
    return re.sub(r'\s+[\-\|]\s+[^\-|]{2,45}$', '', titulo).strip()


def limpiar_url(url):
    """Desenvuelve redirecciones de Google Alerts y quita parámetros de rastreo."""
    if not url:
        return ""
    if "google.com/url" in url:
        params = parse_qs(urlparse(url).query)
        if "url" in params:
            url = params["url"][0]
        elif "q" in params:
            url = params["q"][0]

    parsed = urlparse(url.strip())
    query_items = []
    for k, vals in parse_qs(parsed.query, keep_blank_values=False).items():
        kl = k.lower()
        if kl.startswith("utm_") or kl in TRACKING_PARAMS:
            continue
        for v in vals:
            query_items.append((k, v))
    query_items.sort()
    new_query = urlencode(query_items)

    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", new_query, ""))


def generar_id_nota(url_normalizada):
    return hashlib.sha256(url_normalizada.encode("utf-8")).hexdigest()[:10]


def extraer_dominio(url):
    return urlparse(url).netloc.lower().removeprefix("www.")


def dominio_bloqueado(dominio, lista_bloqueados):
    for b in lista_bloqueados:
        if dominio == b or dominio.endswith("." + b):
            return True
    return False


def obtener_og_description(url):
    """Intenta leer og:description / meta description del enlace real."""
    try:
        r = requests.get(url, headers=HTTP_HEADERS, timeout=8, allow_redirects=True)
        ctype = r.headers.get("Content-Type", "").lower()
        if r.status_code != 200 or "text/html" not in ctype:
            return ""
        soup = BeautifulSoup(r.text, "html.parser")
        for selector in (
            {"property": "og:description"},
            {"name": "twitter:description"},
            {"name": "description"},
        ):
            meta = soup.find("meta", attrs=selector)
            if meta and meta.get("content"):
                desc = limpiar_html(meta["content"])
                if len(desc) >= 40:
                    return desc[:500]
    except Exception:
        return ""
    return ""


def extraer_palabras_clave(texto):
    texto_norm = normalizar_texto(texto)
    palabras = re.findall(r'\b[a-z0-9]{3,}\b', texto_norm)
    return set(p for p in palabras if p not in STOP_WORDS)


def es_duplicado_por_similitud(titulo_nuevo, lista_titulos_existentes):
    t_nuevo = limpiar_coletillas_titulo(titulo_nuevo)
    kw_nuevo = extraer_palabras_clave(t_nuevo)
    if not kw_nuevo:
        return False

    for t_ext in lista_titulos_existentes:
        kw_ext = extraer_palabras_clave(limpiar_coletillas_titulo(t_ext))
        if not kw_ext:
            continue
        inter = kw_nuevo.intersection(kw_ext)
        if len(inter) / max(len(kw_nuevo), len(kw_ext)) >= 0.55:
            return True
    return False


def categorizar_noticia(titulo, resumen):
    texto = normalizar_texto(f"{titulo} {resumen}")
    if contiene_termino_exacto(texto, PALABRAS_MAPA_DENGUE) and contiene_termino_exacto(texto, PALABRAS_SMT):
        return "🦟 TERRITORIO / SMT"
    if any(k in texto for k in ["pasantia", "pps", "practica supervisada"]):
        return "💼 PASANTÍAS Y PPS"
    if any(k in texto for k in ["empleo", "busqueda laboral", "oferta laboral", "vacante", "se busca", "cv", "curriculum", "jovenes profesionales", "personal tecnico"]):
        return "🔍 EMPLEOS Y BÚSQUEDAS"
    if any(k in texto for k in ["beca", "becas", "posgrado", "movilidad"]):
        return "🎓 BECAS Y POSGRADOS"
    if any(k in texto for k in ["economia del conocimiento", "biotecnologia", "fintech", "agtech", "startup", "incubadora", "aceleradora", "aportes no reembolsables", "anr", "credito fiscal", "i+d", "industria 4.0", "cluster tecnologico"]):
        return "💡 ECONOMÍA DEL CONOCIMIENTO"
    if any(k in texto for k in ["taller", "curso", "capacitacion", "certificacion", "bootcamp"]):
        return "🛠️ TALLERES Y CURSOS"
    if any(k in texto for k in ["concurso", "hackathon", "competencia", "ideaton", "desafio"]):
        return "🏆 CONCURSOS Y HACKATHONS"
    if any(k in texto for k in ["congreso", "jornada", "jornadas", "simposio", "seminario"]):
        return "🏛️ CONGRESOS Y EVENTOS"
    return "📌 NOVEDADES GENERALES"


def extraer_fecha_limite_iso(texto, hoy_dt):
    """Extrae fecha límite en formato ISO YYYY-MM-DD (con ajuste de cambio de año)."""
    texto_norm = normalizar_texto(texto)

    m_num = re.search(
        r'(?:hasta|cierra|vence|limite)\s+(?:el\s+)?(\d{1,2})[/.\-](\d{1,2})(?:[/.\-](\d{2,4}))?',
        texto_norm
    )
    if m_num:
        dia, mes = int(m_num.group(1)), int(m_num.group(2))
        anio_raw = m_num.group(3)
        if anio_raw:
            anio = int(anio_raw)
            if anio < 100:
                anio += 2000
        else:
            anio = hoy_dt.year
        try:
            dt = datetime(anio, mes, dia, tzinfo=TZ_AR)
            if not anio_raw and (hoy_dt - dt).days > 30:
                dt = datetime(anio + 1, mes, dia, tzinfo=TZ_AR)
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            pass

    m_txt = re.search(
        r'(?:hasta|cierra|vence|limite)\s+(?:el\s+)?(\d{1,2})\s+de\s+([a-z]+)(?:\s+(?:de|del)\s+(\d{4}))?',
        texto_norm
    )
    if m_txt:
        dia = int(m_txt.group(1))
        mes = MESES_ES.get(m_txt.group(2))
        anio_raw = m_txt.group(3)
        if mes:
            anio = int(anio_raw) if anio_raw else hoy_dt.year
            try:
                dt = datetime(anio, mes, dia, tzinfo=TZ_AR)
                if not anio_raw and (hoy_dt - dt).days > 30:
                    dt = datetime(anio + 1, mes, dia, tzinfo=TZ_AR)
                return dt.strftime("%Y-%m-%d")
            except ValueError:
                pass

    return "Sin fecha detectada"


def es_nota_mapa_dengue(titulo, resumen):
    texto_norm = normalizar_texto(f"{titulo} {resumen}")
    return (
        contiene_termino_exacto(texto_norm, PALABRAS_MAPA_DENGUE)
        and contiene_termino_exacto(texto_norm, PALABRAS_SMT)
    )


def es_oportunidad_valida(titulo, resumen):
    texto_norm = normalizar_texto(f"{titulo} {resumen}")
    if any(normalizar_texto(p) in texto_norm for p in PALABRAS_EXCLUIDAS):
        return False
    return (
        contiene_termino_exacto(texto_norm, PALABRAS_OPORTUNIDAD)
        and contiene_termino_exacto(texto_norm, PALABRAS_AREA)
        and contiene_termino_exacto(texto_norm, PALABRAS_TUCUMAN)
    )


def es_confianza_total(titulo, resumen):
    texto_norm = normalizar_texto(f"{titulo} {resumen}")
    return contiene_termino_exacto(texto_norm, PALABRAS_CONFIANZA_TOTAL)


def armar_mensaje_telegram_html(categoria, titulo, resumen, link, id_nota, fecha_limite, es_auto=False):
    header = "⚡ <b>AUTO-APROBADA → Bolsa UTN (pendiente Spark)</b>\n\n" if es_auto else ""
    cat_e = html.escape(categoria, quote=False)
    tit_e = html.escape(titulo, quote=False)
    res_e = html.escape((resumen or "")[:450], quote=False)
    link_e = html.escape(link, quote=True)
    fecha_txt = f"\n⏳ <b>Cierre:</b> {html.escape(fecha_limite)}" if fecha_limite != "Sin fecha detectada" else ""
    return (
        f"{header}{cat_e}\n"
        f"📌 <b>{tit_e}</b>\n\n"
        f"📝 {res_e}{fecha_txt}\n\n"
        f"🔗 <a href=\"{link_e}\">Abrir fuente</a> · <code>ID: {id_nota}</code>"
    )


def obtener_historial_desde_sheets():
    if not SHEETS_URL:
        return set(), set(), [], []
    try:
        r = requests.get(f"{SHEETS_URL}?action=obtener_historial", timeout=15)
        data = r.json()
        return (
            set(str(x).strip() for x in data.get("ids", [])),
            set(str(x).strip().lower() for x in data.get("links", [])),
            list(data.get("titulos", [])),
            [str(x).strip().lower() for x in data.get("dominios_bloqueados", [])]
        )
    except Exception as e:
        print(f"Error cargando historial desde Sheets: {e}")
        return set(), set(), [], []


def guardar_en_sheets(fecha, titulo, resumen_crudo, link, categoria, fecha_limite, id_nota, estado="En Espera", destino=""):
    """Guarda la nota cruda marcada con [RSS] para que Spark la enriquezca luego."""
    if not SHEETS_URL:
        return None
    payload = {
        "action": "noticia_nueva",
        "fecha": fecha,
        "titulo": titulo,
        "borrador": f"{resumen_crudo}\n[RSS]",
        "link": link,
        "categoria": categoria,
        "fecha_limite": fecha_limite,
        "id_nota": id_nota,
        "estado": estado,
        "destino": destino,
        "publicado": "No"
    }
    try:
        r = requests.post(SHEETS_URL, json=payload, timeout=15)
        return r.json()
    except Exception as e:
        print(f"Error guardando en Sheets ({id_nota}): {e}")
        return None


def enviar_telegram(texto_html, reply_markup=None):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    payload = {
        "chat_id": CHAT_ID,
        "text": texto_html[:4090],
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }
    if reply_markup:
        payload["reply_markup"] = reply_markup
    try:
        r = requests.post(url, json=payload, timeout=15)
        if not r.ok:
            print(f"Error Telegram {r.status_code}: {r.text}")
    except Exception as e:
        print(f"Error enviando a Telegram: {e}")


def botones_para_nota(id_nota, es_mapa=False, es_auto=False):
    if es_auto:
        return {
            "inline_keyboard": [
                [
                    {"text": "🧭 Mover a Radar", "callback_data": f"radar_{id_nota}"},
                    {"text": "❌ Descartar", "callback_data": f"disc_{id_nota}"}
                ]
            ]
        }
    if es_mapa:
        return {
            "inline_keyboard": [
                [
                    {"text": "🦟 Mapa Dengue", "callback_data": f"mapa_{id_nota}"},
                    {"text": "🧭 Radar / Archivo", "callback_data": f"radar_{id_nota}"}
                ],
                [
                    {"text": "🔖 Guardar", "callback_data": f"save_{id_nota}"},
                    {"text": "❌ Descartar", "callback_data": f"disc_{id_nota}"}
                ]
            ]
        }
    return {
        "inline_keyboard": [
            [
                {"text": "✅ Bolsa UTN", "callback_data": f"bolsa_{id_nota}"},
                {"text": "🧭 Radar / Archivo", "callback_data": f"radar_{id_nota}"}
            ],
            [
                {"text": "🔖 Guardar", "callback_data": f"save_{id_nota}"},
                {"text": "❌ Descartar", "callback_data": f"disc_{id_nota}"}
            ]
        ]
    }


def main():
    if not TELEGRAM_TOKEN or not CHAT_ID or not SHEETS_URL:
        print("Faltan variables de entorno (TELEGRAM_TOKEN, TELEGRAM_CHAT_ID, GOOGLE_SHEETS_WEBAPP_URL).")
        return
    if not os.path.exists(RSS_FILE):
        print(f"No se encontró {RSS_FILE}.")
        return

    with open(RSS_FILE, "r", encoding="utf-8") as f:
        rss_urls = [line.strip() for line in f if line.strip() and not line.startswith("#")]

    vistos_ids, vistos_links, vistos_titulos, bloqueados = obtener_historial_desde_sheets()
    hoy_dt = datetime.now(TZ_AR)
    fecha_hoy = hoy_dt.strftime("%Y-%m-%d")

    for rss_url in rss_urls:
        try:
            feed = feedparser.parse(rss_url)
            for entry in feed.entries:
                link = limpiar_url(entry.get("link", ""))
                if not link:
                    continue
                id_nota = generar_id_nota(link)
                dominio = extraer_dominio(link)
                titulo = limpiar_coletillas_titulo(entry.get("title", ""))

                if (
                    id_nota in vistos_ids
                    or link.lower() in vistos_links
                    or dominio_bloqueado(dominio, bloqueados)
                    or es_duplicado_por_similitud(titulo, vistos_titulos)
                ):
                    continue

                resumen_rss = limpiar_html(entry.get("summary", ""))
                es_mapa = es_nota_mapa_dengue(titulo, resumen_rss)
                es_valida = es_oportunidad_valida(titulo, resumen_rss)

                if not es_valida and not es_mapa:
                    continue

                # Solo pedimos og:description a las notas que ya pasaron el filtro (rápido)
                og_desc = obtener_og_description(link)
                resumen_limpio = og_desc if og_desc else resumen_rss

                categoria = categorizar_noticia(titulo, resumen_limpio)
                fecha_limite = extraer_fecha_limite_iso(f"{titulo} {resumen_limpio}", hoy_dt)

                es_auto = es_valida and not es_mapa and es_confianza_total(titulo, resumen_limpio)
                estado_ini = "Aprobado" if es_auto else "En Espera"
                destino_ini = "Bolsa UTN" if es_auto else ""

                res_sheet = guardar_en_sheets(
                    fecha_hoy, titulo, resumen_limpio, link,
                    categoria, fecha_limite, id_nota, estado=estado_ini, destino=destino_ini
                )
                if not res_sheet or res_sheet.get("status") != "ok":
                    continue

                vistos_ids.add(id_nota)
                vistos_links.add(link.lower())
                vistos_titulos.append(titulo)

                texto_tg = armar_mensaje_telegram_html(
                    categoria, titulo, resumen_limpio, link, id_nota, fecha_limite, es_auto=es_auto
                )
                enviar_telegram(texto_tg, reply_markup=botones_para_nota(id_nota, es_mapa=es_mapa, es_auto=es_auto))
                time.sleep(1)
        except Exception as e:
            print(f"Error procesando {rss_url}: {e}")


if __name__ == "__main__":
    main()
