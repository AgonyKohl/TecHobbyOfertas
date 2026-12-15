"""Lê o privado do bot e transforma as mensagens do dono em posts no canal.

Mensagem (texto, ou foto com legenda), sem comando:
    https://link.amazon/xxxx
    de 34,90 por 18,53
    cupom 5% na página
O preço pode vir solto no meio da linha ("R$ 108,30 pix - 3x R$ 38,00 sem juros").
Nome do produto: uma linha "produto: ..." (ou "título:", "nome:"), ou só o nome numa linha própria
quando o bot perguntar. Se faltar algo, mande só o que falta: ele junta com a mensagem anterior.
Começar com "teste" -> o bot só responde a prévia no privado, sem postar.

Uso:  python recados.py
Só obedece a TELEGRAM_DONO (id numérico). Outras pessoas recebem um aviso e nada é postado.
"""
import html, json, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

PASTA = Path(__file__).resolve().parent
sys.path.insert(0, str(PASTA))
from bot import carregar_chaves  # noqa: E402
from telegram import Telegram, legenda, botao, reais  # noqa: E402
from postar_manual import montar  # noqa: E402

BRT = timezone(timedelta(hours=-3))
URL_RE = re.compile(r"https?://\S+")
NUM = r"(?:\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)(?![\d%]|\s*%|[.,]\d)"
PRECO_RE = re.compile(rf"(?:r\$\s*)?({NUM})", re.I)                       # linha "de 100 por 80"
PRECO_CERTO = re.compile(rf"r\$\s*({NUM})|(?<![\d/.,])(\d[\d.]*,\d{{2}})(?![\d%])", re.I)   # "R$ 100" ou "100,00"
PARCELA = re.compile(rf"(\d{{1,2}})\s*x\s*(?:de\s*)?(?:r\$\s*)?({NUM})(\s*(?:sem|s/)\s*juros)?", re.I)
ROTULO = re.compile(r"^\W*(?:t[ií]tulo|produto|nome(?: do produto)?|item)\s*[:\-–]\s*(.+)", re.I)
NAO_E_PRECO = re.compile(r"cupom|c[oó]digo|economi|desconto de|acima de|a partir de r|frete (?:de |por )?(?:r\$|\d)", re.I)
PENDENTE = PASTA / "estado" / "recado_pendente.json"   # o que ficou faltando informação
ESPERA_S = 600      # depois de uma pergunta, fica ouvindo a resposta por 10 min
LOJAS = [("amazon", "Amazon"), ("mercadolivre", "Mercado Livre"), ("meli.la", "Mercado Livre"),
         ("mercadolibre", "Mercado Livre"), ("shopee", "Shopee"), ("aliexpress", "AliExpress")]
PEDE_NOME = "Qual é o nome do produto? Responda só com o nome, eu já guardei o link e o preço."
PEDE_PRECO = "Qual é o preço? Responda só com ele (ex.: de 34,90 por 18,53), eu já guardei o link."
PEDE_LINK = "Não achei o link. Responda só com ele, eu já guardei o resto."
UA = {"User-Agent": "Mozilla/5.0 (compatible; ofertas-bot)"}


class _SemSeguir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def resolver(url, passos=6):
    """Segue os redirecionamentos do link curto só lendo o endereço (não baixa a página da loja)."""
    abridor = urllib.request.build_opener(_SemSeguir)
    for _ in range(passos):
        host = urllib.parse.urlparse(url).netloc
        if any(d in host for d in ("amazon.com.br", "mercadolivre.com.br", "shopee.com.br", "aliexpress.")):
            return url
        try:
            abridor.open(urllib.request.Request(url, headers=UA), timeout=15)
            return url
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urllib.parse.urljoin(url, e.headers["Location"])
                continue
            return url
        except Exception:
            return url
    return url


def titulo_do_link(url):
    p = urllib.parse.urlparse(url)
    partes = [urllib.parse.unquote(x) for x in p.path.split("/") if x]
    if "amazon" in p.netloc:
        if "dp" in partes and partes.index("dp") > 0:
            return partes[partes.index("dp") - 1].replace("-", " ")
    if "mercadolivre" in p.netloc and partes:
        s = re.sub(r"^MLB-?\d+-?", "", partes[0])
        s = re.sub(r"-_JM$|_JM$", "", s)
        return s.replace("-", " ").strip().capitalize()
    return ""


def previa_do_link(url):
    p = urllib.parse.urlparse(url)
    m = re.search(r"/dp/([A-Z0-9]{10})", p.path)
    if "amazon" in p.netloc and m:
        return f"https://www.amazon.com.br/dp/{m.group(1)}"
    return f"{p.scheme}://{p.netloc}{p.path}"


