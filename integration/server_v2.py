"""Read-only Amazon Spain MCP; parser design adapted from rigwild/justinritchie mcp-server-amazon (MIT).
Uses user-authorized Cookie-Editor JSON, never writes it. Optional sandboxed public-page rendering; no checkout automation.
"""
import os,json,re,math,hmac,logging,time,threading,copy,asyncio
from collections import OrderedDict
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from cart_snapshot import read_snapshot
from account_browser import read_cart as browser_read_cart
from http.cookiejar import Cookie,CookieJar
from urllib.parse import urljoin,urlsplit,urlencode
from typing import Any
import httpx,uvicorn
from bs4 import BeautifulSoup
from mcp.server.fastmcp import FastMCP
from starlette.responses import JSONResponse

BASE="https://www.amazon.es"
COOKIE_FILE=Path(os.getenv("AMAZON_CREDENTIALS","/credentials/amazon-es.json"))
TOKEN=os.getenv("MCP_API_TOKEN","")
mcp=FastMCP("amazon-es",stateless_http=True,json_response=True)
ANNOT={"readOnlyHint":True,"destructiveHint":False,"idempotentHint":True,"openWorldHint":True}
logging.getLogger("httpx").setLevel(logging.WARNING)
class Failure(Exception):
    def __init__(self,status,**details):
        super().__init__(status); self.details=details
# Shared scheduling, bounded public-only cache, and cooldown on explicit access restrictions.
_lock=threading.RLock()
_client=None
_last_request=0.0
_blocked_until=0.0
_block_status=None
_cache=OrderedDict()
TTL=300
MAX_CACHE=128
def now_iso():return datetime.now(timezone.utc).isoformat()
def get_cached(key,loader):
    with _lock:
        item=_cache.get(key)
        if item and time.monotonic()-item[0]<TTL:
            _cache.move_to_end(key)
            return {**copy.deepcopy(item[1]),"cached":True,"cache_age_seconds":round(time.monotonic()-item[0])}
        data=loader()
        if data.get("status")=="ok":
            data={**data,"fetched_at":now_iso()}
            _cache[key]=(time.monotonic(),copy.deepcopy(data))
            _cache.move_to_end(key)
            while len(_cache)>MAX_CACHE:_cache.popitem(last=False)
        return {**data,"cached":False}
def schedule():
    global _last_request
    delay=_blocked_until-time.monotonic()
    if delay>0:raise Failure("upstream_cooldown",retry_after_seconds=math.ceil(delay),cause=_block_status)
    wait=2.0-(time.monotonic()-_last_request)
    if wait>0:time.sleep(wait)
    _last_request=time.monotonic()
def cooldown(status,seconds=120):
    global _blocked_until,_block_status
    _blocked_until=max(_blocked_until,time.monotonic()+max(30,seconds));_block_status=status
def retry_seconds(value,default=120):
    raw=str(value or "").strip()
    if raw.isdigit() and len(raw)<=9:return max(30,int(raw))
    try:
        dt=parsedate_to_datetime(raw)
        if dt.tzinfo is None:dt=dt.replace(tzinfo=timezone.utc)
        return max(30,math.ceil((dt-datetime.now(timezone.utc)).total_seconds()))
    except (TypeError,ValueError,OverflowError):return default
def inspect_page(soup):
    title=(text(soup.title) or "").lower()
    if soup.select_one("#captchacharacters, form[action*='validateCaptcha'], #auth-captcha-image, form[action*='validatecaptcha']") or title in ("robot check","comprobación de robot","amazon captcha","amazon.es: robot check","amazon.es: comprobación de robot"):
        cooldown("interactive_validation_required",300);raise Failure("interactive_validation_required",retry_after_seconds=300)
    if soup.select_one("#ap_email,#signInSubmit,#ap_password"):raise Failure("authentication_required")
    return soup
def text(node): return " ".join(node.stripped_strings) if node else None
def first(root,selectors):
    for selector in selectors.split(","):
        x=root.select_one(selector.strip())
        if x is not None and text(x): return text(x)
    return None
def clean_price(s):
    if not s: return None
    raw=str(s).replace("\u00a0"," ").replace("\u202f"," ")
    number=r"[0-9]+(?:[.,][0-9]+| [0-9]{3})*"
    hits=re.findall(r"(?:€|EUR)\s*("+number+r")|("+number+r")\s*(?:€|EUR)",raw)
    vals={ (x or y).replace(" ","") for x,y in hits}
    if len(vals)!=1:return None
    n=vals.pop()
    if "," in n and "." in n:
        n=n.replace(".","").replace(",",".") if n.rfind(",")>n.rfind(".") else n.replace(",","")
    elif "," in n:
        n=n.replace(",",".") if len(n.rsplit(",",1)[1]) in (1,2) else n.replace(",","")
    elif "." in n and len(n.rsplit(".",1)[1])==3: n=n.replace(".","")
    try:
        v=float(n); return {"amount":v,"currency":"EUR"} if math.isfinite(v) and v>=0 else None
    except ValueError:return None
def integer(s):
    if not s:return None
    m=re.search(r"\d[\d.,\s]*",str(s))
    if not m:return None
    n=re.sub(r"\D","",m[0]);return int(n) if n else None
