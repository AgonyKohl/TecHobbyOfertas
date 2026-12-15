"""Amazon Creators API (Brasil). Busca produtos e devolve ofertas padronizadas.

Uso direto (teste):  python -I lojas/amazon.py "fone bluetooth"
"""
import json, sys, time, urllib.request, urllib.error
from pathlib import Path

PASTA = Path(__file__).resolve().parent.parent
TOKEN_URL = {"3.1": "https://api.amazon.com/auth/o2/token",
             "3.2": "https://api.amazon.co.uk/auth/o2/token",
             "3.3": "https://api.amazon.co.jp/auth/o2/token"}
API = "https://creatorsapi.amazon/catalog/v1"
MARKET = "www.amazon.com.br"
RECURSOS = ["itemInfo.title", "images.primary.large",
            "offersV2.listings.price", "offersV2.listings.availability"]


def ler_chaves():
    cfg = {}
    for l in open(PASTA / "CHAVES-SECRETAS.txt", encoding="utf-8"):
        l = l.strip()
        if l and not l.startswith("#") and "=" in l:
            k, v = l.split("=", 1)
            cfg[k.strip()] = v.strip()
    return cfg


def _post(url, corpo, headers):
    req = urllib.request.Request(url, data=json.dumps(corpo).encode(),
                                 headers={"Content-Type": "application/json", **headers})
    try:
        return json.load(urllib.request.urlopen(req, timeout=30))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code} em {url}: {e.read().decode()[:400]}")


class Amazon:
    def __init__(self, cfg=None):
        cfg = cfg or ler_chaves()
        self.id = cfg["AMAZON_CREDENTIAL_ID"]
        self.secret = cfg["AMAZON_CREDENTIAL_SECRET"]
        self.tag = cfg["AMAZON_TAG"]
        versao = cfg.get("AMAZON_VERSION", "3.1").lower().lstrip("v")
        self.token_url = TOKEN_URL.get(versao, TOKEN_URL["3.1"])
        self._token, self._expira = None, 0

    def token(self):
        if time.time() > self._expira - 60:
            r = _post(self.token_url, {"grant_type": "client_credentials",
                                       "client_id": self.id, "client_secret": self.secret,
                                       "scope": "creatorsapi::default"}, {})
            self._token = r["access_token"]
            self._expira = time.time() + int(r.get("expires_in", 3600))
        return self._token

    def _chamar(self, operacao, corpo):
        corpo = {"partnerTag": self.tag, "marketplace": MARKET, "resources": RECURSOS, **corpo}
        return _post(f"{API}/{operacao}", corpo,
                     {"Authorization": f"Bearer {self.token()}", "x-marketplace": MARKET})

    def buscar(self, palavras, indice="All", qtd=10, pagina=1):
        r = self._chamar("searchItems", {"keywords": palavras, "searchIndex": indice,
                                         "itemCount": qtd, "itemPage": pagina})
        return [o for o in map(padronizar, r.get("searchResult", {}).get("items", [])) if o]

    def detalhes(self, asins):
        r = self._chamar("getItems", {"itemIds": list(asins)[:10]})
        return [o for o in map(padronizar, r.get("itemResults", {}).get("items", [])) if o]


def padronizar(item):
    """Item da API -> dicionário padrão do bot (igual para todas as lojas)."""
    try:
        listagem = item["offersV2"]["listings"][0]
        preco = listagem["price"]
    except (KeyError, IndexError, TypeError):
        return None
    eco = preco.get("savings") or {}
    base = (preco.get("savingBasis") or {}).get("money", {}).get("amount")
    return {
        "loja": "Amazon",
        "id": "amz:" + item["asin"],
        "titulo": item.get("itemInfo", {}).get("title", {}).get("displayValue", ""),
        "imagem": item.get("images", {}).get("primary", {}).get("large", {}).get("url"),
        "preco": preco["money"]["amount"],
        "preco_antigo": base,
        "desconto": eco.get("percentage") or 0,
        "disponivel": (listagem.get("availability") or {}).get("type", ""),
        "link": item["detailPageURL"],
    }


if __name__ == "__main__":
    termo = sys.argv[1] if len(sys.argv) > 1 else "fone bluetooth"
    ofertas = Amazon().buscar(termo, qtd=10)
    print(f"{len(ofertas)} produtos com preço para '{termo}':")
    for o in ofertas:
        print(f"- {o['desconto']:>3}% | R$ {o['preco']:>8} (antes {o['preco_antigo']}) | {o['disponivel']} | {o['titulo'][:60]}")
