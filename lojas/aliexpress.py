"""AliExpress Afiliados (Open Platform, gateway /sync).

Teste direto:  python lojas/aliexpress.py "fone bluetooth"
"""
import hashlib, hmac, json, random, re, sys, time, urllib.parse, urllib.request, urllib.error

URL = "https://api-sg.aliexpress.com/sync"
APROVACAO_MIN = 90   # % de avaliações positivas
VENDAS_MIN = 20
ESPERAS = (1.5, 2.5, 4, 6, 10)   # segundos entre tentativas quando o AliExpress recusa por excesso de pedidos


class AliExpress:
    def __init__(self, cfg):
        self.key = cfg.get("ALIEXPRESS_APP_KEY", "")
        self.secret = cfg.get("ALIEXPRESS_APP_SECRET", "")
        self.tracking = cfg.get("ALIEXPRESS_TRACKING_ID", "")
        if not (self.key and self.secret and self.tracking):
            raise LookupError("sem chaves")

    def chamar(self, metodo, params):
        """O limite é ~1 pedido por segundo, somando os dois bots (mesma chave): se recusar, espera e repete.
        Sem isso o link curto falhava em ~1 de cada 10 posts e saía o link enorme (22/12/2026)."""
        for espera in ESPERAS:
            try:
                return self._chamar(metodo, params)
            except RuntimeError as e:
                if "ApiCallLimit" not in str(e):
                    raise
                time.sleep(espera + random.random())
        return self._chamar(metodo, params)

    def _chamar(self, metodo, params):
        p = {"app_key": self.key, "sign_method": "sha256", "timestamp": str(int(time.time() * 1000)),
             "method": metodo, "format": "json", "v": "2.0", **{k: str(v) for k, v in params.items()}}
        texto = "".join(k + p[k] for k in sorted(p))
        p["sign"] = hmac.new(self.secret.encode(), texto.encode(), hashlib.sha256).hexdigest().upper()
        try:
            r = json.load(urllib.request.urlopen(URL, urllib.parse.urlencode(p).encode(), timeout=30))
        except urllib.error.HTTPError as e:
            raise RuntimeError(f"HTTP {e.code}: {e.read().decode()[:300]}")
        if "error_response" in r:
            raise RuntimeError("AliExpress: " + json.dumps(r["error_response"], ensure_ascii=False)[:300])
        return r

    def buscar(self, palavras, qtd=30):
        r = self.chamar("aliexpress.affiliate.product.query", {
            "keywords": palavras, "target_currency": "BRL", "target_language": "PT",
            "ship_to_country": "BR", "tracking_id": self.tracking, "page_size": qtd,
            "page_no": 1, "sort": "LAST_VOLUME_DESC"})
        res = r.get("aliexpress_affiliate_product_query_response", {}).get("resp_result", {})
        if str(res.get("resp_code")) == "405":      # "The result is empty": nada achado
            return []
        if str(res.get("resp_code", "200")) != "200":
            raise RuntimeError(f"AliExpress: {res.get('resp_code')} {res.get('resp_msg')}")
        itens = ((res.get("result") or {}).get("products") or {}).get("product") or []
        return [o for o in map(padronizar, itens) if o]

    def encurtar(self, o):
        """Troca o link enorme da busca pelo link curto oficial (s.click.aliexpress.com/e/_...),
        com o mesmo tracking de afiliado. Se falhar, fica o longo (que também é válido)."""
        try:
            r = self.chamar("aliexpress.affiliate.link.generate", {
                "promotion_link_type": 0, "tracking_id": self.tracking,
                "source_values": f"https://www.aliexpress.com/item/{o['id'].split(':', 1)[1]}.html"})
            res = r["aliexpress_affiliate_link_generate_response"]["resp_result"]
            curto = res["result"]["promotion_links"]["promotion_link"][0]["promotion_link"]
            if curto.startswith("https://s.click.aliexpress.com/"):
                o["link"] = curto
        except Exception as e:
            print("AliExpress: link curto falhou, vai o longo:", str(e)[:150])


def _num(v):
    try:
        return float(str(v).replace("%", "").replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


def _cupom(p):
    """promo_code_info -> '🎟️ Cupom CODIGO: R$ 7,50 off acima de R$ 103,10' (só se ainda valer)."""
    info = p.get("promo_code_info")
    if isinstance(info, list):
        info = info[0] if info else None
    if not isinstance(info, dict) or not info.get("promo_code"):
        return None
    fim = str(info.get("code_availabletime_end", ""))[:10]
    if fim and fim < time.strftime("%Y-%m-%d"):
        return None
    reais = lambda v: f"R$ {float(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    valor = re.search(r"get\s+BRL\s*([\d.]+)\s*off", str(info.get("code_value", "")), re.I)
    txt = f"🎟️ Cupom <code>{info['promo_code']}</code>"
    if valor:
        txt += f": {reais(valor.group(1))} off"
        if _num(info.get("code_mini_spend")):
            txt += f" acima de {reais(info['code_mini_spend'])}"
    return txt


def padronizar(p):
    preco = _num(p.get("target_sale_price"))
    if not preco or not p.get("promotion_link"):
        return None
    if _num(p.get("evaluate_rate")) < APROVACAO_MIN or _num(p.get("lastest_volume")) < VENDAS_MIN:
        return None
    antigo = _num(p.get("target_original_price")) or None
    vendas = int(_num(p.get("lastest_volume")))
    return {
        "vendas": vendas,
        "nota": f"⭐ {round(_num(p.get('evaluate_rate')))}% de aprovação · {vendas:,} vendidos".replace(",", "."),
        "loja": "AliExpress",
        "id": f"ali:{p['product_id']}",
        "titulo": p.get("product_title", ""),
        "imagem": p.get("product_main_image_url"),
        "preco": preco,
        "preco_antigo": antigo,
        "desconto": int(_num(p.get("discount"))),
        "disponivel": "",
        "link": p["promotion_link"],
        "cupom": _cupom(p),
        "aviso": "🌎 Importado: impostos podem ser somados no pagamento.",
    }


if __name__ == "__main__":
    import os
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from bot import carregar_chaves
    termo = sys.argv[1] if len(sys.argv) > 1 else "fone bluetooth"
    ofertas = AliExpress(carregar_chaves()).buscar(termo)
    print(f"{len(ofertas)} produtos bons para '{termo}':")
    for o in ofertas[:10]:
        print(f"- {o['desconto']:>3}% | R$ {o['preco']:>8} (antes {o['preco_antigo']}) | cupom: {bool(o['cupom'])} | {o['titulo'][:55]}")
