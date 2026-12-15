"""Bot de ofertas do TecHobby (Telegram). Copiado do bot do Sleeping Cappuccino em 15/12/2026.

Uso:
  python bot.py                 uma rodada: busca nas lojas liberadas, filtra e posta no canal
  python bot.py --simular       igual, mas só mostra o que postaria (não posta nada)
  python bot.py --exemplo FOTO  posta um post de exemplo (marcado como exemplo) no canal

Chaves: variáveis de ambiente (GitHub Secrets) ou, neste PC, o CHAVES-SECRETAS.txt.
Loja sem chave ou sem acesso é pulada sozinha: o bot fica "em espera" até liberar.
"""
import json, os, re, statistics, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

PASTA = Path(__file__).resolve().parent
sys.path.insert(0, str(PASTA))
from telegram import Telegram, na  # noqa: E402
from similar import marca, mesmo_produto, parecidos, tipo  # noqa: E402

# ---------------- regras (ajustáveis) ----------------
POSTS_POR_RODADA = 1          # 10 rodadas por dia = 10 posts
TERMOS_POR_RODADA = 4         # termos buscados em cada loja por rodada
DESCONTO_MIN = 15             # % mínimo de desconto anunciado pela loja (eletrônico raramente cai 20%)
NAO_REPETIR_DIAS = 7          # o mesmo produto não volta antes disso
SIMILAR_HORAS = 72            # produto muito parecido (outro anúncio ou vendedor) com queda real de preço
SIMILAR_DIAS_ACHADO = 15      # o mesmo produto sem queda medida ("achado") só volta depois disso
TIPO_HORAS = 24               # mesmo tipo (fone, ssd, controle...) só volta depois disso
TOLERANCIA_HIST = 1.03        # só posta se o preço estiver até 3% do menor dos últimos 30 dias
PRECO_MIN = 50                # abaixo disso é cabinho e afins (comissão irrisória)
VAGA_POR_DIA = {"Shopee": "shp:", "AliExpress": "ali:"}   # cada uma tem ao menos 1 post por dia; o resto é disputa
DESCONTO_INFLADO = {"AliExpress", "Shopee"}   # lojas cujo "preço antigo" é sempre inflado
QUEDA_MIN = 10                # % de queda real (medida pelo bot) para virar oferta
RELEVANTE = re.compile(
    r"fone|headset|headphone|earbud|\btws\b|teclado|mouse|\bssd\b|nvme|hd externo|pen ?drive|micro ?sd|"
    r"cart[aã]o de mem|carregador|power ?bank|\bhub\b|dock|smart ?watch|smartband|rel[oó]gio inteligente|"
    r"caixa de som|soundbar|\becho\b|alexa|inteligente|smart plug|webcam|c[aâ]mera|roteador|repetidor|mesh|"
    r"wi-?fi|placa de v[ií]deo|\brtx\b|\bgtx\b|radeon|processador|ryzen|core i\d|core ultra|mem[oó]ria|"
    r"\bddr[345]\b|\bfonte\b|gabinete|monitor|placa[- ]m[aã]e|cooler|ventoinha|controle|joystick|gamepad|"
    r"console|nintendo|playstation|\bps[45]\b|xbox|steam deck|retr[oô]|anbernic|miyoo|8bitdo|microfone|"
    r"tablet|kindle|notebook|chromecast|fire tv|tv box|projetor|cadeira gamer|nobreak|filtro de linha", re.I)
# SSD/pendrive/cartão de vários TB por preço de banana em loja chinesa = capacidade falsa (golpe clássico)
ARMAZENAMENTO = re.compile(r"\bssd\b|nvme|pen ?drive|micro ?sd|cart[aã]o de mem|hd externo", re.I)
REAIS_POR_TB = 150            # abaixo disso por TB, na Shopee/AliExpress, é suspeito
# console/portátil com "10.000 jogos" (R36S e afins): o usuário liberou em 15/12/2026. True = volta a cortar
FILTRAR_JOGOS = False
JOGOS_PIRATAS = re.compile(r"\d[\d.]{2,}\s*(mil\s*)?(jogos|games)|mil jogos|jogos (inclusos|embutidos|pr[eé]-?instalados)|"
                           r"game ?stick|\b\d+\s?mil\b.*(console|controle|joystick|video ?game)|"
                           r"(console|joystick|video ?game).*\b\d+\s?mil\b", re.I)
EXCLUIR = re.compile(r"capinha|capa (para|de) (celular|iphone|galaxy|redmi|motorola)|pel[ií]cula|camiseta|adesivo|"
                     r"chaveiro|quadro|p[oô]ster|fantasia|caneca|pel[uú]cia|boneco|funko|lembrancinha|personalizad|"
                     r"estampad|usado|recondicionad|seminovo|vitrine|refurb|controle remoto|skin para|"
                     r"substitui[cç][aã]o|reposi[cç][aã]o|pe[cç]a de|adaptador|transmissor|receptor|riser|"
                     r"kit gamer celular|mobilador", re.I)