def ler_meli(link):
    """Mercado Livre: o link de afiliado abre o perfil social; o produto vem nas meta tags da página."""
    req = urllib.request.Request(link, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                                "AppleWebKit/537.36 Chrome/131 Safari/537.36"})
    pagina = urllib.request.urlopen(req, timeout=30).read(400_000).decode("utf-8", "ignore")
    meta = dict(re.findall(r'<meta property="og:(title|image)" content="([^"]+)"', pagina))
    titulo, preco = meta.get("title", ""), None
    m = re.match(r"(.+?)\s+-\s+R\$\s*([\d.,]+)\s*$", html.unescape(titulo))
    if m:
        titulo, preco = m.group(1), numero(m.group(2))
    img = meta.get("image")
    if img:   # versão grande em JPG
        img = re.sub(r"-[A-Z]\.webp$", "-O.jpg", img)
    return titulo, preco, img


def numero(s):
    s = s.replace("R$", "").strip()
    if "," in s or re.fullmatch(r"\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "").replace(",", ".")
    return float(s)


def ler_preco(l):
    """Linha com preço -> (preços, extras); None se a linha não é de preço."""
    if NAO_E_PRECO.search(l):
        return None
    extras = []
    sem_parcela = PARCELA.sub(" ", l)
    for n, v, juros in PARCELA.findall(l):
        extras.append(f"💳 ou {n}x de {reais(numero(v))}" + (" sem juros" if juros else ""))
    if re.fullmatch(r"(r\$\s*)?" + NUM, sem_parcela.strip(), re.I):
        precos = [numero(sem_parcela)]
    elif re.search(r"\bpor\b", sem_parcela, re.I) and re.match(r"\W*(de|por)\b", sem_parcela, re.I):
        precos = [numero(x) for x in PRECO_RE.findall(sem_parcela)]
    else:
        precos = [numero(a or b) for a, b in PRECO_CERTO.findall(sem_parcela)]
    if not precos and not extras:
        return None
    if re.search(r"\bpix\b", l, re.I):
        extras.insert(0, "💠 Preço no Pix")
    elif re.search(r"[àa] vista", l, re.I):
        extras.insert(0, "💠 Preço à vista")
    if re.search(r"(frete|entrega) gr[aá]tis", l, re.I):
        extras.append("✅ Frete grátis")
    return precos, extras


def ler_mensagem(texto, data_msg):
    url_m = URL_RE.search(texto)
    if not url_m:
        return None, PEDE_LINK
    link = url_m.group(0).rstrip(").,")
    final = resolver(link)
    loja = next((nome for chave, nome in LOJAS if chave in final or chave in link), "Loja")
    titulo, titulo_hist, precos, extras = "", "", [], []
    for linha in texto.replace(url_m.group(0), "").splitlines():
        l = linha.strip()
        if not l:
            continue
        hist = re.search(r"pre[çc]o d[oa] (.+?) variou entre R\$\s*([\d.,]+) e R\$\s*([\d.,]+)", l, re.I)
        rotulo = ROTULO.match(l)
        if rotulo:
            titulo = rotulo.group(1).strip()
        elif hist:   # texto do "Histórico de preços" da Amazon: vira nome do produto + selo curto
            titulo_hist = hist.group(1).strip()
            extras.append(f"📉 Nos últimos 30 dias variou de R$ {hist.group(2).rstrip('.')} "
                          f"a R$ {hist.group(3).rstrip('.')}")
        elif (p := ler_preco(l)):
            precos += p[0]
            extras += p[1]
        else:
            extras.append(("🎟️ " if re.search(r"cupom|c[oó]digo", l, re.I) else "✅ ") + html.escape(l))
    imagem = None
    if loja == "Mercado Livre":
        try:
            t_ml, p_ml, imagem = ler_meli(link)
        except Exception as e:   # o ML pode barrar o servidor do GitHub: aí vale o que você escreveu
            print("Mercado Livre não abriu:", str(e)[:100])
            t_ml, p_ml, imagem = "", None, None
        titulo = titulo or t_ml
        if p_ml and not precos:
            precos = [p_ml]
    if not precos:
        return None, PEDE_PRECO
    titulo = titulo or titulo_hist or titulo_do_link(final)
    if not titulo:
        return None, PEDE_NOME
    d = {"loja": loja, "link": link, "link_previa": previa_do_link(final), "titulo": titulo,
         "preco": min(precos), "preco_antigo": max(precos) if len(precos) > 1 else None, "extras": extras,
         "imagem": imagem}
    o = montar(d)
    if loja == "Amazon":   # a hora vale de quando você viu o preço, não de quando o bot postou
        quando = datetime.fromtimestamp(data_msg, BRT)
        o["selo"] = re.sub(r"🕒 Preço de .*", f"🕒 Preço de {quando:%d/%m} às {quando:%H}h{quando:%M}.", o["selo"])
    return (d, o), None


def juntar(pendente, texto):
    """Resposta a uma pergunta do bot: soma o que faltava à mensagem guardada."""
    if not pendente:
        return texto
    if URL_RE.search(texto) and URL_RE.search(pendente["texto"]):
        return texto                       # veio outro link: é uma oferta nova
    if pendente["erro"] == PEDE_NOME and "\n" not in texto.strip() and not ROTULO.match(texto):
        texto = "produto: " + texto.strip()
    return pendente["texto"] + "\n" + texto


def publicar(tg, destino, d, o, foto=None):
    base = {"chat_id": destino, "parse_mode": "HTML", "reply_markup": botao(o)}
    foto = foto or d.get("imagem")
    if foto:
        return tg._json("sendPhoto", {**base, "photo": foto, "caption": legenda(o)})
    return tg._json("sendMessage", {**base, "text": legenda(o), "link_preview_options": {
        "url": d["link_previa"], "prefer_large_media": True, "show_above_text": True}})


def tratar(tg, m, dono, pendente):
    """Trata uma mensagem do privado. Devolve o que ficou pendente (ou None)."""
    if (m.get("chat") or {}).get("type") != "private":
        return pendente
    de = str(m["from"]["id"])
    resp = lambda txt: tg._json("sendMessage", {"chat_id": m["chat"]["id"], "text": txt,
                                                "reply_to_message_id": m["message_id"]})
    if not dono or de != dono:
        print(f"Mensagem de quem não é o dono: {m['from'].get('first_name')} id={de}")
        if not dono:
            resp(f"Seu id é {de}. (Bot ainda sem dono configurado.)")
        return pendente
    texto = (m.get("text") or m.get("caption") or "").strip()
    if texto.lower() in ("/start", "start"):
        resp("Pronto! Mande o link da oferta com o preço, que eu posto no canal.")
        return pendente
    if texto.lower() in ("cancelar", "cancela", "/cancelar"):
        resp("Ok, esqueci a oferta anterior." if pendente else "Não tinha nada pendente.")
        return None
    foto = m["photo"][-1]["file_id"] if m.get("photo") else (pendente or {}).get("foto")
    inteiro = juntar(pendente, texto)
    if pendente and inteiro == texto:
        foto = m["photo"][-1]["file_id"] if m.get("photo") else None
    teste = inteiro.lower().startswith("teste")
    corpo = re.sub(r"^teste\W*", "", inteiro, flags=re.I) if teste else inteiro
    # a hora do preço é a da mensagem em que ele veio, não a da resposta que completou a oferta
    data = pendente["data"] if pendente and inteiro != texto and pendente["erro"] != PEDE_PRECO else m["date"]
    try:
        r, erro = ler_mensagem(corpo, data)
    except Exception as e:
        resp(f"❓ Deu erro ao ler: {str(e)[:150]}")
        return None
    if erro == PEDE_LINK and not any(ler_preco(l) for l in corpo.splitlines()):
        resp("Mande o link da oferta com o preço, que eu posto no canal.")   # conversa solta: não guarda
        return pendente
    if erro:
        resp("❓ " + erro)
        print("Pergunta:", erro)
        return {"texto": inteiro, "erro": erro, "foto": foto, "data": data}
    d, o = r
    try:
        publicar(tg, m["chat"]["id"] if teste else tg.chat, d, o, foto)
    except Exception as e:
        resp(f"❌ O Telegram recusou o post: {str(e)[:150]}")
        return None
    if not teste:
        resp("✅ Postado no canal.")
    print("Processado:", "teste" if teste else "postado", o["titulo"][:60])
    return None


def main():
    cfg = carregar_chaves()
    dono = str(cfg.get("TELEGRAM_DONO", "")).strip()
    tg = Telegram(cfg["TELEGRAM_TOKEN"], cfg["TELEGRAM_CANAL"])
    pendente = json.loads(PENDENTE.read_text(encoding="utf-8")) if PENDENTE.exists() else None
    if pendente and time.time() - pendente["data"] > 86400:
        pendente = None                    # pergunta de ontem não gruda numa oferta de hoje
    offset, fim = None, 0
    while True:
        pedido = {"timeout": 50 if fim else 0, "allowed_updates": ["message"]}
        if offset:
            pedido["offset"] = offset      # confirma ao Telegram o que já foi tratado
        novas = tg._json("getUpdates", pedido)
        for u in novas:
            offset = u["update_id"] + 1
            # confirma antes de postar: se algo cair no meio, não posta duas vezes
            tg._json("getUpdates", {"offset": offset, "timeout": 0, "limit": 1, "allowed_updates": ["message"]})
            if u.get("message"):
                pendente = tratar(tg, u["message"], dono, pendente)
        if novas:
            fim = time.time() + ESPERA_S if pendente else 0
        if not novas and not fim:
            print("Nenhuma mensagem nova.")
        if not pendente or time.time() >= fim:
            break
    PENDENTE.parent.mkdir(exist_ok=True)
    if pendente:
        PENDENTE.write_text(json.dumps(pendente, ensure_ascii=False), encoding="utf-8")
    else:
        PENDENTE.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
