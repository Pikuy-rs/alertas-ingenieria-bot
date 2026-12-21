import os
import re
import json
import time
import html
import requests
from bs4 import BeautifulSoup

SHEETS_URL = (os.environ.get("GOOGLE_SHEETS_WEBAPP_URL") or "").strip()
GEMINI_API_KEY = (os.environ.get("GEMINI_API_KEY") or "").strip()
GEMINI_MODEL = (os.environ.get("GEMINI_MODEL") or "").strip()

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"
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

MAX_NOTAS_POR_CORRIDA = 15


def limpiar_texto(raw):
    if not raw:
        return ""
    texto = html.unescape(raw)
    texto = re.sub(r"<[^>]+>", " ", texto)
    texto = re.sub(r"[\xa0\u200b\u200c\ufeff]+", " ", texto)
    return re.sub(r"\s+", " ", texto).strip()


def extraer_texto_pagina(url):
    """Lee el enlace real y devuelve texto útil recortado (sin menús ni pies)."""
    try:
        r = requests.get(url, headers=HTTP_HEADERS, timeout=12, allow_redirects=True)
        ctype = (r.headers.get("Content-Type") or "").lower()
        if r.status_code != 200 or "text/html" not in ctype:
            return ""
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "nav", "footer", "aside", "header", "form"]):
            tag.decompose()
        contenedor = soup.find("article") or soup.find("main") or soup.body
        if not contenedor:
            return ""
        texto = limpiar_texto(contenedor.get_text(" ", strip=True))
        return texto[:4500]
    except Exception as e:
        print(f"No se pudo leer {url}: {e}")
        return ""


def parsear_json_llm(raw_text):
    limpio = (raw_text or "").strip()
    limpio = re.sub(r"^```(?:json)?\s*", "", limpio)
    limpio = re.sub(r"\s*```$", "", limpio)
    return json.loads(limpio)


def analizar_con_gemini(nota, texto_pagina):
    fuente_texto = texto_pagina if len(texto_pagina) >= 120 else nota.get("resumen_rss", "")
    prompt = f"""Sos la capa de curaduría y enriquecimiento del bot de alertas UTN FRT / Tucumán.
Analizá esta nota y respondé ÚNICAMENTE con un objeto JSON válido con estas claves exactas:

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
  2) Fecha de cierre solo si existe.
  3) El enlace limpio exacto incluido al final.

Datos de la nota:
- Título: {nota.get("titulo", "")}
- Enlace: {nota.get("link", "")}
- Categoría actual: {nota.get("categoria_actual", "")}
- Destino actual: {nota.get("destino_actual", "")}
- Resumen RSS respaldo: {nota.get("resumen_rss", "")}

Contenido extraído de la página real:
{fuente_texto}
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

    # Si ya elegiste destino manualmente en Telegram/MiniApp, respetalo salvo caso Mapa Dengue
    es_mapa = bool(res.get("es_mapa_dengue"))
    if nota.get("destino_actual") in DESTINOS_VALIDOS and not es_mapa:
        dest = nota["destino_actual"]

    fecha_lim = (res.get("fecha_limite") or "").strip()
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", fecha_lim):
        fecha_lim = "Sin fecha detectada"

    link = (nota.get("link") or "").strip()
    borrador = limpiar_texto(res.get("borrador") or "")
    borrador = re.sub(r"\s*\[RSS\]\s*$", "", borrador, flags=re.IGNORECASE).strip()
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
        if not id_nota or not link:
            continue
        try:
            texto_pagina = extraer_texto_pagina(link)
            crudo = analizar_con_gemini(nota, texto_pagina)
            limpio = validar_resultado(nota, crudo)

            payload = {
                "action": "enriquecer_nota",
                "id_nota": id_nota,
                "borrador": limpio["borrador"],
                "categoria": limpio["categoria"],
                "fecha_limite": limpio["fecha_limite"],
                "destino": limpio["destino"],
            }
            resp = requests.post(SHEETS_URL, json=payload, timeout=20).json()
            print(f"Enriquecida {id_nota}: {resp}")

            if limpio["es_mapa"]:
                resp_mapa = requests.post(
                    SHEETS_URL,
                    json={
                        "action": "rutear_mapa_dengue",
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