def suspeito(o):
    """Capacidade falsa (armazenamento) ou, se ligado, console com jogos embutidos."""
    t = o["titulo"]
    if FILTRAR_JOGOS and JOGOS_PIRATAS.search(t):
        return True
    if o["loja"] in DESCONTO_INFLADO and ARMAZENAMENTO.search(t):
        tb = re.search(r"(\d+)\s?tb\b", t, re.I)
        if tb and float(o["preco"]) < REAIS_POR_TB * int(tb.group(1)):
            return True
    return False

ESTADO = PASTA / "estado"
BRT = timezone(timedelta(hours=-3))
CAMPOS = ["TELEGRAM_TOKEN", "TELEGRAM_CANAL", "TELEGRAM_DONO", "AMAZON_CREDENTIAL_ID", "AMAZON_CREDENTIAL_SECRET",
          "AMAZON_VERSION", "AMAZON_TAG", "SHOPEE_APP_ID", "SHOPEE_SECRET",
          "ALIEXPRESS_APP_KEY", "ALIEXPRESS_APP_SECRET", "ALIEXPRESS_TRACKING_ID"]


def carregar_chaves():
    cfg = {}
    arq = PASTA / "CHAVES-SECRETAS.txt"
    if arq.exists():
        for l in arq.read_text(encoding="utf-8").splitlines():
            l = l.strip()
            if l and not l.startswith("#") and "=" in l:
                k, v = l.split("=", 1)
                cfg[k.strip()] = v.strip()
    for k in CAMPOS:                      # GitHub Secrets têm prioridade
        if os.environ.get(k):
            cfg[k] = os.environ[k].strip()
    # aceita o canal colado como link (https://t.me/Nome) e transforma em @Nome
    m = re.match(r"(?:https?://)?t\.me/([A-Za-z0-9_]+)/?$", cfg.get("TELEGRAM_CANAL", ""))
    if m:
        cfg["TELEGRAM_CANAL"] = "@" + m.group(1)
    return cfg


def ler(nome, padrao):
    p = ESTADO / nome
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else padrao


def gravar(nome, dados):
    ESTADO.mkdir(exist_ok=True)
    (ESTADO / nome).write_text(json.dumps(dados, ensure_ascii=False, indent=0), encoding="utf-8")


def abrir_lojas(cfg):
    from lojas.amazon import Amazon
    from lojas.shopee import Shopee
    from lojas.aliexpress import AliExpress
    lojas = []
    for nome, classe in [("Amazon", Amazon), ("Shopee", Shopee), ("AliExpress", AliExpress)]:
        try:
            lojas.append((nome, classe(cfg)))
        except (LookupError, KeyError):
            print(f"{nome}: sem chaves, em espera")
        except NotImplementedError as e:
            print(f"{nome}: {e}")
    return lojas


def proximos_termos(estado):
    termos = [l.strip() for l in (PASTA / "termos.txt").read_text(encoding="utf-8").splitlines()
              if l.strip() and not l.startswith("#")]
    i = estado.get("rodizio", 0) % len(termos)
    estado["rodizio"] = i + TERMOS_POR_RODADA
    return [termos[(i + k) % len(termos)] for k in range(TERMOS_POR_RODADA)]


def priorizar(ofertas, recentes, hoje):
    """Loja com vaga reservada que ainda não postou hoje passa na frente (a ordem interna não muda).
    Se ela não tiver nada bom na rodada, a outra entra e a vaga fica para a próxima rodada."""
    dia = lambda t: datetime.fromtimestamp(t, BRT).strftime("%Y-%m-%d")
    ja = {r[1][:4] for r in recentes if dia(r[0]) == hoje}
    faltam = {loja for loja, prefixo in VAGA_POR_DIA.items() if prefixo not in ja}
    return sorted(ofertas, key=lambda o: o["loja"] not in faltam)


