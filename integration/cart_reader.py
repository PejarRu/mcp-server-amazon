"""Read-only cart DOM component for an already-authorized browser page.

Independent adaptation of active-cart scoping from duaragha/amazon-shopping-mcp
(7ed30d8, MIT). No navigation, cookie import, checkout, or challenge handling
beyond stopping. The isolated test harness is not wired to the MCP server.
"""
import re
from decimal import Decimal
from urllib.parse import urlsplit

DOM = r"""() => {
 const clean=n=>(n?.textContent||'').replace(/\s+/g,' ').trim();
 const first=(r,ss)=>{for(const s of ss.split(',')){let v=clean(r.querySelector(s));if(v)return v;}return ''};
 const visible=n=>!!n&&n.getClientRects().length>0&&getComputedStyle(n).visibility!=='hidden';
 if(document.querySelector('#captchacharacters,form[action*="validateCaptcha"],#auth-captcha-image')||/robot check|comprobación de robot/i.test(document.title))
   return {state:'challenge'};
 const nav=first(document,'#nav-link-accountList-nav-line-1');
 if(!/^(hola|hello|hi),?\s+\S/i.test(nav)||/identif[ií]cate|inicia sesi[oó]n|iniciar sesi[oó]n|sign in|acceder/i.test(nav))return {state:'authentication_not_verified'};
 const root=document.querySelector('#activeCartViewForm')||document.querySelector('#sc-active-cart')||document.querySelector('[data-name="Active Items"]');
 const empty=document.querySelector('.sc-your-amazon-cart-is-empty,.sc-empty-cart-banner');
 const explicitEmpty=visible(empty)&&/cesta.*vac[ií]a|carrito.*vac[ií]o|cart is empty|basket is empty/i.test(clean(empty));
 if(!root&&!explicitEmpty)return {state:'cart_not_verified'};
 const rows=[];let skipped=0;const localIds=new Set();
 for(const el of root?.querySelectorAll('.sc-list-item,[data-itemtype=active][data-itemid]')||[]){
   if(!visible(el)||el.parentElement?.closest('.sc-list-item')||['saved','saved-for-later'].includes(el.dataset.itemtype))continue;
   const id=el.getAttribute('data-itemid')||el.getAttribute('data-item-id')||el.getAttribute('data-cart-item-id');
   const title=(el.dataset.producttitle||first(el,'.sc-product-title .a-truncate-full,.sc-product-title,.sc-grid-item-product-title,[data-feature-id="item-title"]')).trim().slice(0,400);
   const asin=el.dataset.asin||el.querySelector('[data-asin]')?.dataset.asin||null;
   if(!id||!title||!/^[A-Z0-9]{10}$/.test(asin||'')){skipped++;continue}
   if(localIds.has(id)){skipped++;continue} localIds.add(id);
   const q=el.querySelector('select[name=quantity],.sc-quantity-textfield,input.sc-update-quantity,[data-action="a-stepper"] input');
   const qty=String(q?.value||first(el,'[data-a-selector="value"],.sc-quantity-stepper [aria-live]')||el.dataset.quantity||'').trim();
   const n=/^\d+$/.test(qty)?Number(qty):null;
   const cb=el.querySelectorAll('input[type=checkbox]');
   const selected=cb.length===1?cb[0].checked:el.dataset.isselected==='1'?true:el.dataset.isselected==='0'?false:null;
   const p=first(el,'.apex-price-to-pay-value .a-offscreen,.sc-product-price,.sc-badge-price-to-pay,.a-price .a-offscreen');
   rows.push({id,asin,title,quantity:Number.isInteger(n)&&n>0&&n<=999?n:null,selected,price_text:p});
 }
 const label=first(document,'#sc-subtotal-label-activecart,#sc-subtotal-label-buybox');
 const count=label.match(/(\d[\d., ]*)\s*(?:producto|art[ií]culo|item|product)/i);
 const subtotal=first(document,'#sc-subtotal-amount-activecart .sc-price,#sc-subtotal-amount-activecart,#sc-subtotal-amount-buybox');
 const more=!!root&&Array.from(root.querySelectorAll('button,a')).some(n=>visible(n)&&/^(?:ver m[aá]s|cargar m[aá]s|show more|load more)(?:\s|$)/i.test(clean(n)));
 return {state:'ready',rows,skipped,explicitEmpty,count:count?count[1].trim():null,subtotal,more};
}"""
SCROLL = r"""() => {
 const root=document.querySelector('#activeCartViewForm')||document.querySelector('#sc-active-cart')||document.querySelector('[data-name="Active Items"]');
 const doc=document.scrollingElement;
 const b=root?.getBoundingClientRect();
 const end=b?Math.min(doc.scrollHeight-window.innerHeight,Math.max(0,window.scrollY+b.bottom-window.innerHeight+30)):doc.scrollHeight-window.innerHeight;
 const current=window.scrollY;
 const next=Math.min(end,current+Math.max(100,Math.floor(window.innerHeight*0.7)));
 if(root&&root.scrollHeight>root.clientHeight+10)root.scrollTop+=Math.max(100,Math.floor(root.clientHeight*0.7));
 window.scrollTo(0,Math.max(0,next));
 const internalBottom=!root||root.scrollTop+root.clientHeight>=root.scrollHeight-4;
 return {bottom:window.scrollY>=end-4&&internalBottom};
}"""

