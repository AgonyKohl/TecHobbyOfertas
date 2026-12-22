"""Monta e envia os posts no Telegram (só biblioteca padrão do Python)."""
import html, json, mimetypes, re, uuid, urllib.request, urllib.error
from pathlib import Path

RODAPE = ("💻 <i>Link de afiliado: você não paga nada a mais e ajuda o canal. "
          "Preço e estoque podem mudar a qualquer momento.</i>")


def reais(v):
    s = f"{float(v):,.2f}"
    return "R$ " + s.replace(",", "X").replace(".", ",").replace("X", ".")


def na(loja):
    return ("no " if loja in ("Mercado Livre", "AliExpress") else "na ") + loja


def legenda(o, exemplo=False):
    """o = oferta padronizada (ver lojas/amazon.py -> padronizar)."""
    linhas = []
    if exemplo:
        linhas += ["🧪 <b>POST DE EXEMPLO</b> (não é uma oferta real)", ""]
    # 1ª linha = nome do produto, que é o que aparece na prévia do feed (usuário, 15/12/2026);
    # desconto/achado vem logo abaixo. #publi vai na última linha. CONAR: afiliado = publicidade
    topo = o.get("topo") or (f"🔥 <b>-{round(o['desconto'])}%</b> {na(o['loja'])}"
                             if o.get("desconto") else f"🔥 {o['loja']}")
    titulo = o["titulo"] if len(o["titulo"]) <= 100 else o["titulo"][:100].rsplit(" ", 1)[0] + "…"
    linhas += [f"<b>{html.escape(titulo)}</b>", topo, ""]
    if o.get("preco_antigo") and not o.get("a_partir") and float(o["preco_antigo"]) > float(o["preco"]):
        linhas.append(f"De <s>{reais(o['preco_antigo'])}</s> por <b>{reais(o['preco'])}</b>")
    else:
        # anúncio com variações: o preço é o da mais barata
        linhas.append(f"{'A partir de' if o.get('a_partir') else 'Por'} <b>{reais(o['preco'])}</b>")
    for extra in ("selo", "nota", "cupom", "aviso"):
        if o.get(extra):
            linhas.append(o[extra])
    link = html.escape(o["link"])
    # link enorme (o curto falhou) fica escondido atrás do texto, para não encher o post
    linhas += ["", f"🛒 Compre aqui: {link}" if len(o["link"]) <= 120 else f'🛒 <a href="{link}">Compre aqui</a>', "", RODAPE]
    linhas.append(" ".join(["#publi"] + ["#" + t for t in o.get("tags", [])]))
    return "\n".join(linhas)


def botao(o):
    return {"inline_keyboard": [[{"text": f"🛒 Ver oferta {na(o['loja'])}", "url": o["link"]}]]}


class Telegram:
    def __init__(self, token, chat):
        self.base = f"https://api.telegram.org/bot{token}/"
        self.chat = chat

    def _json(self, metodo, dados):
        req = urllib.request.Request(self.base + metodo, data=json.dumps(dados).encode(),
                                     headers={"Content-Type": "application/json"})
        return self._abrir(req)

    def _multipart(self, metodo, dados, campo, arquivo):
        b = uuid.uuid4().hex
        partes = []
        for k, v in dados.items():
            partes.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        arq = Path(arquivo)
        tipo = mimetypes.guess_type(arq.name)[0] or "application/octet-stream"
        partes.append(f'--{b}\r\nContent-Disposition: form-data; name="{campo}"; filename="{arq.name}"\r\n'
                      f'Content-Type: {tipo}\r\n\r\n'.encode() + arq.read_bytes() + b"\r\n")
        partes.append(f"--{b}--\r\n".encode())
        req = urllib.request.Request(self.base + metodo, data=b"".join(partes),
                                     headers={"Content-Type": f"multipart/form-data; boundary={b}"})
        return self._abrir(req)

    @staticmethod
    def _abrir(req):
        try:
            r = json.load(urllib.request.urlopen(req, timeout=60))
        except urllib.error.HTTPError as e:
            r = json.load(e)
        if not r.get("ok"):
            raise RuntimeError(f"Telegram recusou: {r.get('description')}")
        return r["result"]

    def postar(self, o, exemplo=False, imagem_local=None):
        dados = {"chat_id": self.chat, "caption": legenda(o, exemplo), "parse_mode": "HTML",
                 "reply_markup": botao(o)}
        if imagem_local:
            dados["reply_markup"] = json.dumps(dados["reply_markup"])
            return self._multipart("sendPhoto", dados, "photo", imagem_local)
        visivel = html.unescape(re.sub(r"<[^>]+>", "", dados["caption"]))
        if o.get("imagem") and len(visivel) <= 1024:
            return self._json("sendPhoto", {**dados, "photo": o["imagem"]})
        dados["text"] = dados.pop("caption")
        if o.get("imagem"):
            # legenda de foto aceita só 1024 caracteres (o link do Ali é enorme):
            # vira mensagem de texto (até 4096) com a foto grande em cima, como prévia
            dados["link_preview_options"] = {"url": o["imagem"], "prefer_large_media": True,
                                             "show_above_text": True}
        return self._json("sendMessage", dados)
