import os
import re
import json
import time
import html
import unicodedata
import requests
from bs4 import BeautifulSoup

SHEETS_URL = (os.environ.get("GOOGLE_SHEETS_WEBAPP_URL") or "").strip()
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip()
GEMINI_MODEL = (os.environ.get("GEMINI_MODEL") or "").strip()

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "es-AR,es;q=0.9,en;q=0.8",
    "Upgrade-Insecure-Requests": "1",
}

CATEGORIAS_VALIDAS = [
    "🎓 BECAS Y POSGRADOS",
    "💼 PASANTÍAS Y PPS",
    "🔍 EMPLEOS Y BÚSQUEDAS",
    "💡 ECONOMÍA DEL CONOCIMIENTO",
    "🛠️ TALLERES Y CURSOS",
    "🏆 CONCURSOS Y HACKATHONS",
    "🏛️ CONGRESOS Y EVENTOS",
    "🦟 TERRITORIO / SMT",
    "📌 NOVEDADES GENERALES",
]

DESTINOS_VALIDOS = [
    "Bolsa UTN",
    "Radar / Contexto",
    "Mapa Dengue / Baldíos",
]

BLOQUEO_STATUS_FIJOS = {401, 403, 404, 406, 410, 451}
RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}
MIN_CHARS_CUERPO = 220
MAX_NOTAS_POR_CORRIDA = 15

PATRONES_ANTIBOT_FUERTES = [
    r"cf-browser-verification",
    r"attention required!\s*\|\s*cloudflare",
    r"just a moment\.\.\.",
    r"checking your browser before accessing",
    r"verificando que eres humano",
    r"verify you are human",
    r"enable javascript and cookies to continue",
]

PATRONES_ANTIBOT_CORTOS = [
    r"access denied",
    r"request blocked",
    r"\bcaptcha\b",
    r"\bhcaptcha\b",
    r"\brecaptcha\b",
]

PATRONES_PAYWALL = [
    r"exclusivo para suscriptores",
    r"suscribite para (?:seguir leyendo|continuar|acceder)",
    r"suscribete para (?:seguir leyendo|continuar|acceder)",
    r"para seguir leyendo.*suscrib",
    r"contenido exclusivo para socios",
    r"inicia sesion para (?:seguir leyendo|continuar)",
    r"crea tu cuenta gratis para (?:seguir leyendo|continuar)",
    r"alcanzaste el limite de notas",
    r"ya leiste todas tus notas gratuitas",
]


def normalizar_simple(texto):
    return unicodedata.normalize("NFD", (texto or "").lower()).encode("ascii", "ignore").decode("utf-8")


