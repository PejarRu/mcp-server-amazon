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
  with patch.object(s,"search_page",return_value={"status":"ok","items":[{"price":None,"prime_eligible":True,"rating":4.5},{"price":None,"prime_eligible":None,"rating":4.5}],"has_next":False}):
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
  with patch.object(s,"fetch",return_value=html('<div id="nav-link-accountList-nav-line-1">Hola, identifícate</div><div class="sc-your-amazon-cart-is-empty"></div>')):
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
if __name__=="__main__":unittest.main(verbosity=2)

