"""Offline browser integration tests. No account data or remote navigation."""
import tempfile,unittest,os
from playwright.sync_api import sync_playwright
from cart_reader import read_progressive_cart

def row(id,asin="B012345678",qty="1",price="2,50 €",selected=True):
    return f'<div class="sc-list-item" data-itemtype="active" data-itemid="{id}" data-asin="{asin}" data-isselected="{int(selected)}" data-quantity="{qty}" style="height:450px"><span class="sc-product-title">Test {id}</span><span class="sc-product-price">{price}</span></div>'
def doc(rows,count=3,subtotal="7,50 €",extra=""):
    return f'<div id="nav-link-accountList-nav-line-1">Hola, Prueba</div><div id="sc-subtotal-label-activecart">Subtotal ({count} productos)</div><div id="sc-subtotal-amount-activecart">{subtotal}</div><div id="activeCartViewForm">{rows}</div>{extra}'

class CartBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.p=sync_playwright().start()
        cls.ctx=cls.p.chromium.launch_persistent_context(cls.tmp.name,channel="chromium",headless=True,chromium_sandbox=True,accept_downloads=False,service_workers="block",viewport={"width":800,"height":600})
        cls.ctx.route("**/*",lambda route:route.abort())
    @classmethod
    def tearDownClass(cls):
        cls.ctx.close();cls.p.stop();cls.tmp.cleanup()
    def setUp(self):
        self.page=self.ctx.new_page()
    def tearDown(self):
        self.page.close()
    def read(self,html,steps=40):
        self.page.set_content(html)
        return read_progressive_cart(self.page,max_steps=steps,poll_ms=100,fixture=True)
    def test_lazy_load_and_duplicate_asin(self):
        html=doc(row("A")+row("B"),3,extra="<script>let done=false;addEventListener('scroll',()=>{if(!done){done=true;document.querySelector('#activeCartViewForm').insertAdjacentHTML('beforeend',"+repr(row("C"))+")}})</script>")
        result=self.read(html)
        self.assertTrue(result["complete"],result)
        self.assertEqual(result["returned_lines"],3)
        self.assertEqual(len({x["asin"] for x in result["items"]}),1)
    def test_unknown_quantity_is_not_one(self):
        r=self.read(doc(row("A",qty=""),1,"2,50 €"))
        self.assertFalse(r["complete"]);self.assertIsNone(r["items"][0]["quantity"])
    def test_count_mismatch(self):
        self.assertFalse(self.read(doc(row("A"),2,"5,00 €"))["complete"])
    def test_subtotal_mismatch(self):
        r=self.read(doc(row("A"),1,"9,00 €"))
        self.assertFalse(r["complete"]);self.assertEqual(r["reason"],"subtotal_mismatch")
    def test_challenge(self):
        r=self.read('<title>Robot Check</title><input id="captchacharacters">')
        self.assertEqual(r["status"],"challenge")
    def test_guest(self):
        r=self.read(doc(row("A")).replace("Hola, Prueba","Hola, Identifícate"))
        self.assertEqual(r["status"],"authentication_not_verified")
    def test_unselected(self):
        self.assertFalse(self.read(doc(row("A",selected=False),0,"0,00 €"))["complete"])
    def test_scroll_limit(self):
        self.assertFalse(self.read(doc(row("A")+row("B"),2,"5,00 €"),steps=1)["complete"])
    def test_saved_excluded(self):
        r=self.read(doc(row("A"),1,"2,50 €",extra='<div id="saved">'+row("B")+'</div>'))
        self.assertTrue(r["complete"]);self.assertEqual(r["returned_lines"],1)
    def test_selected_count_separate(self):
        r=self.read(doc(row("A")+row("B",qty="2",selected=False),1,"2,50 €"))
        self.assertFalse(r["complete"]);self.assertEqual(r["selected_quantity"],1);self.assertEqual(r["unselected_quantity"],2);self.assertTrue(r["selected_count_verified"]);self.assertTrue(r["selected_subtotal_verified"])
if __name__=="__main__":unittest.main(verbosity=2)
