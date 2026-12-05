/* User-initiated read of an already-open Amazon.es cart. No requests, clicks, cookies or raw HTML exports. */
function captureAmazonCart() {
  if (location.origin !== "https://www.amazon.es" || !/^\/(?:-\/en\/)?(?:gp\/cart\/view\.html|cart)\/?$/.test(location.pathname))
    return {error:"Abre tu cesta de Amazon.es en la pestaña activa."};
  const text = n => (n?.textContent || "").replace(/\s+/g," ").trim();
  const first = (r,s) => {for(const k of s.split(",")){const v=text(r.querySelector(k));if(v)return v;}return "";};
  const visible = n => !!n && n.getClientRects().length > 0 && getComputedStyle(n).visibility !== "hidden";
  const nav = first(document,"#nav-link-accountList-nav-line-1");
  if (!/^(hola|hello|hi),?\s+\S/i.test(nav) || /identif[ií]cate|inicia sesi[oó]n|iniciar sesi[oó]n|sign in|acceder/i.test(nav))
    return {error:"No se ha podido confirmar una sesión iniciada en la página."};
  const root = document.querySelector("#sc-active-cart") || document.querySelector("#activeCartViewForm");
  const empty = document.querySelector(".sc-your-amazon-cart-is-empty,.sc-empty-cart-banner");
  const emptyText = text(empty);
  const explicitEmpty = visible(empty) && /cesta.*vac[ií]a|carrito.*vac[ií]o|cart is empty|basket is empty/i.test(emptyText);
  if (!root && !explicitEmpty) return {error:"No se reconoce la cesta activa."};
  function count(v) {
    v=String(v??"").trim();
    if(!/^(?:\d+|\d{1,3}(?:[., ]\d{3})+)$/.test(v))return null;
    const n=Number(v.replace(/[., ]/g,""));
    return Number.isSafeInteger(n)&&n>=0&&n<=10000?n:null;
  }
  function price(v) {
    const m=String(v||"").replace(/\u00a0|\u202f/g," ").trim().match(/^(?:€\s*([0-9][0-9., ]*)|([0-9][0-9., ]*)\s*€|([0-9][0-9., ]*)\s*EUR)$/i);
    if(!m)return null;
    let n=(m[1]||m[2]||m[3]).replace(/ /g,"");
    if(n.includes(",")&&n.includes("."))n=n.lastIndexOf(",")>n.lastIndexOf(".")?n.replace(/\./g,"").replace(",","."):n.replace(/,/g,"");
    else if(n.includes(","))n=/,\d{1,2}$/.test(n)?n.replace(",","."):n.replace(/,/g,"");
    else if(/\.\d{3}$/.test(n))n=n.replace(/\./g,"");
    if(!/^\d+(?:\.\d{1,2})?$/.test(n))return null;
    const a=Number(n);return Number.isFinite(a)&&a<=1000000?{amount:a,currency:"EUR"}:null;
  }
  const items=[];let skipped=0;const seen=new Set();
  for(const el of root?.querySelectorAll(".sc-list-item,[data-itemtype=active][data-itemid]")||[]){
    if(!visible(el)||el.parentElement?.closest(".sc-list-item")||["saved","saved-for-later"].includes(el.dataset.itemtype))continue;
    const id=el.getAttribute("data-itemid")||el.getAttribute("data-item-id")||el.getAttribute("data-cart-item-id");
    if(id&&seen.has(id))continue;if(id)seen.add(id);
    const title=first(el,".sc-product-title .a-truncate-full,.sc-product-title,.sc-grid-item-product-title,[data-feature-id='item-title']").slice(0,400);
    if(!title||items.length>=200){skipped++;continue;}
    const asin=el.getAttribute("data-asin")||el.querySelector("[data-asin]")?.getAttribute("data-asin");
    const q=el.querySelector("select[name=quantity],.sc-quantity-textfield,input.sc-update-quantity,[data-action='a-stepper'] input");
    let quantity=count(q?.value||first(el,"[data-a-selector='value'],.sc-quantity-stepper [aria-live]")||el.dataset.quantity);
    if(quantity===0||quantity>999)quantity=null;
    const boxes=el.querySelectorAll("input[type=checkbox]");
    const selected=boxes.length===1?boxes[0].checked:el.dataset.isselected==="1"?true:el.dataset.isselected==="0"?false:null;
    const av=first(el,".sc-product-availability");
    const availability=/no disponible|agotado|out of stock|unavailable/i.test(av)?"out_of_stock":/en stock|in stock|disponible/i.test(av)?"in_stock":null;
    items.push({asin:/^[A-Z0-9]{10}$/.test(asin||"")?asin:null,title,quantity,selected,unit_price:price(first(el,".apex-price-to-pay-value .a-offscreen,.sc-product-price,.sc-badge-price-to-pay,.a-price .a-offscreen")),availability,prime_eligible:el.dataset.isprimeasin==="1"||!!el.querySelector(".a-icon-prime,[aria-label='Prime']")?true:el.dataset.isprimeasin==="0"?false:null});
  }
  if(!items.length&&!explicitEmpty)return {error:"No se han encontrado líneas verificables. No se exportará una cesta vacía por error."};
  const label=first(document,"#sc-subtotal-label-activecart,#sc-subtotal-label-buybox");
  const m=label.match(/(\d[\d., ]*)\s*(?:producto|art[ií]culo|item|product)/i);
  const more=!!root&&Array.from(root.querySelectorAll("button,a")).some(n=>visible(n)&&/^(?:ver m[aá]s|cargar m[aá]s|show more|load more)(?:\s|$)/i.test(text(n)));
  return {version:1,captured_at:new Date().toISOString(),marketplace:"ES",signed_in:true,items,reported_subtotal_quantity:m?count(m[1]):null,subtotal:price(first(document,"#sc-subtotal-amount-activecart .sc-price,#sc-subtotal-amount-activecart,#sc-subtotal-amount-buybox")),explicit_empty:explicitEmpty&&!items.length,skipped:Math.min(skipped,200),more_visible:more};
}
if(typeof module!=="undefined")module.exports={captureAmazonCart};
if(typeof document!=="undefined"&&typeof chrome!=="undefined"){
  const button=document.getElementById("amazon-cart-export");
  const message=document.getElementById("amazon-cart-message");
  button?.addEventListener("click",async()=>{
    button.disabled=true;message.className="note";message.textContent="Leyendo únicamente la cesta abierta…";
    try{
      const [tab]=await chrome.tabs.query({active:true,currentWindow:true});
      if(!tab?.id||!/^https:\/\/www\.amazon\.es\/(?:-\/en\/)?(?:gp\/cart\/view\.html|cart)(?:[/?#]|$)/.test(tab.url||""))throw Error("Abre tu cesta de Amazon.es en la pestaña activa.");
      const [res]=await chrome.scripting.executeScript({target:{tabId:tab.id},func:captureAmazonCart});
      const snapshot=res?.result;if(!snapshot||snapshot.error)throw Error(snapshot?.error||"No se pudo leer la cesta.");
      const reply=await chrome.runtime.sendNativeMessage("com.mcp.credentials",{output_format:"amazon_cart_snapshot",snapshot});
      if(!reply?.success)throw Error(reply?.error||"No se pudo guardar la captura.");
      message.textContent="Cesta guardada en Oracle: "+reply.lines+" líneas. No se ha modificado la cesta.";
      message.className="message success";
    }catch(e){message.textContent=e.message||"Error de exportación";message.className="message error";}
    finally{button.disabled=false;}
  });
}
