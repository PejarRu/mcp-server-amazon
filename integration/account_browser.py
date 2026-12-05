"""Authorized read-only Chromium cart. No raw HTML, payment, or retry on rejection."""
import tempfile
from urllib.parse import urlsplit
from cart_reader import read_progressive_cart
CART="https://www.amazon.es/gp/cart/view.html"
STATIC_HOSTS={"www.amazon.es","m.media-amazon.com","images-na.ssl-images-amazon.com","images-eu.ssl-images-amazon.com"}
CART_PATHS={"/gp/cart/view.html","/cart","/-/en/gp/cart/view.html"}
REJECTIONS={403:"upstream_forbidden",406:"upstream_not_acceptable",429:"upstream_rate_limited",503:"upstream_unavailable"}
def permitted(method,url,nav,resource_type):
    u=urlsplit(url)
    if method!="GET" or u.scheme!="https" or u.username or u.password:return False
    if nav:return u.netloc=="www.amazon.es" and u.path in CART_PATHS
    return u.netloc in STATIC_HOSTS and resource_type in ("script","stylesheet","image","font")
def browser_cookies(jar):
    result=[]
    for r in jar:
        if r.domain not in (".amazon.es","amazon.es","www.amazon.es",".www.amazon.es") or r.is_expired():continue
        d={"name":r.name,"value":r.value,"domain":r.domain,"path":r.path,"httpOnly":r.has_nonstandard_attr("HttpOnly"),"secure":r.secure}
        if r.expires is not None:d["expires"]=r.expires
        result.append(d)
    return result
def read_cart(jar):
    try:from playwright.sync_api import sync_playwright
    except ImportError:return {"status":"browser_unavailable","complete":False}
    cookies=browser_cookies(jar)
    if not any(c["name"].startswith("at-") for c in cookies):return {"status":"authentication_required","complete":False}
    rejected=[];signin=False;blocked=0
    try:
        # Temporary profile in private tmpfs; no copied credentials are persisted.
        with tempfile.TemporaryDirectory(prefix="amazon-browser-") as profile,sync_playwright() as pw:
            ctx=pw.chromium.launch_persistent_context(profile,channel="chromium",headless=True,chromium_sandbox=True,accept_downloads=False,service_workers="block",viewport={"width":1280,"height":800})
            try:
                ctx.add_cookies(cookies)
                def route_handler(route):
                    nonlocal signin,blocked
                    req=route.request;u=urlsplit(req.url)
                    if req.is_navigation_request() and u.hostname=="www.amazon.es" and u.path.startswith("/ap/signin"):signin=True
                    if rejected or not permitted(req.method,req.url,req.is_navigation_request(),req.resource_type):
                        blocked+=1;route.abort()
                    else:route.continue_()
                ctx.route("**/*",route_handler)
                page=ctx.pages[0]
                def response(r):
                    if r.request.is_navigation_request() and r.status in REJECTIONS:rejected.append((r.status,r.headers.get("retry-after")))
                page.on("response",response)
                def rejection():
                    status,retry=rejected[0]
                    return {"status":REJECTIONS[status],"http_status":status,"retry_after_header":retry,"complete":False}
                try:r=page.goto(CART,wait_until="domcontentloaded",timeout=30000)
                except Exception:
                    if rejected:return rejection()
                    return {"status":"authentication_required" if signin else "browser_navigation_failed","complete":False}
                if rejected:return rejection()
                if not r or r.status!=200:return {"status":"upstream_http_error","http_status":r.status if r else None,"complete":False}
                d=read_progressive_cart(page,max_steps=40,poll_ms=400)
                if rejected:return rejection()
                state=d.get("status")
                if state=="challenge":d={**d,"status":"interactive_validation_required"}
                return {**d,"http_status":200,"authenticated":True if state in ("ok","partial") else None,"source":"account_browser","live":True,"blocked_nonread_requests":blocked}
            finally:ctx.close()
    except Exception:return {"status":"browser_unavailable","complete":False}