def asin_ok(s):return bool(re.fullmatch(r"[A-Z0-9]{10}",str(s or "")))
def load_cookies(path=None):
    if not path:path=COOKIE_FILE
    try: rows=json.loads(Path(path).read_text())
    except FileNotFoundError:raise Failure("authentication_required",reason="credentials_file_missing") from None
    except PermissionError:raise Failure("authentication_required",reason="credentials_file_unreadable") from None
    except (OSError,ValueError):raise Failure("authentication_required",reason="credentials_invalid") from None
    if not isinstance(rows,list): raise Failure("invalid_cookie_format")
    jar=CookieJar();login=False
    for row in rows:
        if not isinstance(row,dict):continue
        domain=str(row.get("domain") or "").lower(); bare=domain.lstrip(".")
        if bare!="amazon.es" and not bare.endswith(".amazon.es"):continue
        name=row.get("name"); val=row.get("value")
        if not isinstance(name,str) or not isinstance(val,str) or not re.fullmatch(r"[^\s;=]+",name) or any(c in val for c in "\r\n;"):continue
        path=row.get("path") or "/"
        if not isinstance(path,str) or not path.startswith("/"):continue
        exp=row.get("expirationDate")
        expires=int(exp) if isinstance(exp,(int,float)) and math.isfinite(exp) and not row.get("session") else None
        c=Cookie(0,name,val,None,False,domain,not row.get("hostOnly",not domain.startswith(".")),domain.startswith("."),path,True,bool(row.get("secure")),expires,expires is None,None,None,{"HttpOnly":None} if row.get("httpOnly") else {},False)
        if c.is_expired():continue
        jar.set_cookie(c)
        if name.startswith("at-") and val.strip():login=True
    if not login:raise Failure("authentication_required",reason="no_valid_account_cookie")
    # Verify an account cookie is applicable to the exact HTTPS cart URL, without sending a request.
    with httpx.Client(cookies=jar,trust_env=False) as probe:
        request=probe.build_request("GET",BASE+"/gp/cart/view.html")
        names={part.split("=",1)[0].strip() for part in request.headers.get("cookie","").split(";") if "=" in part}
    if not any(n.startswith("at-") for n in names):raise Failure("authentication_required",reason="account_cookie_not_applicable")
    return jar
def allowed(url):
    p=urlsplit(url)
    return p.scheme=="https" and p.netloc=="www.amazon.es" and bool(re.fullmatch(r"/(?:-/en/)?(?:s|dp/[A-Z0-9]{10}|gp/product/[A-Z0-9]{10}|gp/cart/view\.html|cart|gp/css/order-history|your-orders/orders)",p.path))
def fetch(path,params=None,account=False):
    global _client
    url=BASE+path
    cookies=load_cookies() if account else None
    with _lock:
        # Keep public connections separate from authenticated session. Never write session cookies to disk.
        if _client is None:
            _client=httpx.Client(timeout=18,trust_env=False,follow_redirects=False,headers={"Accept-Language":"es-ES,es;q=0.9","Accept":"text/html,application/xhtml+xml","User-Agent":"AmazonReadOnlyMCP/2.0"})
        c=httpx.Client(cookies=cookies,timeout=18,trust_env=False,follow_redirects=False,headers=_client.headers) if account else _client
        try:
            for i in range(4):
                if not allowed(url):raise Failure("unexpected_redirect")
                schedule()
                r=c.get(url,params=params if i==0 else None)
                if r.is_redirect:
                    url=urljoin(url,r.headers.get("location",""))
                    if "/ap/signin" in url or "/ap/sign-in" in url:raise Failure("authentication_required")
                    continue
                if r.status_code in (403,406,429,503):
                    status={403:"upstream_forbidden",406:"upstream_not_acceptable",429:"upstream_rate_limited",503:"upstream_unavailable"}[r.status_code]
                    retry=r.headers.get("retry-after","")
                    seconds=retry_seconds(retry,default=300 if r.status_code==406 else 120)
                    cooldown(status,seconds)
                    raise Failure(status,http_status=r.status_code,retry_after_seconds=seconds,account_request=account,authentication_verified=None if account else False)
                r.raise_for_status()
                if len(r.content)>12_000_000:raise Failure("response_too_large")
                return inspect_page(BeautifulSoup(r.text,"html.parser"))
        except Failure:raise
        except httpx.TimeoutException:raise Failure("upstream_timeout") from None
        except httpx.HTTPStatusError as e:raise Failure("upstream_http_error",http_status=e.response.status_code) from None
        except httpx.HTTPError:raise Failure("upstream_network_error") from None
        finally:
            if account:c.close()
    raise Failure("redirect_limit")
def explicit_prime(root):
    # Badge means offer eligibility, not personal membership or free shipping.
    if root and root.select_one("[aria-label='Prime'],i.a-icon-prime,.a-icon-prime,img[alt='Prime'],img[alt='Amazon Prime'],[data-csa-c-content-id='prime-badge']"):return True
    return None
def strict_count(raw):
    """Integer counts only: reject decimal money, abbreviations, and mixed labels."""
    if raw is None:return None
    v=str(raw).replace("\u00a0"," ").replace("\u202f"," ").strip()
    if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]{1,3}(?:,[0-9]{3})+|[0-9]{1,3}(?: [0-9]{3})+)",v):return None
    return int(re.sub(r"[., ]","",v))
