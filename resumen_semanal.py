import os
import html
from datetime import datetime, timezone, timedelta
import requests

TELEGRAM_TOKEN = (os.environ.get("TELEGRAM_TOKEN") or "").strip()
CHAT_ID = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
SHEETS_URL = (os.environ.get("GOOGLE_SHEETS_WEBAPP_URL") or "").strip()
TZ_AR = timezone(timedelta(hours=-3))


def registrar_lote_en_sheets(batch_id, ids):
    try:
        r = requests.post(
            SHEETS_URL,
            json={"action": "registrar_lote", "batch_id": batch_id, "ids": ids},
            timeout=15
        )
        return r.json().get("status") == "ok"
    except Exception as e:
        print(f"Error registrando lote {batch_id}: {e}")
        return False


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
    r = requests.post(url, json=payload, timeout=15)
    if not r.ok:
        print(f"Error Telegram {r.status_code}: {r.text}")


def dividir_bloques(lineas, max_chars=3600):
    bloques, actual = [], ""
    for l in lineas:
        if len(actual) + len(l) + 2 > max_chars and actual:
            bloques.append(actual.strip())
            actual = l
        else:
            actual = f"{actual}\n\n{l}" if actual else l
    if actual:
        bloques.append(actual.strip())
    return bloques


def formatear_item_bolsa_utn(item):
    cat = html.escape(item.get("categoria", "📌 NOVEDADES GENERALES"), quote=False)
    titulo = html.escape(item.get("titulo", ""), quote=False)
    borrador = (item.get("borrador") or "").strip()
    link = html.escape(item.get("link", ""), quote=True)
    fecha = item.get("fecha_limite", "")
    # Si Spark ya dejó un borrador armado con URL adentro, se usa directo
    if item.get("link") and item["link"] in borrador and len(borrador) <= 450:
        return html.escape(borrador, quote=False)
    cierre = f"\n⏳ Cierre: {html.escape(fecha)}" if fecha and fecha != "Sin fecha detectada" else ""
    resumen = html.escape(borrador[:200], quote=False)
    return f"{cat}\n* {titulo}\n{resumen}{cierre}\n🔗 {link}"


def enviar_bloque_bolsa(items, tag_lote):
    if not items:
        return
    ids = [i["id_nota"] for i in items if i.get("id_nota")]
    batch_id = f"b{tag_lote}"
    ok = registrar_lote_en_sheets(batch_id, ids)

    lineas = [
        f"📢 <b>OPORTUNIDADES UTN FRT — {datetime.now(TZ_AR).strftime('%d/%m/%Y')}</b>"
    ]
    for it in items:
        lineas.append(formatear_item_bolsa_utn(it))
    lineas.append("—\n<i>Consultá todas las vigentes: https://pikuy-rs.github.io/alertas-ingenieria-bot/</i>")

    bloques = dividir_bloques(lineas)
    markup = None
    if ok:
        markup = {
            "inline_keyboard": [
                [{"text": "📤 Marcar lote como publicado", "callback_data": f"pub_{batch_id}"}]
            ]
        }

    for idx, bloque in enumerate(bloques):
        enviar_telegram(bloque, reply_markup=markup if idx == len(bloques) - 1 else None)


def enviar_bloque_radar(items, tag_lote):
    if not items:
        return
    ids = [i["id_nota"] for i in items if i.get("id_nota")]
    batch_id = f"r{tag_lote}"
    ok = registrar_lote_en_sheets(batch_id, ids)

    lineas = [f"🧭 <b>RADAR / ARCHIVO ({len(items)} ítems)</b>"]
    for it in items:
        tit = html.escape(it.get("titulo", ""), quote=False)
        lnk = html.escape(it.get("link", ""), quote=True)
        lineas.append(f"• {tit} — <a href=\"{lnk}\">ver</a>")

    markup = None
    if ok:
        markup = {
            "inline_keyboard": [
                [{"text": "📤 Marcar Radar como enviado", "callback_data": f"pub_{batch_id}"}]
            ]
        }
    enviar_telegram("\n".join(lineas), reply_markup=markup)


def enviar_bloque_guardadas(items):
    if not items:
        return
    enviar_telegram(
        f"🔖 <b>GUARDADAS PENDIENTES ({len(items)} de máx. 5)</b>\n"
        "<i>Lo que cumpla 14 días sin decisión se archiva automáticamente.</i>"
    )
    for it in items:
        id_nota = it.get("id_nota", "")
        tit = html.escape(it.get("titulo", ""), quote=False)
        lnk = html.escape(it.get("link", ""), quote=True)
        fecha = html.escape(str(it.get("fecha", "")), quote=False)
        txt = f"📌 <b>{tit}</b>\n🗓 {fecha} · <code>{id_nota}</code>\n🔗 <a href=\"{lnk}\">Abrir enlace</a>"
        markup = {
            "inline_keyboard": [
                [
                    {"text": "✅ Bolsa UTN", "callback_data": f"bolsa_{id_nota}"},
                    {"text": "🧭 Radar", "callback_data": f"radar_{id_nota}"},
                    {"text": "❌ Descartar", "callback_data": f"disc_{id_nota}"}
                ]
            ]
        }
        enviar_telegram(txt, reply_markup=markup)


def main():
    if not TELEGRAM_TOKEN or not CHAT_ID or not SHEETS_URL:
        print("Faltan variables de entorno.")
        return

    tag_lote = datetime.now(TZ_AR).strftime("%y%m%d%H%M")
    r_res = requests.get(f"{SHEETS_URL}?action=obtener_para_resumen", timeout=15).json()
    enviar_bloque_bolsa(r_res.get("bolsa_utn", []), tag_lote)
    enviar_bloque_radar(r_res.get("radar", []), tag_lote)

    r_guard = requests.get(f"{SHEETS_URL}?action=obtener_guardadas_resumen", timeout=15).json()
    enviar_bloque_guardadas(r_guard)


if __name__ == "__main__":
    main()
