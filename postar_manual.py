"""Post manual (Amazon, Mercado Livre ou qualquer loja): você escolhe o produto, o bot formata.

Uso:  python postar_manual.py oferta.json [--simular]
oferta.json: {"loja": "Amazon", "link": "...", "titulo": "...", "preco": 29.89,
              "preco_antigo": 38.90, "extras": ["⭐ 4,7 (22 mil avaliações)", ...]}
A foto vem da prévia do link (o Telegram busca sozinho). Na Amazon entra a data e hora do preço.
"""
import json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

PASTA = Path(__file__).resolve().parent
sys.path.insert(0, str(PASTA))
from bot import carregar_chaves  # noqa: E402
from telegram import Telegram, legenda, botao  # noqa: E402

BRT = timezone(timedelta(hours=-3))


def montar(d):
    o = {"loja": d["loja"], "titulo": d["titulo"], "preco": d["preco"], "link": d["link"],
         "preco_antigo": d.get("preco_antigo")}
    if o["preco_antigo"] and float(o["preco_antigo"]) > float(o["preco"]):
        o["desconto"] = int((1 - float(o["preco"]) / float(o["preco_antigo"])) * 100)  # igual à loja (arredonda para baixo)
    extras = list(d.get("extras", []))
    if d["loja"] == "Amazon":
        agora = datetime.now(BRT)
        extras.append(f"🕒 Preço de {agora:%d/%m} às {agora:%H}h{agora:%M}.")
    o["selo"] = "\n".join(extras)
    o["tags"] = [d["loja"].lower().replace(" ", "")]
    return o


def postar(d, simular=False):
    o = montar(d)
    texto = legenda(o)
    if simular:
        print(texto)
        return
    cfg = carregar_chaves()
    tg = Telegram(cfg["TELEGRAM_TOKEN"], cfg["TELEGRAM_CANAL"])
    r = tg._json("sendMessage", {
        "chat_id": tg.chat, "text": texto, "parse_mode": "HTML", "reply_markup": botao(o),
        "link_preview_options": {"url": d.get("link_previa") or d["link"],
                                 "prefer_large_media": True, "show_above_text": True}})
    print("Postado, mensagem nº", r["message_id"])


if __name__ == "__main__":
    dados = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    postar(dados, simular="--simular" in sys.argv)