def review_evidence(root):
    # A count must be explicitly labelled, or belong to an exact reviews element.
    # .s-underline-text is shared with price and other unrelated elements.
    label=r"(?:valoraci[oó]n(?:es)?|calificaci[oó]n(?:es)?|reseñas?|opiniones?|ratings?|reviews?)"
    number=r"([0-9]+(?:[., ][0-9]+)*)"
    hits=[]
    for e in root.select("[aria-label],#acrCustomerReviewText,a[href*='customerReviews'],a[href*='#customerReviews'],a[href*='/product-reviews/'],[data-cy='reviews-block']"):
        for v in (e.get("aria-label"),text(e)):
            if not v:continue
            v=v.replace("\u00a0"," ").replace("\u202f"," ").strip()
            m=re.fullmatch(number+r"\s+"+label,v,re.I)
            if m:
                n=strict_count(m[1])
                if n is not None:hits.append((n,"label"))
        if e.get("id")=="acrCustomerReviewText" or (e.name=="a" and re.search(r"customerReviews|/product-reviews/",e.get("href",""),re.I)):
            n=strict_count(text(e))
            if n is not None:hits.append((n,"reviews_element"))
    if not hits or len({n for n,_ in hits})!=1:return None,None
    return hits[0]
def review_count(root):return review_evidence(root)[0]
def rating_value(root):
    for el in root.select(".a-icon-alt,#acrPopover"):
        for raw in (el.get("title"),el.get("aria-label"),text(el)):
            if not raw:continue
            m=re.fullmatch(r"\s*([0-5](?:[.,]\d+)?)\s*(?:de|out of|sobre)\s*5\s*(?:estrellas?|stars?)?\s*",raw,re.I)
            if m:
                n=float(m[1].replace(",","."))
                if 0<=n<=5:return n
    return None
def import_evidence(root):
    # Only import-specific text. Never interpret a seller's country as import charges.
    found=[]
    for el in root.select("#importFees_feature_div,#import-fees,#importFeesDeposit,#importFeesDeposit_feature_div,#mir-layout-DELIVERY_BLOCK [data-csa-c-content-id*='import']"):
        v=text(el)
        if v and re.search(r"importaci[oó]n|import fees|import charges|aduana",v,re.I):found.append(v)
    found=list(dict.fromkeys(found))
    amount=clean_price(found[0]) if len(found)==1 else None
    additive=None
    if len(found)==1:
        if re.search(r"incluid[oa]s? en (?:el )?precio|precio incluye|included in (?:the )?price",found[0],re.I):additive=False
        elif re.search(r"dep[oó]sito (?:de|para) (?:tasas|gastos|cargos)|import fees deposit|cargos adicionales|additional import",found[0],re.I):additive=True
    return {"import_fees":amount,"import_fees_evidence":found,"import_fees_verified":amount is not None,"import_fees_additive":additive}
def cost_fields(price,shipping,imports,import_additive=None):
    amounts=[x["amount"] for x in (price,shipping) if isinstance(x,dict) and x.get("currency")=="EUR" and isinstance(x.get("amount"),(int,float))]
    known={"amount":round(sum(amounts),2),"currency":"EUR"} if amounts else None
    valid_import=isinstance(imports,dict) and imports.get("currency")=="EUR" and isinstance(imports.get("amount"),(int,float))
    verified=len(amounts)==2 and valid_import and (import_additive is not None or imports["amount"]==0)
    total={"amount":round(sum(amounts)+(imports["amount"] if import_additive else 0),2),"currency":"EUR"} if verified else None
    return {"known_cost_subtotal":known,"total_cost":total,"total_cost_verified":verified,"total_cost_scope":"displayed_components_only","checkout_total_verified":False}
def delivery_fields(root):
    block=root.select_one("#mir-layout-DELIVERY_BLOCK,#deliveryBlockMessage,#mir-layout-DELIVERY_BLOCK-slot-PRIMARY_DELIVERY_MESSAGE_LARGE,[data-cy=delivery-recipe]")
    msg=text(block) if block else None
    options=[]
    if block:
        nodes=block.select("[data-csa-c-delivery-price],[data-csa-c-delivery-time],[data-csa-c-delivery-date]")
        if any(block.has_attr(k) for k in ("data-csa-c-delivery-price","data-csa-c-delivery-time","data-csa-c-delivery-date")):nodes.insert(0,block)
        for el in nodes:
            raw=el.get("data-csa-c-delivery-price")
            date=el.get("data-csa-c-delivery-time") or el.get("data-csa-c-delivery-date")
            evidence=text(el)
            conditional=bool(re.search(r"pedido[s]? (?:superior|de más|mínimo|elegible)|a partir de|con prime|miembros prime|clientes prime|suscripci[oó]n|orders? over|eligible order|prime members|minimum order|si compras|primer pedido"," ".join(x for x in (evidence,msg) if x),re.I))
            price=clean_price(raw)
            if raw and raw.strip().upper() in ("FREE","GRATIS","0,00 €","0.00 EUR"):price={"amount":0.0,"currency":"EUR"}
            item={"price":price,"date_text":date,"conditional":conditional,"evidence":evidence}
            if (price is not None or date) and item not in options:options.append(item)
        if not options and msg:
            m=re.search(r"(?:envío|entrega|shipping|delivery)\s*(?:por|de|:)?\s*([0-9][0-9.,]*\s*€)",msg,re.I)
            conditional=bool(re.search(r"pedido[s]? (?:superior|de más|mínimo|elegible)|a partir de|con prime|miembros prime|clientes prime|suscripci[oó]n|orders? over|eligible order|prime members|minimum order|si compras|primer pedido",msg,re.I))
            if m:options.append({"price":clean_price(m[1]),"date_text":None,"conditional":conditional,"evidence":msg})
    priced=[x for x in options if x["price"] is not None]
    charge=priced[0]["price"] if len(priced)==1 and len(options)==1 and not priced[0]["conditional"] else None
    dates=list(dict.fromkeys(x["date_text"] for x in options if x["date_text"]))
    return {"delivery_text":msg,"delivery_date_text":dates[0] if len(dates)==1 else None,"shipping_cost":charge,"delivery_options":options,"personalized":False}