def limpiar_texto(raw):
    if not raw:
        return ""
    texto = html.unescape(raw)
    texto = re.sub(r"<[^>]+>", " ", texto)
    texto = re.sub(r"[\xa0\u200b\u200c\ufeff]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def extraer_texto_pagina(url):
    """
    Devuelve (texto, estado_lectura, motivo).
    estado_lectura:
      - "ok": se leyó el cuerpo real de la nota
      - "sin_lectura": bloqueo/paywall/HTML vacío/no-HTML (no reintentar en bucle; marcar para pegar a mano)
      - "temporal": timeout, corte de red o HTTP 5xx/429 (mantener [RSS] para reintentar luego)
    """
    try:
        r = requests.get(url, headers=HTTP_HEADERS, timeout=12, allow_redirects=True)
    except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
        return "", "temporal", "timeout o error de conexión"
    except requests.exceptions.SSLError:
        return "", "sin_lectura", "error SSL"
    except Exception as e:
        return "", "sin_lectura", f"error al leer link ({type(e).__name__})"

    if r.status_code in RETRY_STATUS:
        return "", "temporal", f"HTTP {r.status_code}"
    if r.status_code in BLOQUEO_STATUS_FIJOS:
        return "", "sin_lectura", f"HTTP {r.status_code} bloqueado"
    if r.status_code != 200:
        return "", "sin_lectura", f"HTTP {r.status_code}"

    ctype = (r.headers.get("Content-Type") or "").lower()
    if "text/html" not in ctype and "application/xhtml+xml" not in ctype:
        return "", "sin_lectura", "contenido no-HTML (posible PDF o descarga)"

    if not r.encoding or r.encoding.lower() in ("iso-8859-1", "latin-1"):
        r.encoding = r.apparent_encoding or "utf-8"

    raw_html = r.text or ""
    if len(raw_html.strip()) < 200:
        return "", "sin_lectura", "HTML vacío"

    raw_norm = normalizar_simple(raw_html[:20000])
    for pat in PATRONES_ANTIBOT_FUERTES:
        if re.search(pat, raw_norm):
            return "", "sin_lectura", "bloqueo anti-bot / Cloudflare"

    soup = BeautifulSoup(raw_html, "html.parser")
    titulo_pag = normalizar_simple(soup.title.get_text(" ", strip=True) if soup.title else "")

    for tag in soup(["script", "style", "noscript", "nav", "footer", "aside", "header", "form"]):
        tag.decompose()

    contenedor = soup.find("article") or soup.find("main") or soup.body
    if not contenedor:
        return "", "sin_lectura", "sin contenido legible"

    texto = limpiar_texto(contenedor.get_text(" ", strip=True))
    texto_norm = normalizar_simple(texto)

    if len(texto) < 1200:
        for pat in PATRONES_ANTIBOT_CORTOS:
            if re.search(pat, titulo_pag) or re.search(pat, texto_norm):
                return "", "sin_lectura", "bloqueo anti-bot / acceso restringido"

    if len(texto) < 600:
        for pat in PATRONES_PAYWALL:
            if re.search(pat, texto_norm):
                return "", "sin_lectura", "paywall o suscripción requerida"

    if len(texto) < MIN_CHARS_CUERPO:
        return "", "sin_lectura", f"cuerpo vacío o muy corto ({len(texto)} caracteres)"

    return texto[:4500], "ok", "ok"


def verificar_nota_vigente(id_nota, expected_estado, expected_destino):
    """Re-chequea ID_Nota, estado, destino, publicado y [RSS] antes de llamar a Gemini o marcar fallback."""
    try:
        r = requests.get(
            SHEETS_URL,
            params={"action": "obtener_estado_nota", "id_nota": id_nota},
            timeout=15,
        )
        r.raise_for_status()
        est = r.json()
    except Exception as e:
        print(f"No se pudo re-verificar {id_nota}: {e}")
        return False, "error_verificacion"

    if not est.get("found"):
        return False, "not_found"
    if est.get("estado") not in ("Aprobado", "Para revisar"):
        return False, f"estado_actual={est.get('estado')}"
    if est.get("publicado") == "Sí":
        return False, "ya_publicado"
    if not est.get("es_rss"):
        return False, "sin_marca_rss"
    if est.get("estado") != expected_estado:
        return False, f"estado_cambio ({expected_estado} -> {est.get('estado')})"
    if (est.get("destino") or "").strip() != expected_destino:
        return False, f"destino_cambio ({expected_destino!r} -> {est.get('destino')!r})"

    return True, "ok"


def construir_borrador_sin_lectura(resumen_rss, motivo):
    resumen_limpio = limpiar_texto(resumen_rss)
    encabezado = f"⚠️ Sin lectura directa ({motivo} — pegar a mano si conviene)"
    if resumen_limpio:
        return f"{encabezado}\n{resumen_limpio}\n[SIN LECTURA DIRECTA]"
    return f"{encabezado}\n[SIN LECTURA DIRECTA]"


def parsear_json_llm(raw_text):
    limpio = (raw_text or "").strip()
    limpio = re.sub(r"^```(?:json)?\s*", "", limpio)
    limpio = re.sub(r"\s*```$", "", limpio)
    return json.loads(limpio)


def analizar_con_gemini(nota, texto_pagina):
    prompt = f"""Sos la capa de curaduría y enriquecimiento del bot de alertas UTN FRT / Tucumán.
Analizá únicamente la información presente en el texto real de la página (no inventes fechas, montos ni requisitos que no estén escritos).
Respondé ÚNICAMENTE con un objeto JSON válido con estas claves exactas:

- "fecha_limite": fecha de cierre en formato ISO "YYYY-MM-DD" si figura explícitamente en el texto, si no "Sin fecha detectada".
- "destinatario": uno de ["estudiantes", "graduados", "empresas", "territorio/SMT"].
- "categoria": exactamente UNO de estos textos: {json.dumps(CATEGORIAS_VALIDAS, ensure_ascii=False)}.
- "destino": exactamente UNO de ["Bolsa UTN", "Radar / Contexto", "Mapa Dengue / Baldíos"].
  * Usá "Bolsa UTN" para empleos, pasantías, becas, cursos técnicos o concursos.
  * Usá "Radar / Contexto" para política urbana, IA, energía, ecosistema productivo o economía del conocimiento sin postulación directa.
  * Usá "Mapa Dengue / Baldíos" para notas municipales/barriales de residuos, basurales, pérdidas de agua, baldíos o focos sanitarios/dengue en San Miguel de Tucumán.
- "es_mapa_dengue": true o false (true solo si cumple lo de Mapa Dengue / Baldíos en San Miguel de Tucumán).
- "resumen_mapa": resumen breve de 1 o 2 líneas para el mapa sanitario (o "" si no aplica).
- "borrador": mensaje listo para WhatsApp, SIN HTML y SIN "[RSS]", máximo 400 caracteres, con:
  1) Una línea accionable clara (qué es y quién puede aprovecharlo / destinatario).
  2) Fecha de cierre solo si existe explícitamente.
  3) El enlace limpio exacto incluido al final.

Datos de la nota:
- Título: {nota.get("titulo", "")}
- Enlace: {nota.get("link", "")}
- Categoría actual: {nota.get("categoria_actual", "")}
- Destino actual: {nota.get("destino_actual", "")}

Contenido extraído de la página real:
{texto_pagina}
"""

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent"
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": GEMINI_API_KEY,
    }
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
        },
    }
    r = requests.post(url, headers=headers, json=payload, timeout=30)
    r.raise_for_status()
    data = r.json()
    texto_resp = data["candidates"][0]["content"]["parts"][0]["text"]
    return parsear_json_llm(texto_resp)


