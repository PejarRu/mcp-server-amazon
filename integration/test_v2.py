import unittest,tempfile,json
from unittest.mock import patch
from pathlib import Path
from bs4 import BeautifulSoup
import server_v2 as s
def html(x):return BeautifulSoup(x,"html.parser")
class Tests(unittest.TestCase):
 def test_prices(self):
  for v,w in [("1.234,56 €",1234.56),("1,99 €",1.99),("€1,234.56",1234.56)]:self.assertEqual(s.clean_price(v)["amount"],w)
  self.assertIsNone(s.clean_price("$12.99"))
 def test_search(self):
  h=html('<div data-component-type="s-search-result" data-asin="B012345678"><h2><span>Cable</span></h2><span class="a-price"><span class="a-offscreen">5,99 €</span></span></div>')
  self.assertEqual(s.parse_search(h)[0]["price"]["amount"],5.99)
 def test_cart_duplicates(self):
  row=lambda id:f'<div class="sc-list-item" data-itemid="{id}" data-asin="B012345678"><a class="sc-product-title">Cable</a><input class="sc-quantity-textfield" value="2"><input type="checkbox" checked></div>'
  h=html('<div id="sc-active-cart">'+row("a")+row("b")+'</div><div id="sc-subtotal-label-activecart">(4 productos)</div>')
  d=s.parse_cart(h);self.assertEqual(d["returned_lines"],2);self.assertTrue(d["complete"]);self.assertEqual(d["known_quantity_sum"],4)
 def test_unknown_qty(self):
  h=html('<div id="sc-active-cart"><div class="sc-list-item" data-asin="B012345678"><a class="sc-product-title">Cable</a></div></div>')
  d=s.parse_cart(h);self.assertFalse(d["complete"]);self.assertIsNone(d["items"][0]["quantity"])
 def test_empty(self):
  self.assertTrue(s.parse_cart(html('<div class="sc-your-amazon-cart-is-empty">Empty</div>'))["complete"])
 def test_missing_cart(self):
  with self.assertRaises(s.Failure):s.parse_cart(html('<h1>Sign in</h1>'))
 def test_url_guard(self):
  self.assertTrue(s.allowed("https://www.amazon.es/gp/cart/view.html"));self.assertFalse(s.allowed("https://www.amazon.es/checkout"));self.assertFalse(s.allowed("https://evil.example/s"))
 def test_cookies(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/"c.json";p.write_text(json.dumps([{"domain":".amazon.es","name":"at-test","value":"fake","path":"/","secure":True,"session":True},{"domain":".amazon.com","name":"at-foreign","value":"fake","path":"/"}]))
   jar=s.load_cookies(p);self.assertEqual([x.name for x in jar],["at-test"])
 def test_product(self):
  d=s.parse_product(html('<input id="ASIN" value="B012345678"><span id="productTitle">Cable</span><div id="subscriptionPrice"><span class="a-offscreen">4,99 €</span></div>'),"B012345678");self.assertIsNone(d["price"]);self.assertEqual(d["subscription_price"]["amount"],4.99)
class V2Tests(unittest.TestCase):
 def setUp(self):
  s._cache.clear();s._blocked_until=0;s._block_status=None
 def tearDown(self):
  s._cache.clear();s._blocked_until=0;s._block_status=None
 def test_cache(self):
  with patch.object(s,"search_page",return_value={"status":"ok","items":[],"has_next":False}) as loader:
   a=s.search_products("cable");b=s.search_products("cable")
   self.assertFalse(a["cached"]);self.assertTrue(b["cached"]);self.assertEqual(loader.call_count,1)
 def test_cooldown(self):
  s.cooldown("upstream_rate_limited",120)
  with self.assertRaises(s.Failure) as e:s.schedule()
  self.assertEqual(str(e.exception),"upstream_cooldown");self.assertGreater(e.exception.details["retry_after_seconds"],0)
 def test_captcha_stops(self):
  with self.assertRaises(s.Failure):s.inspect_page(html('<form action="/errors/validateCaptcha"></form>'))
  self.assertEqual(s._block_status,"interactive_validation_required")
 def test_prime(self):
  self.assertTrue(s.explicit_prime(html('<i class="a-icon-prime"></i>')))
  self.assertIsNone(s.explicit_prime(html('<div>Try Prime</div>')))
 def test_variants(self):
  payload={"dimensions":["size_name","color_name"],"variationValues":{"size_name":["S","M"],"color_name":["Black","Blue"]},"dimensionToAsinMap":{"1_0":"B012345678","0_1":"B012345679","9_0":"B012345670"},"variationDisplayLabels":{"size_name":"Size","color_name":"Color"}}
  rows=s.variant_map(html('<script>'+json.dumps(payload)+'</script>'))
  self.assertEqual(len(rows),2);self.assertEqual(rows[0]["options"],{"Size":"M","Color":"Black"});self.assertIsNone(rows[0]["price"])
 def test_mismatch(self):
  d=s.parse_product(html('<input id="ASIN" value="B012345679"><span id="productTitle">Cable</span><div id="corePrice_feature_div"><span class="priceToPay"><span class="a-offscreen">5,99 €</span></span></div>'),"B012345678")
  self.assertEqual(d["status"],"partial");self.assertIsNone(d["price"]);self.assertFalse(d["offer_verified"])
 def test_shipping_not_inferred(self):
  d=s.delivery_fields(html('<div id="deliveryBlockMessage"><span class="a-color-price">49,99 €</span> Entrega mañana</div>'))
  self.assertIsNone(d["shipping_cost"])
 def test_explicit_shipping(self):
  d=s.delivery_fields(html('<div id="deliveryBlockMessage">Envío por 3,99 €</div>'))
  self.assertEqual(d["shipping_cost"]["amount"],3.99)
 def test_prime_filter(self):
  with patch.object(s,"search_page",return_value={"status":"ok","items":[{"asin":"B012345678","price":None,"prime_eligible":True,"rating":4.5},{"asin":"B012345679","price":None,"prime_eligible":None,"rating":4.5}],"has_next":False}):
   self.assertEqual(s.search_products("test",prime_only=True)["returned_items"],1)
 def test_js_render_only_after_success(self):
  with patch.object(s,"fetch",return_value=html("<noscript>Enable JavaScript</noscript>")),patch.object(s,"render_public",return_value=html('<div data-component-type="s-search-result" data-asin="B012345678"><h2>Cable</h2></div>')) as render:
   self.assertEqual(s.search_page("cable",1)["source"],"browser");render.assert_called_once()
 def test_never_render_after_rejection(self):
  with patch.object(s,"fetch",side_effect=s.Failure("interactive_validation_required")),patch.object(s,"render_public") as render:
   with self.assertRaises(s.Failure):s.search_page("test",1)
   render.assert_not_called()
 def test_no_render_for_unknown_layout(self):
  with patch.object(s,"fetch",return_value=html("<div>Unknown</div>")),patch.object(s,"render_public") as render:
   with self.assertRaises(s.Failure):s.search_page("test",1)
   render.assert_not_called()
 def test_guest_cart_not_authenticated(self):
  with patch.dict(s.os.environ,{"AMAZON_CART_SOURCE":"http"}),patch.object(s,"fetch",return_value=html('<div id="nav-link-accountList-nav-line-1">Hola, identifícate</div><div class="sc-your-amazon-cart-is-empty"></div>')):
   self.assertEqual(s.view_cart()["status"],"authentication_not_verified")
 def test_price_near_currency(self):
  self.assertEqual(s.clean_price("2 unidades, 19,99 €")["amount"],19.99)
  self.assertIsNone(s.clean_price("19,99 € / 24,99 €"))
 def test_origin_not_inferred(self):
  self.assertIsNone(s.fulfillment(html('<div id="fulfillerInfoFeature_feature_div"><span class="offer-display-feature-text-message">Amazon</span></div>'))["shipping_origin_country"])
  self.assertEqual(s.fulfillment(html('<div id="fulfillerInfoFeature_feature_div"><span class="offer-display-feature-text-message">España</span></div>'))["shipping_origin_country"],"ES")
 def test_conditional_shipping(self):
  d=s.delivery_fields(html('<div id="deliveryBlockMessage"><span data-csa-c-delivery-price="FREE">Entrega GRATIS en pedidos de más de 35 €</span></div>'))
  self.assertIsNone(d["shipping_cost"]);self.assertTrue(d["delivery_options"][0]["conditional"])
 def test_multiple_shipping_options(self):
  d=s.delivery_fields(html('<div id="deliveryBlockMessage"><span data-csa-c-delivery-price="3,99 €" data-csa-c-delivery-time="lunes">Estándar</span><span data-csa-c-delivery-price="6,99 €" data-csa-c-delivery-time="mañana">Urgente</span></div>'))
  self.assertIsNone(d["shipping_cost"]);self.assertEqual(len(d["delivery_options"]),2)
 def test_account_opt_in_not_cached(self):
  with patch.object(s,"authenticated_page",return_value=html('<input id="ASIN" value="B012345678"><span id="productTitle">Cable</span>')) as f:
   a=s.get_product_details("B012345678",personalized=True);b=s.get_product_details("B012345678",personalized=True)
   self.assertTrue(a["personalized"]);self.assertFalse(b["cached"]);self.assertEqual(f.call_count,2);self.assertEqual(len(s._cache),0)
class V21Tests(unittest.TestCase):
 def setUp(self):s._cache.clear();s._blocked_until=0
 def tearDown(self):s._cache.clear();s._blocked_until=0
 def test_reported_false_reviews(self):
  for price in ("19,67 €","19,15 €","36,49 €","58,19 €"):
   h=html('<div data-component-type="s-search-result" data-asin="B012345678"><h2>Producto</h2><span class="s-underline-text">'+price+'</span><span class="a-price"><span class="a-offscreen">'+price+'</span></span></div>')
   d=s.parse_search(h)[0];self.assertIsNone(d["review_count"]);self.assertIsNotNone(d["price"])
 def test_review_label(self):
  self.assertEqual(s.review_count(html('<span aria-label="1.967 valoraciones"></span>')),1967)
  self.assertEqual(s.review_count(html('<a href="/product-reviews/B012345678">1,967</a>')),1967)
  self.assertIsNone(s.review_count(html('<span aria-label="4,7 de 5 estrellas"></span><span class="s-underline-text">58,19 €</span>')))
  self.assertIsNone(s.review_count(html('<span aria-label="19,67 valoraciones"></span>')))
 def test_conflicting_reviews(self):
  self.assertIsNone(s.review_count(html('<span aria-label="123 reseñas"></span><span aria-label="456 valoraciones"></span>')))
 def test_rating(self):
  self.assertEqual(s.rating_value(html('<span class="a-icon-alt">4,7 de 5 estrellas</span>')),4.7)
  self.assertIsNone(s.rating_value(html('<span class="a-icon-alt">50 €</span>')))
 def test_search_delivery_evidence(self):
  h=html('<div data-component-type="s-search-result" data-asin="B012345678"><h2>Cable</h2><div data-cy="delivery-recipe"><span data-csa-c-delivery-price="3,99 €" data-csa-c-delivery-time="lunes">Entrega</span></div></div>')
  d=s.parse_search(h)[0];self.assertEqual(d["shipping_cost"]["amount"],3.99);self.assertEqual(d["delivery_date_text"],"lunes");self.assertFalse(d["offer_verified"]);self.assertIsNone(d["total_cost"])
 def test_import_evidence(self):
  d=s.import_evidence(html('<div id="importFees_feature_div">Depósito de tasas de importación 7,99 €</div>'))
  self.assertEqual(d["import_fees"]["amount"],7.99)
  self.assertIsNone(s.import_evidence(html('<div>Vendido por China</div>'))["import_fees"])
 def test_total_not_inferred(self):
  price={"amount":10,"currency":"EUR"}
  self.assertIsNone(s.cost_fields(price,price,None)["total_cost"])
  self.assertEqual(s.cost_fields(price,price,price,True)["total_cost"]["amount"],30)
 def test_multipage_dedup(self):
  def row(a):return {"asin":a,"price":{"amount":5},"prime_eligible":None,"rating":None}
  with patch.object(s,"search_page",side_effect=[{"status":"ok","items":[row("B012345678")],"has_next":True,"observed_page":1},{"status":"ok","items":[row("B012345678"),row("B012345679")],"has_next":False,"observed_page":2}]) as f:
   d=s.search_products("test",limit=10);self.assertEqual(d["returned_items"],2);self.assertEqual(d["pages_fetched"],2);self.assertTrue(d["complete"]);self.assertEqual(f.call_count,2)
 def test_partial_on_block(self):
  with patch.object(s,"search_page",side_effect=[{"status":"ok","items":[{"asin":"B012345678","price":None,"prime_eligible":None,"rating":None}],"has_next":True},s.Failure("upstream_rate_limited",retry_after_seconds=120)]):
   d=s.search_products("test",limit=5);self.assertEqual(d["status"],"partial");self.assertEqual(d["returned_items"],1);self.assertFalse(d["complete"]);self.assertEqual(d["upstream_error"]["retry_after_seconds"],120)
 def test_repeat_page(self):
  d={"status":"ok","items":[{"asin":"B012345678","price":None,"prime_eligible":None,"rating":None}],"has_next":True}
  with patch.object(s,"search_page",return_value=d) as f:
   r=s.search_products("test",limit=5);self.assertEqual(r["reason"],"repeated_page");self.assertEqual(r["returned_items"],1);self.assertEqual(f.call_count,2)
 def test_unverified_pagination(self):
  d=s.parse_search_page(html('<div data-component-type="s-search-result" data-asin="B012345678"><h2>Cable</h2></div>'))
  self.assertIsNone(d["has_next"])
 def test_missing_session_reason(self):
  with tempfile.TemporaryDirectory() as d:
   with self.assertRaises(s.Failure) as e:s.load_cookies(Path(d)/"missing")
   self.assertEqual(e.exception.details["reason"],"credentials_file_missing")
 def test_product_review_scope(self):
  h=html('<input id="ASIN" value="B012345678"><span id="productTitle">Cable</span><div id="averageCustomerReviews"><span id="acrCustomerReviewText">123 valoraciones</span></div><div aria-label="456 valoraciones"></div>')
  self.assertEqual(s.parse_product(h,"B012345678")["review_count"],123)
 def test_search_seller_explicit(self):
  h=html('<div data-component-type="s-search-result" data-asin="B012345678"><h2>Cable</h2><div data-cy="seller-recipe">Vendido por Tienda X</div><div data-cy="availability-recipe">En stock</div></div>')
  d=s.parse_search(h)[0];self.assertEqual(d["seller"],"Tienda X");self.assertIsNone(d["ships_from"]);self.assertEqual(d["availability"],"En stock")
 def test_import_not_double_counted(self):
  p={"amount":10,"currency":"EUR"}
  self.assertIsNone(s.cost_fields(p,p,p)["total_cost"])
  self.assertEqual(s.cost_fields(p,p,p,False)["total_cost"]["amount"],20)
 def test_retry_after(self):
  self.assertEqual(s.retry_seconds("7200"),7200)
  self.assertEqual(s.retry_seconds("invalid"),120)
  self.assertEqual(s.retry_seconds("1"),30)
class SessionDiagnosticsTests(unittest.TestCase):
 def setUp(self):
  s._blocked_until=0;s._block_status=None
  self.old_client=s._client;s._client=None
 def tearDown(self):
  if s._client:s._client.close()
  s._client=self.old_client;s._blocked_until=0;s._block_status=None
 def test_406_cooldown_no_retry(self):
  import httpx
  calls=[]
  def respond(req):
   calls.append(req.url.path);return httpx.Response(406,headers={"Retry-After":"600"})
  original=httpx.Client
  def factory(*args,**kwargs):return original(*args,transport=httpx.MockTransport(respond),**kwargs)
  with patch.dict(s.os.environ,{"AMAZON_CART_SOURCE":"http"}),patch.object(s.httpx,"Client",side_effect=factory),patch.object(s,"load_cookies",return_value={}):
   d=s.login_status()
   self.assertEqual(d["status"],"upstream_not_acceptable");self.assertIsNone(d["authenticated"]);self.assertEqual(d["http_status"],406);self.assertEqual(d["retry_after_seconds"],600)
   self.assertEqual(s.view_cart()["status"],"upstream_cooldown")
   self.assertEqual(len(calls),1)
 def test_guest_token_alone_not_account(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/"c.json";p.write_text(json.dumps([{"domain":".amazon.es","name":"session-token","value":"fake","path":"/","session":True}]))
   with self.assertRaises(s.Failure) as e:s.load_cookies(p)
   self.assertEqual(e.exception.details["reason"],"no_valid_account_cookie")
 def test_account_cookie_path_mismatch(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/"c.json";p.write_text(json.dumps([{"domain":".amazon.es","name":"at-test","value":"fake","path":"/other","session":True}]))
   with self.assertRaises(s.Failure) as e:s.load_cookies(p)
   self.assertEqual(e.exception.details["reason"],"account_cookie_not_applicable")
class BrowserSnapshotTests(unittest.TestCase):
 def sample(self):
  from datetime import datetime,timezone
  return {"version":1,"captured_at":datetime.now(timezone.utc).isoformat(),"marketplace":"ES","signed_in":True,"items":[{"asin":"B012345678","title":"Cable","quantity":2,"selected":True,"unit_price":{"amount":2.5,"currency":"EUR"},"availability":None,"prime_eligible":None}],"reported_subtotal_quantity":2,"subtotal":{"amount":5,"currency":"EUR"},"explicit_empty":False,"skipped":0,"more_visible":False}
 def test_snapshot_and_stale(self):
  from cart_snapshot import atomic_write,read_snapshot
  from datetime import datetime,timezone,timedelta
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/"cart.json";atomic_write(self.sample(),p)
   a=read_snapshot(p);self.assertTrue(a["complete"]);self.assertFalse(a["live"]);self.assertEqual(a["subtotal"]["amount"],5)
   b=read_snapshot(p,datetime.now(timezone.utc)+timedelta(minutes=16));self.assertEqual(b["status"],"stale_snapshot");self.assertFalse(b["complete"])
 def test_snapshot_no_http(self):
  with patch.dict(s.os.environ,{"AMAZON_CART_SOURCE":"browser_snapshot"}),patch.object(s,"read_snapshot",return_value={"status":"browser_snapshot_required","complete":False}),patch.object(s,"fetch") as f:
   self.assertEqual(s.view_cart()["status"],"browser_snapshot_required");self.assertIsNone(s.login_status()["authenticated"])
   self.assertEqual(s.get_orders()["status"],"account_http_disabled");f.assert_not_called()
 def test_snapshot_reject_extra_fields(self):
  from cart_snapshot import validate
  d=self.sample();d["cookies"]={}
  with self.assertRaises(ValueError):validate(d)
 def test_snapshot_partial_count(self):
  from cart_snapshot import atomic_write,read_snapshot
  d=self.sample();d["reported_subtotal_quantity"]=3
  with tempfile.TemporaryDirectory() as tmp:
   p=Path(tmp)/"cart.json";atomic_write(d,p);self.assertFalse(read_snapshot(p)["complete"])
class LiveBrowserTests(unittest.TestCase):
 def setUp(self):s._blocked_until=0;s._block_status=None
 def tearDown(self):s._blocked_until=0;s._block_status=None
 def test_browser_mode_no_http_fallback(self):
  with patch.dict(s.os.environ,{"AMAZON_CART_SOURCE":"browser"}),patch.object(s,"load_cookies",return_value=[]),patch.object(s,"schedule"),patch.object(s,"browser_read_cart",return_value={"status":"ok","authenticated":True,"complete":True,"items":[]}),patch.object(s,"fetch") as f:
   self.assertEqual(s.view_cart()["source"],"account_browser")
   self.assertTrue(s.login_status()["authenticated"])
   self.assertEqual(s.get_orders()["status"],"account_http_disabled")
   f.assert_not_called()
 def test_browser_rejection_stops(self):
  with patch.dict(s.os.environ,{"AMAZON_CART_SOURCE":"browser"}),patch.object(s,"load_cookies",return_value=[]),patch.object(s,"browser_read_cart",return_value={"status":"upstream_not_acceptable","http_status":406,"retry_after_header":"600","complete":False}) as b:
   d=s.view_cart();self.assertEqual(d["retry_after_seconds"],600);self.assertEqual(s.view_cart()["status"],"upstream_cooldown");self.assertEqual(b.call_count,1)
 def test_network_allowlist(self):
  from account_browser import permitted
  self.assertTrue(permitted("GET","https://www.amazon.es/gp/cart/view.html",True,"document"))
  for method,url,nav,res in [("POST","https://www.amazon.es/gp/cart/view.html",False,"xhr"),("GET","https://www.amazon.es/checkout",True,"document"),("GET","https://www.amazon.es.evil.test/gp/cart/view.html",True,"document"),("GET","https://www.amazon.es/gp/cart/view.html",False,"xhr")]:
   self.assertFalse(permitted(method,url,nav,res))
class AsyncMCPTests(unittest.IsolatedAsyncioTestCase):
 async def test_browser_tool_off_event_loop(self):
  import asyncio
  def offline_browser(jar):
   with self.assertRaises(RuntimeError):asyncio.get_running_loop()
   return {"status":"ok","authenticated":True,"complete":True}
  with patch.dict(s.os.environ,{"AMAZON_CART_SOURCE":"browser"}),patch.object(s,"load_cookies",return_value=[]),patch.object(s,"schedule"),patch.object(s,"browser_read_cart",side_effect=offline_browser):
   self.assertEqual((await s.view_cart_tool())["status"],"ok")
   self.assertTrue((await s.login_status_tool())["authenticated"])
if __name__=="__main__":unittest.main(verbosity=2)