def rodada(simular=False):
    cfg = carregar_chaves()
    estado = ler("estado.json", {})
    postados = ler("postados.json", {})
    hist = ler("historico.json", {})
    recentes = ler("recentes.json", [])    # [hora, id, título] do que saiu nos últimos dias
    agora = time.time()
    recentes = [r for r in recentes if r[0] > agora - 30 * 86400]
    hoje = datetime.now(BRT).strftime("%Y-%m-%d")
    lojas = abrir_lojas(cfg)
    if not lojas:
        print("Nenhuma loja liberada ainda. Nada a fazer.")
        return
    termos = proximos_termos(estado)
    candidatas = {}
    for nome, loja in lojas:
        for termo in termos:
            try:
                for o in loja.buscar(termo):
                    candidatas[o["id"]] = {**o, "termo": termo}
            except Exception as e:  # uma loja com problema não derruba as outras
                print(f"{nome} '{termo}': {str(e)[:200]}")
                break
            time.sleep(1.1)  # limite de 1 consulta/s
    limite_hist = (datetime.now(BRT) - timedelta(days=30)).strftime("%Y-%m-%d")
    limite_rep = time.time() - NAO_REPETIR_DIAS * 86400
    boas, achados = [], []
    for oid, o in candidatas.items():
        anteriores = [p for p in hist.get(oid, []) if p[0] >= limite_hist and p[0] != hoje]
        hist[oid] = anteriores + [[hoje, float(o["preco"])]]
        preco = float(o["preco"])
        if "OUT_OF_STOCK" in str(o.get("disponivel", "")).upper() or preco < PRECO_MIN:
            continue
        if not RELEVANTE.search(o["titulo"]) or EXCLUIR.search(o["titulo"]):
            continue
        if suspeito(o):
            continue
        if postados.get(oid, 0) > limite_rep:
            continue
        if anteriores and preco > min(p[1] for p in anteriores) * TOLERANCIA_HIST:
            continue                       # já esteve mais barato: desconto suspeito
        if o["loja"] in DESCONTO_INFLADO:
            # o "de R$" dessas lojas é inflado: só vale a queda medida pelo próprio bot
            o["desconto"], o["preco_antigo"] = 0, None
            if len(anteriores) >= 3:
                normal = statistics.median(p[1] for p in anteriores)
                queda = round((1 - preco / normal) * 100)
                if queda >= QUEDA_MIN:
                    o["desconto"], o["preco_antigo"] = queda, normal
                    o["selo"] = f"📉 {queda}% abaixo do preço normal (acompanhamos há {len(anteriores)} dias)"
            if not o["desconto"]:
                achados.append(o)          # produto bom, sem queda medida: "achado"
                continue
        elif (o.get("desconto") or 0) < DESCONTO_MIN:
            continue
        elif len(anteriores) >= 3:
            o["selo"] = "📉 Menor preço dos últimos 30 dias"
        boas.append(o)
    boas.sort(key=lambda o: (o["desconto"] + (5 if o.get("cupom") else 0)), reverse=True)  # cupom vale +5
    # marca conhecida primeiro (loja chinesa tem muito genérico duvidoso), depois cupom, depois vendas
    achados.sort(key=lambda o: (bool(marca(o["titulo"])), bool(o.get("cupom")), o.get("vendas", 0)), reverse=True)
    for o in achados:
        o["topo"] = f"⭐ Achado {na(o['loja'])}"
    print(f"{len(candidatas)} produtos vistos, {len(boas)} ofertas e {len(achados)} achados passaram nos filtros")
    boas += achados                        # achado só entra se faltar oferta de verdade
    boas = priorizar(boas, recentes, hoje)
    tg = Telegram(cfg["TELEGRAM_TOKEN"], cfg["TELEGRAM_CANAL"])
    feitos, erros = 0, []
    for o in boas:
        if feitos >= POSTS_POR_RODADA or len(erros) >= 3:
            break
        igual = next((r for r in recentes if (r[0] > agora - SIMILAR_HORAS * 3600 and parecidos(o["titulo"], r[2]))
                      or (not o.get("desconto") and r[0] > agora - SIMILAR_DIAS_ACHADO * 86400
                          and mesmo_produto(o["titulo"], r[2]))), None)
        if igual:
            print("Pulado (repetido):", o["titulo"][:50], "~", igual[2][:50])
            continue
        t = tipo(o["titulo"])
        if t and any(r[0] > agora - TIPO_HORAS * 3600 and tipo(r[2]) == t for r in recentes):
            print(f"Pulado (já saiu {t} em menos de {TIPO_HORAS} h):", o["titulo"][:60])
            continue
        o["tags"] = [o["loja"].lower()]
        loja = dict(lojas).get(o["loja"])
        if hasattr(loja, "encurtar"):
            loja.encurtar(o)
        if simular:
            print("POSTARIA:", o["desconto"], "%", o["preco"], o["titulo"][:70])
            feitos += 1
            recentes.append([time.time(), o["id"], o["titulo"]])
            continue
        try:
            tg.postar(o)
        except Exception as e:  # um post recusado não pode travar o bot: tenta o próximo
            erros.append(f"{o['id']}: {str(e)[:200]}")
            print("Falhou:", erros[-1])
            continue
        feitos += 1
        postados[oid_ := o["id"]] = time.time()
        recentes.append([time.time(), oid_, o["titulo"]])
        print("Postado:", oid_, o["titulo"][:70])
    if not simular:
        gravar("estado.json", estado)
        gravar("postados.json", {k: v for k, v in postados.items() if v > time.time() - 90 * 86400})
        gravar("historico.json", hist)
        gravar("recentes.json", recentes)
    if erros and not feitos:
        sys.exit("Nenhum post saiu: " + " | ".join(erros))   # fica vermelho no GitHub, mas com o estado salvo


def exemplo(foto):
    cfg = carregar_chaves()
    o = {"loja": "Amazon", "titulo": "Controle sem fio 8BitDo Ultimate 2C para PC e Android",
         "preco": 189.90, "preco_antigo": 249.90, "desconto": 24,
         "selo": "📉 Menor preço dos últimos 30 dias",
         "link": "https://www.amazon.com.br/", "tags": ["controle", "amazon"]}
    r = Telegram(cfg["TELEGRAM_TOKEN"], cfg["TELEGRAM_CANAL"]).postar(o, exemplo=True, imagem_local=foto)
    print("Exemplo postado, mensagem nº", r["message_id"])


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--exemplo"]:
        exemplo(a[1])
    else:
        rodada(simular="--simular" in a)
