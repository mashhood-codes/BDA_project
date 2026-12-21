import io
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

# Avoid writing development database into project during tests.
_TEST_DATA = tempfile.TemporaryDirectory()
os.environ["DATA_DIR"] = _TEST_DATA.name

from app import create_app
from analytics import analyze_csv, DEMO

CSV = b"""InvoiceNo,StockCode,Description,Quantity,InvoiceDate,UnitPrice,CustomerID,Country
1,SKU1,Apple,2,2025-01-02,10,C1,Pakistan
1,SKU2,Banana,1,2025-01-02,15,C1,Pakistan
2,SKU1,Apple,3,2025-02-01,10,C1,Pakistan
3,SKU3,Carrot,1,2025-02-01,5,C2,UK
3,SKU3,Carrot,1,2025-02-01,5,C2,UK
C4,SKU3,Carrot,-1,2025-02-02,5,C2,UK
"""

class TestApplication(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.app=create_app({"TESTING":True,"SECRET_KEY":"test-only","DATABASE_PATH":str(Path(self.tmp.name)/"db.sqlite"),"SESSION_COOKIE_SECURE":False,"DATABASE_URL":None})
        self.client=self.app.test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def csrf(self, client=None):
        client=client or self.client
        with client.session_transaction() as s:
            return s["csrf"]

    def signup(self, client=None, email="one@example.test", shop="One Store"):
        client=client or self.client
        client.get("/signup")
        response=client.post("/signup",data={"csrf":self.csrf(client),"email":email,"shop":shop,"password":"long-test-password","confirm":"long-test-password"})
        self.assertEqual(response.status_code,302)

    def post(self,path,data,client=None,**kwargs):
        client=client or self.client
        return client.post(path,data={"csrf":self.csrf(client),**data},**kwargs)

    def test_auth_navigation_and_logout(self):
        self.assertEqual(self.client.get("/dashboard").status_code,302)
        self.assertIn(b"Create account",self.client.get("/").data)
        self.signup()
        for route in ("dashboard","sales","products","customers","bundles","eda","inventory","data","settings","health","products?sort=sales_gbp"):
            self.assertEqual(self.client.get("/"+route).status_code,200,route)
        self.assertIn(b"REGency".lower(),self.client.get("/products?sort=sales_gbp").data.lower())
        self.assertEqual(self.post("/logout",{}).status_code,302)
        self.assertEqual(self.client.get("/sales").status_code,302)
        self.client.get("/login")
        r=self.post("/login",{"email":"one@example.test","password":"wrong"})
        self.assertIn(b"Invalid email or password",r.data)
        self.assertEqual(self.post("/login",{"email":"one@example.test","password":"long-test-password"}).status_code,302)
        self.assertNotIn("long-test-password",self.app.extensions["retail_db"].one("SELECT password_hash FROM users")["password_hash"])

    def test_csrf_and_inventory_isolation(self):
        self.signup()
        item={"sku":"SKU-99","description":"Private stock","on_hand":"2","reorder_level":"5"}
        self.assertEqual(self.client.post("/inventory",data=item).status_code,400)
        self.assertEqual(self.post("/inventory",item).status_code,302)
        self.assertIn(b"Private stock",self.client.get("/inventory").data)
        self.assertIn(b"Reorder",self.client.get("/inventory").data)
        other=self.app.test_client()
        self.signup(other,"two@example.test","Other Store")
        self.assertNotIn(b"Private stock",other.get("/inventory").data)
        self.post("/inventory/delete",{"sku":"SKU-99"},client=other)
        self.assertIn(b"SKU-99",self.client.get("/export/inventory").data)
        self.post("/inventory",{"sku":"SKU-99","description":"Private stock","on_hand":"20","reorder_level":"5"})
        self.assertIn(b"In stock",self.client.get("/inventory").data)
        self.post("/inventory/delete",{"sku":"SKU-99"})
        self.assertNotIn(b"SKU-99",self.client.get("/export/inventory").data)

    def test_upload_filter_exports_and_isolation(self):
        self.signup()
        r=self.post("/data",{"sales_csv":(io.BytesIO(CSV),"store.csv")},content_type="multipart/form-data")
        self.assertEqual(r.status_code,302)
        page=self.client.get("/dashboard").data
        self.assertIn(b"store.csv",page)
        self.assertIn("£70.00".encode(),page)
        export=self.client.get("/export/sales?start=2025-02&end=2025-02").data
        self.assertIn(b"2025-02,2,35.0",export)
        self.assertNotIn(b"2025-01",export)
        self.assertIn(b"Apple",self.client.get("/products?q=SKU1").data)
        other=self.app.test_client()
        self.signup(other,"other@example.test","Other")
        self.assertNotIn(b"store.csv",other.get("/dashboard").data)
        self.assertNotIn(b"Apple",other.get("/export/products").data)
        for path in ("customers","bundles","eda","sales","products"):
            self.assertEqual(self.client.get("/"+path).status_code,200,path)
        self.post("/source",{"source":"demo"})
        self.assertIn(b"UCI Online Retail II",self.client.get("/dashboard").data)
        self.post("/source",{"source":"shop"})
        self.assertIn(b"store.csv",self.client.get("/dashboard").data)
        self.post("/data/delete",{})
        self.assertNotIn(b"store.csv",self.client.get("/dashboard").data)

    def test_hosted_demo_is_read_only(self):
        with patch.dict(os.environ, {"VERCEL":"1"}, clear=True):
            app=create_app({"TESTING":True,"DATABASE_URL":None,"SECRET_KEY":"test-demo-secret"})
        client=app.test_client()
        self.assertNotIn("retail_db",app.extensions)
        home=client.get("/")
        self.assertEqual(home.status_code,200)
        self.assertIn(b"Create account",home.data)
        self.assertIn(b"Sign in",home.data)
        self.assertEqual(client.get("/dashboard").status_code,302)
        self.assertEqual(client.get("/reports",follow_redirects=True).status_code,200)
        self.assertIn(b"Published historical analytics",client.get("/dashboard").data)
        for route in ("sales","products","customers","bundles","eda","login","signup","export/sales"):
            self.assertEqual(client.get("/"+route).status_code,200,route)
        for route in ("inventory","data","settings","export/inventory"):
            self.assertEqual(client.get("/"+route).status_code,302,route)
        self.assertEqual(client.get("/health").json["database"],"not configured")
        for route in ("signup","login","inventory","inventory/delete","data","data/delete","source","settings"):
            self.assertEqual(client.post("/"+route,data={"email":"test@example.test"}).status_code,503,route)

    def test_import_audit(self):
        data=analyze_csv(CSV,"store.csv")
        self.assertEqual(data["quality"]["raw_invoice_lines"],6)
        self.assertEqual(data["quality"]["eligible_invoices"],3)
        self.assertEqual(data["quality"]["exact_duplicate_lines_removed"],1)
        self.assertEqual(data["quality"]["unique_rows_by_status"]["cancellation"],1)
        self.assertEqual(data["products"][0]["units"],5)
        self.assertEqual(data["frequency"][1]["customers"],1)
        self.assertEqual(DEMO["quality"]["raw_invoice_lines"],1067371)
        self.assertEqual(DEMO["top_revenue"][0]["stock_code"],"22423")
        with self.assertRaises(ValueError):
            analyze_csv(b"invalid,headers\n1,2\n","bad.csv")

if __name__=="__main__":
    unittest.main()