def json_after(html,key):
    match=re.search(r'"'+re.escape(key)+r'"\s*:\s*',html)
    if match:
        try:return json.JSONDecoder().raw_decode(html,match.end())[0]
        except ValueError:pass
    return None
def variant_map(soup):
    # Based on the dimension-map approach in Frostn1/tote, MIT.
    html=str(soup)
    keys=json_after(html,"dimensions"); vals=json_after(html,"variationValues"); combos=json_after(html,"dimensionToAsinMap"); labels=json_after(html,"variationDisplayLabels")
    labels=labels if isinstance(labels,dict) else {}
    if not isinstance(keys,list) or not keys or not all(isinstance(k,str) for k in keys) or not isinstance(vals,dict) or not isinstance(combos,dict):return []
    if not all(isinstance(vals.get(k),list) for k in keys):return []
    rows=[]
    for idx,asin in combos.items():
        if not asin_ok(asin) or not re.fullmatch(r"\d+(?:_\d+)*",str(idx)):continue
        indexes=list(map(int,idx.split("_")))
        if len(indexes)!=len(keys) or any(i>=len(vals[k]) for k,i in zip(keys,indexes)):continue
        options={str(labels.get(k,k)):str(vals[k][i]) for k,i in zip(keys,indexes)}
        rows.append({"asin":asin,"options":options,"url":BASE+"/dp/"+asin,"price":None,"availability":None,"verified_offer":False})
    return rows[:200]
def offer_identity(soup,requested):
    for selector in ("#addToCart input[name=ASIN]","#buybox input[name=ASIN]","#ASIN","input[name=ASIN]"):
        el=soup.select_one(selector)
        if el and asin_ok(el.get("value")):return el["value"]
    return None
def fulfillment(soup):
    seller=first(soup,"#sellerProfileTriggerId,#merchantInfo")
    dispatch=first(soup,"#fulfillerInfoFeature_feature_div .offer-display-feature-text-message,#tabular-buybox [tabular-attribute-name='Ships from'] .tabular-buybox-text,#tabular-buybox [tabular-attribute-name='Envío desde'] .tabular-buybox-text")
    if seller and "Vendido por" in seller:seller=seller.split("Vendido por",1)[-1].strip()
    countries={"españa":"ES","spain":"ES","alemania":"DE","germany":"DE","francia":"FR","france":"FR","italia":"IT","italy":"IT","china":"CN","portugal":"PT","reino unido":"GB","united kingdom":"GB","estados unidos":"US","united states":"US"}
    origin=countries.get((dispatch or "").strip().lower())
    return {"seller":seller,"ships_from":dispatch,"shipping_origin_country":origin}
def search_fulfillment(root):
    # Search cards rarely expose seller/dispatch. Only use dedicated labelled evidence.
    d={"seller":None,"ships_from":None,"shipping_origin_country":None,"availability":None}
    for node in root.select("[data-cy='seller-recipe'],[data-cy='merchant-recipe'],[data-cy='fulfillment-recipe']"):
        for v in node.stripped_strings:
            m=re.fullmatch(r"(?:Vendido por|Sold by)\s*:?\s+(.+)",v,re.I)
            if m:d["seller"]=m[1]
            m=re.fullmatch(r"(?:Envío desde|Enviado desde|Ships from)\s*:?\s+(.+)",v,re.I)
            if m:d["ships_from"]=m[1]
    d["availability"]=first(root,"[data-cy='availability-recipe'],[data-cy='stock-recipe']")
    return d
def parse_search(soup):
    rows={}
    for el in soup.select('[data-component-type="s-search-result"]'):
        asin=el.get("data-asin")
        title=first(el,"h2 span,h2")
        if not asin_ok(asin) or not title:continue
        p=first(el,".a-price:not(.a-text-price) .a-offscreen")
        price=clean_price(p)
        reviews,review_source=review_evidence(el)
        delivery=delivery_fields(el)
        imports=import_evidence(el)
        sponsored=bool(el.select_one(".puis-sponsored-label-text") or "AdHolder" in el.get("class",[]))
        row={"asin":asin,"title":title,"price":price,"price_scope":"search_card_not_verified_offer","offer_verified":False,"rating":rating_value(el),"review_count":reviews,"review_count_source":review_source,"prime_eligible":explicit_prime(el),"list_price":clean_price(first(el,".a-price.a-text-price[data-a-strike=true] .a-offscreen")),"sponsored":sponsored,"url":BASE+"/dp/"+asin,**search_fulfillment(el),**delivery,**imports}
        # Search-card delivery is evidence, not a confirmed total for a selected offer.
        row.update(known_cost_subtotal=None,total_cost=None,total_cost_verified=False,total_cost_scope="search_card",checkout_total_verified=False)
        if asin not in rows or (rows[asin]["sponsored"] and not sponsored):rows[asin]=row
    return list(rows.values())
