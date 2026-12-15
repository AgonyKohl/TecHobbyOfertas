"""Diz se dois produtos são "muito parecidos", mesmo em anúncios, vendedores ou lojas diferentes.

É parecido quando:
  1) é o mesmo tipo de produto e da mesma marca (dois fones QCY); ou
  2) é o mesmo tipo e boa parte das palavras do título é igual (cópias sem marca); ou
  3) os títulos são quase idênticos, qualquer que seja o tipo.
Marcas diferentes e conhecidas nunca são parecidas (fone JBL x fone QCY).
"""
import re, unicodedata

# o tipo é o que aparece PRIMEIRO no título ("Case para controle" é acessório, não controle)
TIPOS = [("acessorio", r"\bcapa\b|\bcase\b|estojo|bolsa|suporte|pelicula|protetor|grip|kit de limpeza"),
         ("fone", r"\bfone|headphone|earbud|\btws\b|airpods|\bbuds\b"), ("headset", r"headset"),
         ("teclado", r"teclado"), ("mousepad", r"mouse ?pad"), ("mouse", r"\bmouse\b"),
         ("ssd", r"\bssd\b|nvme"), ("hd", r"hd externo|disco rigido|\bhdd\b"), ("pendrive", r"pen ?drive"),
         ("cartao", r"cartao de memoria|micro ?sd"),
         ("powerbank", r"power ?bank|bateria portatil|carregador portatil"), ("carregador", r"carregador"),
         ("cabo", r"\bcabo\b"), ("hub", r"\bhub\b|\bdock\b"),
         ("smartwatch", r"smart ?watch|smartband|relogio inteligente|pulseira inteligente"),
         ("caixa de som", r"caixa de som|soundbar|\bspeaker\b"), ("echo", r"\becho\b|alexa"),
         ("casa inteligente", r"lampada inteligente|tomada inteligente|smart plug|interruptor inteligente"),
         ("camera", r"webcam|camera"), ("roteador", r"roteador|repetidor|\bmesh\b|access point"),
         ("placa de video", r"placa de video|\brtx\b|\bgtx\b|radeon|\brx \d{3,4}"),
         ("processador", r"processador|\bryzen\b|core i\d|core ultra"),
         ("memoria", r"memoria ram|memoria ddr|\bddr[345]\b"), ("fonte", r"\bfonte\b"),
         ("gabinete", r"gabinete"), ("monitor", r"monitor"), ("placa mae", r"placa mae|motherboard"),
         ("cooler", r"cooler|ventoinha"), ("controle", r"controle|joystick|gamepad"),
         ("console", r"console|steam deck|nintendo switch|playstation 5|\bps5\b|xbox series|video ?game"),
         ("microfone", r"microfone"), ("tablet", r"tablet|\bipad\b|kindle|e ?reader"),
         ("notebook", r"notebook|laptop|chromebook"), ("tv box", r"tv box|chromecast|fire tv|tv stick"),
         ("projetor", r"projetor"), ("cadeira", r"cadeira"), ("energia", r"nobreak|estabilizador|filtro de linha")]
MARCAS = ["logitech", "razer", "hyperx", "redragon", "corsair", "steelseries", "havit", "fortrek", "jbl", "sony",
          "samsung", "xiaomi", "redmi", "haylou", "qcy", "edifier", "anker", "soundcore", "baseus", "ugreen",
          "kingston", "sandisk", "western digital", "wd", "crucial", "adata", "xpg", "lexar", "seagate",
          "asus", "gigabyte", "msi", "acer", "lenovo", "dell", "lg", "aoc", "philips", "amd", "intel", "nvidia",
          "tp link", "intelbras", "positivo", "multilaser", "apple", "amazon", "nintendo", "microsoft", "xbox",
          "8bitdo", "gamesir", "anbernic", "miyoo", "powkiddy", "retroid", "rise mode", "gamemax",
          "cooler master", "deepcool", "lian li", "thermaltake", "nzxt", "aigo", "pcyes", "mancer", "husky",
          "tgt", "galax", "pny", "zotac", "sapphire", "powercolor", "asrock", "biostar", "teamgroup", "netac",
          "kz", "tozo", "jabra", "motorola", "realme", "amazfit", "huawei", "mibro", "kieslect", "fifine",
          "maono", "elgato", "tapo", "positivo casa inteligente", "geonav", "pisen", "mondial", "elg"]
MESMA_MARCA = {"wd": "western digital", "redmi": "xiaomi", "xpg": "adata", "xbox": "microsoft",
               "soundcore": "anker", "tapo": "tp link", "positivo casa inteligente": "positivo"}
VAZIAS = set("de da do das dos e em a o as os com para por sem ao na no um uma novo nova pro mini plus max "
             "original lancamento gamer rgb led alta alto qualidade profissional ideal portatil fio wireless "
             "bluetooth usb tipo c preto preta branco branca cor envio brasil oficial garantia".split())
IGUAL_MESMO_TIPO = 0.5     # metade das palavras do título mais curto
IGUAL_QUALQUER = 0.7


def limpar(t):
    t = unicodedata.normalize("NFKD", t.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9.]+", " ", t).strip()


def tipo(titulo):
    t = limpar(titulo)
    achados = [(m.start(), nome) for nome, rx in TIPOS if (m := re.search(rx, t))]
    if not achados:
        return ""
    nome = min(achados)[1]
    if nome == "controle" and re.search(r"controle remoto", t):
        return ""
    if nome == "carregador" and re.search(r"power ?bank|carregador portatil|bateria portatil", t):
        return "powerbank"
    return nome


def marca(titulo):
    t = f" {limpar(titulo)} "
    m = min(((t.find(f" {x} "), x) for x in MARCAS if f" {x} " in t), default=None)
    return MESMA_MARCA.get(m[1], m[1]) if m else ""


def palavras(titulo):
    return {p for p in limpar(titulo).split() if len(p) > 1 and p not in VAZIAS}


def mesmo_produto(a, b):
    """Mais estrito que parecidos(): o mesmo item (mesmo modelo), não só a mesma marca."""
    pa, pb = palavras(a), palavras(b)
    return bool(pa and pb) and len(pa & pb) / min(len(pa), len(pb)) >= IGUAL_QUALQUER


def parecidos(a, b):
    ma, mb = marca(a), marca(b)
    if ma and mb and ma != mb:
        return False
    ta, tb = tipo(a), tipo(b)
    if ta and ta == tb and ma and ma == mb:
        return True
    pa, pb = palavras(a), palavras(b)
    if not pa or not pb:
        return False
    comum = len(pa & pb) / min(len(pa), len(pb))
    return comum >= (IGUAL_MESMO_TIPO if ta and ta == tb else IGUAL_QUALQUER)