def validar_resultado(nota, res):
    cat = (res.get("categoria") or "").strip()
    if cat not in CATEGORIAS_VALIDAS:
        cat = nota.get("categoria_actual") or "📌 NOVEDADES GENERALES"

    dest = (res.get("destino") or "").strip()
    if dest not in DESTINOS_VALIDOS:
        dest = nota.get("destino_actual") or "Bolsa UTN"

    # Si ya elegiste destino manualmente en Telegram/MiniApp, se respeta y no se deriva al Mapa
    destino_manual = (nota.get("destino_actual") or "").strip()
    es_mapa = bool(res.get("es_mapa_dengue"))
    if destino_manual in ("Bolsa UTN", "Radar / Contexto"):
        dest = destino_manual
        es_mapa = False
    elif destino_manual == "Mapa Dengue / Baldíos":
        dest = destino_manual

    fecha_lim = (res.get("fecha_limite") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", fecha_lim):
        fecha_lim = "Sin fecha detectada"

    link = (nota.get("link") or "").strip()
    borrador = limpiar_texto(res.get("borrador") or "")
    borrador = re.sub(r"\s*\[(?:RSS|SIN LECTURA DIRECTA)\]\s*$", "", borrador, flags=re.IGNORECASE).strip()
    if link and link not in borrador:
        borrador = f"{borrador}\n🔗 {link}"
    if len(borrador) > 450:
        corte = max(120, 440 - len(link) - 5)
        borrador = f"{borrador[:corte].rstrip()}...\n🔗 {link}" if link else borrador[:447] + "..."

    return {
        "categoria": cat,
        "destino": dest,
        "fecha_limite": fecha_lim,
        "borrador": borrador,
        "es_mapa": es_mapa,
        "resumen_mapa": limpiar_texto(res.get("resumen_mapa") or borrador),
    }


def main():
    if not SHEETS_URL or not GEMINI_API_KEY or not GEMINI_MODEL:
        print("Faltan secrets: GOOGLE_SHEETS_WEBAPP_URL, GEMINI_API_KEY o GEMINI_MODEL.")
        return

    r = requests.get(f"{SHEETS_URL}?action=obtener_para_spark", timeout=20)
    r.raise_for_status()
    notas = r.json()
    if not isinstance(notas, list) or not notas:
        print("Sin notas pendientes de enriquecer.")
        return

    print(f"Procesando {min(len(notas), MAX_NOTAS_POR_CORRIDA)} de {len(notas)} notas...")
    for nota in notas[:MAX_NOTAS_POR_CORRIDA]:
        id_nota = (nota.get("id_nota") or "").strip()
        link = (nota.get("link") or "").strip()
        expected_estado = (nota.get("estado") or "").strip()
        expected_destino = (nota.get("destino_actual") or "").strip()
        if not id_nota or not link:
            continue

        try:
            texto_pagina, estado_lectura, motivo = extraer_texto_pagina(link)

            if estado_lectura == "temporal":
                print(f"Lectura temporal fallida en {id_nota} ({motivo}): se mantiene [RSS] para reintentar.")
                continue

            vigente, razon = verificar_nota_vigente(id_nota, expected_estado, expected_destino)
            if not vigente:
                print(f"Saltada {id_nota} antes de procesar ({razon}).")
                continue

            if estado_lectura == "sin_lectura":
                borrador_fb = construir_borrador_sin_lectura(nota.get("resumen_rss", ""), motivo)
                payload_fb = {
                    "action": "enriquecer_nota",
                    "modo": "sin_lectura",
                    "solo_si_rss": True,
                    "id_nota": id_nota,
                    "expected_estado": expected_estado,
                    "expected_destino": expected_destino,
                    "borrador": borrador_fb,
                }
                resp_fb = requests.post(SHEETS_URL, json=payload_fb, timeout=20).json()
                print(f"Sin lectura directa {id_nota} ({motivo}): {resp_fb}")
                continue

            crudo = analizar_con_gemini(nota, texto_pagina)
            limpio = validar_resultado(nota, crudo)

            payload = {
                "action": "enriquecer_nota",
                "solo_si_rss": True,
                "forzar_destino": False,
                "id_nota": id_nota,
                "expected_estado": expected_estado,
                "expected_destino": expected_destino,
                "borrador": limpio["borrador"],
                "categoria": limpio["categoria"],
                "fecha_limite": limpio["fecha_limite"],
                "destino": limpio["destino"],
            }
            resp = requests.post(SHEETS_URL, json=payload, timeout=20).json()
            print(f"Enriquecida {id_nota}: {resp}")

            # Solo rutear al Mapa si la escritura principal pasó las verificaciones atómicas
            if resp.get("status") == "ok" and limpio["es_mapa"] and expected_destino in ("", "Mapa Dengue / Baldíos"):
                resp_mapa = requests.post(
                    SHEETS_URL,
                    json={
                        "action": "rutear_mapa_dengue",
                        "from_enricher": True,
                        "expected_estado": expected_estado,
                        "id_nota": id_nota,
                        "titulo": nota.get("titulo", ""),
                        "resumen": limpio["resumen_mapa"],
                        "link": link,
                    },
                    timeout=20,
                ).json()
                print(f"Ruteada a Mapa Dengue {id_nota}: {resp_mapa}")
        except Exception as e:
            print(f"Error enriqueciendo {id_nota}: {e}")
        time.sleep(2)


if __name__ == "__main__":
    main()