def parse_product(soup,asin):
    title=first(soup,"#productTitle")
    if not title:raise Failure("product_not_verified")
    # Keep one-time and subscription prices separate, never substitute a subscription price.
    regular=first(soup,"#corePriceDisplay_desktop_feature_div .priceToPay .a-offscreen,#corePrice_feature_div .priceToPay .a-offscreen,#price_inside_buybox,#priceblock_ourprice,#priceblock_dealprice,#corePrice_feature_div .a-price .a-offscreen")
    sub=first(soup,"#subscriptionPrice .a-offscreen")
    rating=first(soup,"#averageCustomerReviews .a-icon-alt,#acrPopover")
    variants=[]
    for e in soup.select("#twister [data-defaultasin],#twister [data-asin],#inline-twister [data-asin]"):
        a=e.get("data-defaultasin") or e.get("data-asin")
        if asin_ok(a) and a!=asin and a not in [v["asin"] for v in variants]:
            variants.append({"asin":a,"label":text(e),"url":BASE+"/dp/"+a})
    mapped=variant_map(soup)
    known={v["asin"] for v in mapped}
    mapped.extend({**v,"options":None,"price":None,"availability":None,"verified_offer":False} for v in variants if v["asin"] not in known)
    actual=offer_identity(soup,asin)
    exact=actual==asin
    reviews_root=soup.select_one("#averageCustomerReviews") or soup.select_one("#acrCustomerReviewText")
    if reviews_root and reviews_root.get("id")=="acrCustomerReviewText":reviews_root=BeautifulSoup(str(reviews_root),"html.parser")
    review_number,review_source=review_evidence(reviews_root) if reviews_root else (None,None)
    d={"status":"ok" if exact else "partial","asin":asin,"observed_asin":actual,"offer_verified":exact,"title":title,"url":BASE+"/dp/"+asin,"price":clean_price(regular) if exact else None,"subscription_price":clean_price(sub) if exact else None,"rating_text":rating,"review_count":review_number,"review_count_source":review_source,"rating":rating_value(soup.select_one("#averageCustomerReviews") or BeautifulSoup("","html.parser")),"availability":first(soup,"#availability") if exact else None,**(fulfillment(soup) if exact else {"seller":None,"ships_from":None,"shipping_origin_country":None}),"prime_eligible":explicit_prime(soup.select_one("#buybox,#desktop_buybox,#buybox_feature_div")) if exact else None,"features":[text(x) for x in soup.select("#feature-bullets li") if text(x)][:15],"variants":mapped[:200],"variants_complete":False,**(delivery_fields(soup) if exact else {"delivery_text":None,"delivery_date_text":None,"shipping_cost":None,"delivery_options":[],"personalized":False}),"warning":"Public listing, personalized delivery, variant offers and checkout price not verified unless explicitly stated."}
    d.update(import_evidence(soup) if exact else {"import_fees":None,"import_fees_evidence":[],"import_fees_verified":False,"import_fees_additive":None})
    d.update(cost_fields(d["price"],d["shipping_cost"],d["import_fees"],d["import_fees_additive"]))
    d["price_scope"]="exact_asin_offer" if exact else "unverified"
    return d


def session_verified(soup):
    nav=first(soup,"#nav-link-accountList-nav-line-1")
    if not nav or re.search(r"inicia sesión|identif[ií]cate|sign in|iniciar sesión|acceder|hello,? sign",nav,re.I):return False
    return bool(re.match(r"^(hola|hello|hi),?\s+\S",nav,re.I))
def authenticated_page(path):
    if os.getenv("AMAZON_CART_SOURCE","browser")!="http":raise Failure("account_http_disabled",reason="account_browser_cart_only")
    soup=fetch(path,account=True)
    if not session_verified(soup):raise Failure("authentication_not_verified")
    return soup
def js_required(soup):
    # A missing selector alone does not establish that the site permits a browser retry.
    return any(re.search(r"(?:enable|activate) javascript|(?:activa|habilita) (?:el )?javascript",text(n) or "",re.I) for n in soup.select("noscript"))
