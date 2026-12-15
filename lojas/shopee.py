"""Shopee Afiliados (Open API GraphQL, Brasil).

Teste direto:  python lojas/shopee.py "fone bluetooth"
Ver campos:    python lojas/shopee.py --campos
"""
import hashlib, json, sys, time, urllib.request, urllib.error

URL = "https://open-api.affiliate.shopee.com.br/graphql"
NOTA_MIN = 4.5      # estrelas
VENDAS_MIN = 20
TENTATIVAS = 6       # o servidor da Shopee responde "System Error" ao acaso (perto de metade das vezes)
CAMPOS = ("itemId productName price priceMin priceMax priceDiscountRate imageUrl offerLink "
          "productLink ratingStar sales shopName periodEndTime")


class Shopee:
    def __init__(self, cfg):
        self.id = cfg.get("SHOPEE_APP_ID", "")
        self.secret = cfg.get("SHOPEE_SECRET", "")
        if not (self.id and self.secret):
            raise LookupError("sem chaves")

    def gql(self, query):
        for n in range(TENTATIVAS):
            try:
                return self._gql(query)
            except RuntimeError as e:
                if "10000" not in str(e) or n == TENTATIVAS - 1:
                    raise              # chave errada, limite etc.: não adianta insistir
                time.sleep(2)

    def _gql(self, query):
        corpo = json.dumps({"query": query, "variables": {}}, separators=(",", ":"))
        ts = str(int(time.time()))
        assinatura = hashlib.sha256((self.id + ts + corpo + self.secret).encode()).hexdigest()
        req = urllib.request.Request(URL, corpo.encode(), {
            "Content-Type": "application/json",
            "Authorization": f"SHA256 Credential={self.id}, Timestamp={ts}, Signature={assinatura}"})
        try:
            r = json.load(urllib.request.urlopen(req, timeout=30))
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"HTTP {e.code}: {e.read().decode()[:300]}")
        if r.get("errors"):
            raise RuntimeError("Shopee: " + str(r["errors"][0].get("message"))[:300])
        return r["data"]

    def buscar(self, palavras, qtd=30):
        q = ("{productOfferV2(keyword:%s, sortType:2, page:1, limit:%d){nodes{%s}}}"
             % (json.dumps(palavras, ensure_ascii=False), qtd, CAMPOS))
        nos = self.gql(q)["productOfferV2"]["nodes"] or []
        return [o for o in map(padronizar, nos) if o]


def padronizar(n):
    try:
        preco = float(n.get("priceMin") or n["price"])
    except (KeyError, TypeError, ValueError):
        return None
    if float(n.get("ratingStar") or 0) < NOTA_MIN or int(n.get("sales") or 0) < VENDAS_MIN:
        return None
    desc = int(float(n.get("priceDiscountRate") or 0))
    return {
        "loja": "Shopee",
        "id": f"shp:{n['itemId']}",
        "titulo": n.get("productName", ""),
        "imagem": n.get("imageUrl"),
        "preco": preco,
        "preco_antigo": round(preco / (1 - desc / 100), 2) if 0 < desc < 100 else None,
        "desconto": desc,
        "disponivel": "",
        "a_partir": float(n.get("priceMax") or preco) > preco,
        "vendas": int(n.get("sales") or 0),
        "nota": (f"⭐ {float(n['ratingStar']):.1f}".replace(".", ",")
                 + f" · {int(n['sales']):,} vendidos".replace(",", ".")),
        "link": n["offerLink"],
    }


if __name__ == "__main__":
    import os
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from bot import carregar_chaves
    s = Shopee(carregar_chaves())
    if sys.argv[1:2] == ["--campos"]:
        d = s.gql('{__type(name:"ProductOfferV2"){fields{name}}}')
        print(", ".join(f["name"] for f in d["__type"]["fields"]))
        sys.exit()
    termo = sys.argv[1] if len(sys.argv) > 1 else "fone bluetooth"
    ofertas = s.buscar(termo)
    print(f"{len(ofertas)} produtos bons para '{termo}':")
    for o in ofertas[:10]:
        print(f"- {o['desconto']:>3}% | R$ {o['preco']:>8} | {o['titulo'][:60]}")