def money(raw):
    if not isinstance(raw,str):return None
    raw=raw.replace("\u00a0"," ").replace("\u202f"," ").strip()
    m=re.fullmatch(r"(?:€\s*([\d., ]+)|([\d., ]+)\s*(?:€|EUR))",raw,re.I)
    if not m:return None
    n=(m[1] or m[2]).strip().replace(" ","")
    if "." in n and "," in n:n=n.replace(".","").replace(",",".") if n.rfind(",")>n.rfind(".") else n.replace(",","")
    elif "," in n:n=n.replace(",",".") if re.fullmatch(r"\d+,\d{1,2}",n) else n.replace(",","") if re.fullmatch(r"\d{1,3}(?:,\d{3})+",n) else ""
    elif re.fullmatch(r"\d{1,3}(?:\.\d{3})+",n):n=n.replace(".","")
    if not re.fullmatch(r"\d+(?:\.\d{1,2})?",n):return None
    v=Decimal(n)
    return {"amount":float(v),"currency":"EUR"} if v<=1000000 else None

def count_value(raw):
    if not isinstance(raw,str) or not re.fullmatch(r"(?:\d+|\d{1,3}(?:[., ]\d{3})+)",raw):return None
    n=int(re.sub(r"\D","",raw))
    return n if n<=10000 else None

def read_progressive_cart(page,max_steps=40,poll_ms=400,fixture=False):
    """Collect active cart rows across bounded scrolls, stop on a challenge.

    Takes an already-open page only. No fallback on blocked HTTP requests and
    no external network policy changes. Fixture mode accepts about:blank only.
    """
    if not 1<=max_steps<=100 or not 100<=poll_ms<=2000:raise ValueError("invalid_bounds")
    def allowed():
        u=urlsplit(page.url)
        return page.url=="about:blank" if fixture else u.scheme=="https" and u.netloc=="www.amazon.es" and u.path in ("/gp/cart/view.html","/cart","/-/en/gp/cart/view.html")
    if not allowed():return {"status":"unexpected_page","complete":False}
    rows={};conflict=False;skipped=0;stable=0;prev=None;counts=set();subtotals=set();bottom=False;stopped="scroll_limit";observed_more=False
    for step in range(1,max_steps+1):
        if not allowed():return {"status":"unexpected_page","complete":False}
        d=page.evaluate(DOM)
        if d["state"]!="ready":return {"status":d["state"],"complete":False,"items":[]}
        count=count_value(d["count"]);subtotal=money(d["subtotal"])
        if count is not None:counts.add(count)
        if subtotal is not None:subtotals.add(subtotal["amount"])
        skipped=max(skipped,d["skipped"])
        observed_more=d["more"]
        for row in d["rows"]:
            key=row["id"]
            item={k:row[k] for k in ("asin","title","quantity","selected")}
            item["unit_price"]=money(row["price_text"])
            if key in rows and rows[key]!=item:conflict=True
            rows[key]=item
            if len(rows)>500:return {"status":"line_limit","complete":False,"items":[]}
        signature=(len(rows),count,subtotal["amount"] if subtotal else None,observed_more)
        stable=stable+1 if signature==prev else 0
        prev=signature
        if bottom and stable>=2:
            stopped="settled_bottom";break
        bottom=page.evaluate(SCROLL)["bottom"]
        page.wait_for_timeout(poll_ms)
    items=[{**item,"line_number":i+1,"url":"https://www.amazon.es/dp/"+item["asin"]} for i,item in enumerate(rows.values())]
    known=sum(i["quantity"] for i in items if i["quantity"] is not None)
    all_known=all(i["quantity"] is not None and i["selected"] is not None for i in items)
    all_selected=all(i["selected"] is True for i in items)
    # A subtotal is generally selected units, not proof of unselected coverage.
    count=next(iter(counts)) if len(counts)==1 else None
    complete=stopped=="settled_bottom" and not conflict and skipped==0 and not observed_more and len(counts)<=1 and len(subtotals)<=1 and (bool(items) and all_known and all_selected and known==count or not items and d["explicitEmpty"])
    selected_units=sum(i["quantity"] for i in items if i["selected"] is True and i["quantity"] is not None) if all_known else None
    unselected_units=sum(i["quantity"] for i in items if i["selected"] is False and i["quantity"] is not None) if all_known else None
    price_sum=None
    if items and all_known and all(i["unit_price"] is not None for i in items if i["selected"] is True):
        price_sum=float(sum(Decimal(str(i["unit_price"]["amount"]))*i["quantity"] for i in items if i["selected"] is True))
    subtotal=next(iter(subtotals)) if len(subtotals)==1 else None
    if complete and items and subtotal is not None and price_sum is not None and abs(price_sum-subtotal)>0.01:
        complete=False;stopped="subtotal_mismatch"
    return {"status":"ok" if complete else "partial","complete":complete,"items":items,"returned_lines":len(items),"known_quantity_sum":known,"reported_subtotal_quantity":count,"subtotal":{"amount":subtotal,"currency":"EUR"} if subtotal is not None else None,"calculated_subtotal":price_sum,"selected_quantity":selected_units,"unselected_quantity":unselected_units,"selected_count_verified":selected_units is not None and count is not None and selected_units==count,"selected_subtotal_verified":price_sum is not None and subtotal is not None and abs(price_sum-subtotal)<=0.01,"scroll_steps":step,"reason":None if complete else "cart_changed_during_read" if conflict or len(counts)>1 or len(subtotals)>1 else stopped if stopped!="settled_bottom" else "full_cart_count_not_verified","source":"rendered_dom","fixture":fixture,"scope":"active_cart","warning":"Full cart coverage may be unverified when some lines are unselected. Subtotal applies to the selected items only. No checkout charges are inferred."}