def render_public(path,params=None):
    if os.getenv("AMAZON_BROWSER_RENDER","0")!="1":raise Failure("browser_render_disabled")
    url=BASE+path+("?"+urlencode(params) if params else "")
    if not allowed(url):raise Failure("unexpected_redirect")
    try:from playwright.sync_api import sync_playwright
    except ImportError:raise Failure("browser_unavailable") from None
    with _lock:
        schedule()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH","/usr/bin/chromium"),headless=True,chromium_sandbox=True)
                try:
                    context=browser.new_context(locale="es-ES",service_workers="block",accept_downloads=False)
                    def route_handler(route):
                        req=route.request; u=urlsplit(req.url)
                        # No private sessions, forms, writes, external pages, or challenge requests.
                        if req.method!="GET" or u.scheme!="https" or u.username or u.password:return route.abort()
                        if req.is_navigation_request():
                            return route.continue_() if allowed(req.url) else route.abort()
                        host=u.hostname or ""
                        if req.resource_type in ("script","stylesheet") and not re.search(r"captcha|challenge|signin|checkout",u.path,re.I) and (host.endswith(".media-amazon.com") or host.endswith(".ssl-images-amazon.com")):
                            return route.continue_()
                        return route.abort()
                    context.route("**/*",route_handler)
                    page=context.new_page()
                    response=page.goto(url,wait_until="domcontentloaded",timeout=12000)
                    if not response or not allowed(page.url):raise Failure("browser_navigation_not_verified")
                    if response.status in (403,406,429,503):
                        status={403:"upstream_forbidden",406:"upstream_not_acceptable",429:"upstream_rate_limited",503:"upstream_unavailable"}[response.status]
                        seconds=retry_seconds(response.headers.get("retry-after"),default=300 if response.status==406 else 120)
                        cooldown(status,seconds);raise Failure(status,http_status=response.status,retry_after_seconds=seconds)
                    if response.status!=200:raise Failure("upstream_http_error",http_status=response.status)
                    page.wait_for_timeout(800)
                    return inspect_page(BeautifulSoup(page.content(),"html.parser"))
                finally:browser.close()
        except Failure:raise
        except Exception:raise Failure("browser_unavailable") from None
def public_lookup(path,params,parser):
    # Only a successfully received page explicitly requiring JS can invoke the renderer.
    soup=fetch(path,params)
    try:return {**parser(soup),"source":"http"}
    except Failure as e:
        if str(e) not in ("search_layout_not_verified","product_not_verified") or not js_required(soup):raise
        return {**parser(render_public(path,params)),"source":"browser"}
def parse_cart(soup):
    root=soup.select_one("#activeCartViewForm,#sc-active-cart,[data-name='Active Items']")
    empty=soup.select_one(".sc-your-amazon-cart-is-empty")
    if not root and not empty: raise Failure("cart_not_verified")
    items=[]; seen=set(); skipped=0
    if root:
        for el in root.select(".sc-list-item,[data-itemtype=active][data-itemid]"):
            if el.find_parent(class_="sc-list-item") or el.get("data-itemtype") in ("saved","saved-for-later"):continue
            asin=el.get("data-asin")
            if not asin:
                a=el.select_one("[data-asin]"); asin=a.get("data-asin") if a else None
            title=el.get("data-producttitle") or first(el,".sc-product-title .a-truncate-full,.sc-product-title,.sc-grid-item-product-title,[data-feature-id='item-title']")
            if not title:skipped+=1;continue
            cid=el.get("data-itemid") or el.get("data-item-id") or el.get("data-cart-item-id")
            if cid and cid in seen:continue
            if cid:seen.add(cid)
            q=el.select_one(".sc-quantity-textfield,input.sc-update-quantity,[data-action='a-stepper'] input,select[name='quantity']")
            val=el.get("data-quantity") or (q.get("value") if q else None)
            if q and not val:
                opt=q.select_one("option[selected]");val=opt.get("value") if opt else None
            if not val:val=first(el,"[data-a-selector='value'],.sc-quantity-stepper [aria-live]")
            qty=int(val.strip()) if isinstance(val,str) and re.fullmatch(r"\d+",val.strip()) else None
            cb=el.select_one("input[type=checkbox]")
            sel=el.get("data-isselected")=="1" if el.get("data-isselected") in ("0","1") else (cb.has_attr("checked") if cb else None)
            items.append({"cart_id":cid,"asin":asin if asin_ok(asin) else None,"title":title,"quantity":qty,"selected":sel,"unit_price":clean_price(first(el,".apex-price-to-pay-value .a-offscreen,.sc-product-price,.sc-badge-price-to-pay,.a-price .a-offscreen")),"availability":first(el,".sc-product-availability"),"prime_eligible":el.get("data-isprimeasin")=="1" if el.get("data-isprimeasin") in ("0","1") else explicit_prime(el),"url":BASE+"/dp/"+asin if asin_ok(asin) else None})
    label=first(soup,"#sc-subtotal-label-activecart,#sc-subtotal-label-buybox")
    m=re.search(r"(\d[\d.,]*)\s*(?:producto|artículo|item|product)",label or "",re.I)
    count=integer(m[1]) if m else None
    known=sum(i["quantity"] for i in items if i["quantity"] is not None)
    all_known=all(i["quantity"] is not None for i in items)
    # Amazon subtotal generally counts selected units, not distinct lines.
    selected_known=all(i["selected"] is not None and i["quantity"] is not None for i in items)
    selected_units=sum(i["quantity"] for i in items if i["selected"] is True and i["quantity"] is not None)
    all_selected=all(i["selected"] is True for i in items)
    explicit_empty=bool(empty or (root and re.search(r"tu cesta.*vacía|your amazon cart is empty|your amazon basket is empty",text(root) or "",re.I)))
    complete=bool(explicit_empty and not items) or bool(count is not None and skipped==0 and all_known and all_selected and known==count)
    return {"status":"ok" if complete else "partial","complete":complete,"scope":"active_cart","returned_lines":len(items),"known_quantity_sum":known,"reported_subtotal_quantity":count,"selected_quantity":selected_units if selected_known else None,"subtotal":clean_price(first(soup,"#sc-subtotal-amount-activecart .sc-price,#sc-subtotal-amount-activecart,#sc-subtotal-amount-buybox")),"items":items,"reason":None if complete else "full_cart_count_not_verified","warning":"Subtotal count may refer to selected units only; saved-for-later items excluded. Null means unverified."}
def fail(e):return {"status":str(e) if isinstance(e,Failure) else "internal_error","complete":False,**(e.details if isinstance(e,Failure) else {})}
def parse_search_page(soup):
    rows=parse_search(soup)
    next_link=soup.select_one("a.s-pagination-next:not(.s-pagination-disabled)")
    no_next=soup.select_one(".s-pagination-next.s-pagination-disabled,span.s-pagination-next[aria-disabled=true]")
    has_next=True if next_link else (False if no_next else None)
    current=soup.select_one(".s-pagination-selected,[aria-current=page]")
    observed=strict_count(text(current))
    explicit_empty=bool(not rows and re.search(r"no (?:hay|se han encontrado) resultados|no results for|no se encontraron resultados",text(soup) or "",re.I))
    if not rows and not explicit_empty:raise Failure("search_layout_not_verified")
    return {"status":"ok","items":rows,"has_next":False if explicit_empty else has_next,"observed_page":observed}
def search_page(query,page):
    d=public_lookup("/s",{"k":query,"page":page},parse_search_page)
    if d.get("observed_page") is not None and d["observed_page"]!=page:raise Failure("unexpected_page",requested_page=page,observed_page=d["observed_page"])
    return d
@mcp.tool(annotations=ANNOT)
def search_products(query:str,max_price:float=0,limit:int=20,page:int=1,prime_only:bool=False,min_rating:float=0,max_pages:int=3)->dict[str,Any]:
    """Public Amazon.es search. Up to 3 pages, stops at requested limit or upstream restriction. Search-card offers are not verified detail prices."""
    if not query.strip() or len(query)>250 or not 1<=limit<=50 or not math.isfinite(max_price) or max_price<0 or not 1<=page<=10 or not 0<=min_rating<=5 or not 1<=max_pages<=3:return {"status":"invalid_input","items":[]}
    rows={}; signatures=set(); pages=[]; reason=None; failure=None; has_next=None; first_matched=0; raw_seen=set(); last=None; cache_flags=[]
    def match(r):
        return (not max_price or (r["price"] and r["price"]["amount"]<=max_price)) and (not prime_only or r["prime_eligible"] is True) and (not min_rating or (r["rating"] is not None and r["rating"]>=min_rating))
    try:
        for pg in range(page,min(page+max_pages,11)):
            try:d=get_cached(("search",query.strip(),pg),lambda pg=pg:search_page(query.strip(),pg))
            except Exception as e:
                failure=fail(e);reason=failure["status"];break
            current=d.get("observed_page")
            if current is not None and current!=pg:reason="unexpected_page";break
            sig=tuple(sorted(x["asin"] for x in d["items"] if x.get("asin")))
            if sig and sig in signatures:reason="repeated_page";break
            if sig:signatures.add(sig)
            raw_seen.update(sig)
            pages.append(pg);last=d;cache_flags.append(d.get("cached",False));has_next=d.get("has_next")
            matched=[r for r in d["items"] if match(r)]
            if pg==page:first_matched=len(matched)
            for r in matched:
                key=r.get("asin")
                if not key:continue
                if key not in rows or (rows[key].get("sponsored") and not r.get("sponsored")):rows[key]=r
            if has_next is False:reason="end_of_results";break
            if len(rows)>=limit:reason="result_limit";break
            if has_next is None:reason="pagination_not_verified";break
        if not pages:
            return failure or {"status":"partial","complete":False,"reason":reason,"items":[],"pages_fetched":0}
        if reason is None:reason="page_limit"
        complete=reason=="end_of_results" and page==1 and len(rows)<=limit
        status="partial" if failure or reason in ("unexpected_page","repeated_page","pagination_not_verified") else ("ok" if rows else "no_verified_matches")
        return {"status":status,"marketplace":"ES","currency":"EUR","page":page,"pages_fetched":len(pages),"pages":pages,"has_next":has_next,"next_page":pages[-1]+1 if has_next is True and pages[-1]<10 and reason not in ("repeated_page","unexpected_page") else None,"truncated":len(rows)>limit,"complete":complete,"reason":reason,"upstream_error":failure,"matched_on_page":first_matched,"matched_items":len(rows),"unique_asins_seen":len(raw_seen),"returned_items":min(limit,len(rows)),"items":list(rows.values())[:limit],"source":last.get("source"),"fetched_at":last.get("fetched_at"),"cached":all(cache_flags),"warning":"Search-card prices and shipping evidence are not verified variant offers. Unknown fields are null; no total is inferred."}
    except Exception as e:return fail(e)
@mcp.tool(annotations=ANNOT)
def get_product_details(asin:str,personalized:bool=False)->dict[str,Any]:
    """Read exact Amazon.es ASIN. Explicit personalized=true uses an authorized session, never as an automatic fallback. Unknown fields are null."""
    if not asin_ok(asin):return {"status":"invalid_asin"}
    try:
        if personalized:
            d=parse_product(authenticated_page("/dp/"+asin),asin)
            return {**d,"personalized":d.get("offer_verified") is True,"cached":False,"source":"account_http","fetched_at":now_iso()}
        return get_cached(("product",asin),lambda:public_lookup("/dp/"+asin,None,lambda soup:parse_product(soup,asin)))
    except Exception as e:return fail(e)
@mcp.tool(annotations=ANNOT)
def get_shipping_estimate(asin:str,personalized:bool=False)->dict[str,Any]:
    """Read delivery evidence. Explicit personalized=true uses the user-authorized account; no cached private data."""
    d=get_product_details(asin,personalized=personalized)
    if d.get("status")!="ok":return d
    return {k:d.get(k) for k in ("asin","delivery_text","delivery_date_text","shipping_cost","delivery_options","personalized","prime_eligible","seller","ships_from","shipping_origin_country","import_fees","import_fees_evidence","import_fees_additive","known_cost_subtotal","total_cost","total_cost_verified","total_cost_scope","checkout_total_verified","fetched_at","cached")} | {"status":"ok" if d["delivery_text"] else "not_verified"}
@mcp.tool(annotations=ANNOT)
def get_variant_details(asin:str,personalized:bool=False)->dict[str,Any]:
    """Verify one exact child ASIN separately. No inferred price or stock from other variants."""
    return get_product_details(asin,personalized=personalized)
def live_browser_cart():
    with _lock:
        try:
            jar=load_cookies()
            schedule()
            result=browser_read_cart(jar)
            header=result.pop("retry_after_header",None)
            status=result.get("status")
            if status in ("upstream_forbidden","upstream_not_acceptable","upstream_rate_limited","upstream_unavailable","interactive_validation_required"):
                seconds=retry_seconds(header,default=300)
                cooldown(status,seconds);result["retry_after_seconds"]=seconds
            return {**result,"source":"account_browser","live":status in ("ok","partial"),"fetched_at":now_iso(),"cached":False}
        except Exception as e:return {**fail(e),"source":"account_browser","live":False}
def view_cart()->dict[str,Any]:
    """Read authorized Amazon.es cart live via sandboxed Chromium, bounded scrolling and selected-unit reconciliation. No cart edits."""
    mode=os.getenv("AMAZON_CART_SOURCE","browser")
    if mode=="browser":return live_browser_cart()
    if mode=="browser_snapshot":return read_snapshot()
    if mode!="http":return {"status":"invalid_cart_source","complete":False}
    try:return parse_cart(authenticated_page("/gp/cart/view.html"))
    except Exception as e:return fail(e)
def login_status()->dict[str,Any]:
    """Check account recognition via the configured cart source; no account name exposed."""
    mode=os.getenv("AMAZON_CART_SOURCE","browser")
    if mode=="browser":
        d=live_browser_cart()
        return {k:d.get(k) for k in ("status","authenticated","source","live","http_status","fetched_at","reason","retry_after_seconds")}
    if mode=="browser_snapshot":
        d=read_snapshot()
        return {"status":d["status"],"authenticated":None,"http_authentication_verified":False,"browser_session_observed":d.get("browser_session_observed",False),"captured_at":d.get("captured_at"),"age_seconds":d.get("age_seconds"),"source":"browser_snapshot","live":False}
    try:
        soup=fetch("/gp/cart/view.html",account=True)
        signed_in=session_verified(soup)
        return {"status":"ok" if signed_in else "not_verified","authenticated":True if signed_in else None,"credentials_loaded":True}
    except Exception as e:
        result=fail(e)
        return {**result,"authenticated":None,"credentials_loaded":True if result.get("account_request") is True else None}
@mcp.tool(name="view_cart",annotations=ANNOT)
async def view_cart_tool()->dict[str,Any]:
    """Read the authorized Amazon.es cart live via sandboxed Chromium, bounded scrolling and selected-unit reconciliation. Never changes the cart."""
    return await asyncio.to_thread(view_cart)
@mcp.tool(name="login_status",annotations=ANNOT)
async def login_status_tool()->dict[str,Any]:
    """Check account recognition via the configured cart source; no account name exposed."""
    return await asyncio.to_thread(login_status)
@mcp.tool(annotations=ANNOT)
def get_orders()->dict[str,Any]:
    """Read recent visible order cards; no address, recipient, or payment fields."""
    try:
        soup=authenticated_page("/gp/css/order-history"); rows=[]
        for c in soup.select(".order-card"):
            items=[]
            for e in c.select(".item-box"):
                a=e.select_one(".yohtmlc-product-title a"); title=text(a)
                if title:items.append({"title":title})
            rows.append({"date":first(c,".order-header__header-list-item .a-size-base"),"status":first(c,".delivery-box__primary-text"),"items":items})
        return {"status":"ok" if rows else "not_verified","scope":"visible_order_cards_only","complete":False,"orders":rows}
    except Exception as e:return fail(e)
app=mcp.streamable_http_app()
class Private:
    async def __call__(self,scope,receive,send):
        if scope["type"]=="http":
            if scope["path"]=="/healthz":return await JSONResponse({"status":"ok","read_only":True})(scope,receive,send)
            if len(TOKEN)<32 or not hmac.compare_digest(dict(scope.get("headers",[])).get(b"authorization",b""),("Bearer "+TOKEN).encode()):
                return await JSONResponse({"error":"unauthorized"},401)(scope,receive,send)
        await app(scope,receive,send)
if __name__=="__main__":
    uvicorn.run(Private(),host="0.0.0.0",port=8080,access_log=False)

