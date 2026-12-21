"""RetailLens: authenticated retail reporting and inventory workspace."""
import csv
import functools
import hmac
import io
import json
import os
import re
import secrets
import uuid
from datetime import datetime, timezone
from pathlib import Path

from flask import (Flask, Response, abort, flash, g, redirect, render_template,
                   request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash
from analytics import DEMO, MAX_ROWS, analyze_csv, filtered_months
from db import Database

BASE = Path(__file__).resolve().parent
MONTH = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def create_app(config=None):
    app = Flask(__name__)
    local_dir = Path(os.environ.get("DATA_DIR", BASE / "data"))
    on_vercel = bool(os.environ.get("VERCEL")) or os.environ.get("RETAILLENS_HOSTED") == "1"
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY"),
        DATABASE_URL=os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL"),
        DATABASE_PATH=str(local_dir / "retail.sqlite3"),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=on_vercel or os.environ.get("COOKIE_SECURE") == "1",
        PERMANENT_SESSION_LIFETIME=60 * 60 * 12,
    )
    if config:
        app.config.update(config)
    demo_only = on_vercel and not app.config["DATABASE_URL"]
    if on_vercel and not app.config["SECRET_KEY"] and not demo_only:
        @app.route("/", defaults={"path": ""})
        @app.route("/<path:path>")
        def setup_required(path):
            return "RetailLens requires a random SECRET_KEY before enabling hosted accounts.", 503
        return app
    if demo_only and not app.config["SECRET_KEY"]:
        # Read-only mode never stores credentials or accepts writes.
        app.config["SECRET_KEY"] = secrets.token_hex(32)
    if not app.config["SECRET_KEY"]:
        local_dir.mkdir(parents=True, exist_ok=True)
        keyfile = local_dir / ".session-key"
        try:
            fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(secrets.token_hex(32))
        except FileExistsError:
            pass
        app.config["SECRET_KEY"] = keyfile.read_text().strip()
    db = None if demo_only else Database(app.config["DATABASE_URL"], app.config["DATABASE_PATH"])
    if db is not None:
        db.init()
        app.extensions["retail_db"] = db
    dummy_hash = None if demo_only else generate_password_hash(secrets.token_hex(32))

    @app.before_request
    def start_request():
        if demo_only:
            # Public benchmark has no identity, no database, and no account state.
            # Reject all mutations before parsing uploads or credentials.
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                abort(503, "A PostgreSQL database must be connected before account or shop data can be saved.")
            g.user = None
            g.report_view = bool(session.get("public_report"))
            return
        g.user = db.one("SELECT id,email,shop FROM users WHERE id=?", (session.get("user_id"),)) if session.get("user_id") else None
        if request.method == "POST":
            if not hmac.compare_digest(str(session.get("csrf", "")), str(request.form.get("csrf", ""))) or not session.get("csrf"):
                abort(400, "Invalid or expired form. Reload the page and try again.")
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)

    @app.after_request
    def protect(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        return response

    def signed_in(fn):
        @functools.wraps(fn)
        def wrapped(*args, **kwargs):
            if not g.user:
                return redirect(url_for("login"))
            return fn(*args, **kwargs)
        return wrapped

    def reporting_access(fn):
        @functools.wraps(fn)
        def wrapped(*args, **kwargs):
            if not g.user and not (demo_only and g.get("report_view")):
                return redirect(url_for("login"))
            return fn(*args, **kwargs)
        return wrapped

    def source():
        if demo_only:
            return DEMO, False
        preference = db.one("SELECT source FROM preferences WHERE user_id=?", (g.user["id"],))
        row = db.one("SELECT payload,uploaded_at FROM datasets WHERE user_id=?", (g.user["id"],))
        if preference and preference["source"] == "shop" and row:
            return json.loads(row["payload"]), True
        return DEMO, bool(row)

    def selection(data):
        def month(name):
            value = request.args.get(name, "")
            return value if MONTH.fullmatch(value) else ""
        start, end = month("start"), month("end")
        if start and end and start > end:
            start, end = end, start
        return start, end, filtered_months(data, start, end)

    def inventory_rows():
        if demo_only:
            return []
        return db.all("SELECT sku,description,on_hand,reorder_level,updated_at FROM inventory WHERE user_id=? ORDER BY sku", (g.user["id"],))

    @app.template_filter("money")
    def money(n):
        return "£{:,.2f}".format(n or 0)
    @app.template_filter("num")
    def num(n):
        return "{:,}".format(int(n or 0))
    @app.template_filter("pct")
    def pct(n):
        return "{:.1%}".format(n or 0)
    @app.context_processor
    def template_globals():
        return {"csrf": session.get("csrf"), "current_user": g.get("user"), "demo_only": demo_only, "report_view": demo_only and g.get("report_view", False) and request.endpoint in ("dashboard", "sales", "products", "customers", "bundles", "eda", "export")}

    @app.get("/")
    def index():
        if g.user:
            return redirect(url_for("dashboard"))
        return render_template("landing.html")

    @app.get("/reports")
    def public_reports():
        if not demo_only:
            return redirect(url_for("dashboard" if g.user else "login"))
        session["public_report"] = True
        return redirect(url_for("dashboard"))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            email = request.form.get("email", "").strip().casefold()[:254]
            password = request.form.get("password", "")[:256]
            user = db.one("SELECT * FROM users WHERE email=?", (email,))
            correct = check_password_hash(user["password_hash"] if user else dummy_hash, password)
            if user and correct:
                session.clear()
                session["user_id"] = user["id"]
                session["csrf"] = secrets.token_urlsafe(32)
                session.permanent = True
                return redirect(url_for("dashboard"))
            flash("Invalid email or password.", "error")
        return render_template("auth.html", mode="login")

    @app.route("/signup", methods=["GET", "POST"])
    def signup():
        if g.user:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            email = request.form.get("email", "").strip().casefold()
            shop = request.form.get("shop", "").strip()
            password = request.form.get("password", "")
            if not EMAIL.fullmatch(email) or len(email) > 254 or not 2 <= len(shop) <= 100 or not 12 <= len(password) <= 256:
                flash("Enter a valid email, shop name and password (12–256 characters).", "error")
            elif password != request.form.get("confirm", ""):
                flash("Passwords do not match.", "error")
            else:
                uid = str(uuid.uuid4())
                created = db.execute("INSERT INTO users(id,email,password_hash,shop,created_at) VALUES(?,?,?,?,?) ON CONFLICT(email) DO NOTHING",
                                     (uid,email,generate_password_hash(password),shop,now()))
                if created:
                    session.clear()
                    session["user_id"] = uid
                    session["csrf"] = secrets.token_urlsafe(32)
                    session.permanent = True
                    return redirect(url_for("dashboard"))
                flash("Unable to create an account with those details. Try signing in.", "error")
        return render_template("auth.html", mode="signup")

    @app.post("/logout")
    @signed_in
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.post("/source")
    @signed_in
    def switch_source():
        desired = request.form.get("source")
        if desired not in ("demo","shop"):
            abort(400)
        if desired == "shop" and not db.one("SELECT user_id FROM datasets WHERE user_id=?", (g.user["id"],)):
            flash("Upload sales data first.", "error")
            return redirect(url_for("data_page"))
        db.execute("INSERT INTO preferences(user_id,source) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET source=excluded.source", (g.user["id"], desired))
        return redirect(url_for("dashboard"))

    @app.get("/dashboard")
    @reporting_access
    def dashboard():
        data, has_upload = source()
        start,end,months = selection(data)
        sales = sum(m["sales_gbp"] for m in months)
        baskets = sum(m["invoices"] for m in months)
        inv = inventory_rows()
        return render_template("dashboard.html", data=data, has_upload=has_upload, start=start,end=end,months=months,
                               sales=sales,baskets=baskets,avg=sales/baskets if baskets else 0,
                               low=sum(x["on_hand"] <= x["reorder_level"] for x in inv), inventory_count=len(inv))

    @app.get("/sales")
    @reporting_access
    def sales():
        data, has_upload = source()
        start,end,months = selection(data)
        return render_template("sales.html", data=data,has_upload=has_upload,start=start,end=end,months=months)

    @app.get("/products")
    @reporting_access
    def products():
        data,has_upload = source()
        search = request.args.get("q","").strip()[:100]
        sort = request.args.get("sort","units")
        sort = sort if sort in ("units","sales_gbp") else "units"
        catalogue=data["top_revenue"] if data["benchmark"] and sort=="sales_gbp" else data["products"]
        rows = sorted((p for p in catalogue if search.casefold() in (p["stock_code"]+" "+p["description"]).casefold()), key=lambda p:(-p[sort],p["stock_code"]))
        return render_template("products.html",data=data,has_upload=has_upload,rows=rows[:250],total=len(rows),q=search,sort=sort)

    @app.get("/customers")
    @reporting_access
    def customers():
        data,has_upload=source()
        total=sum(r["customers"] for r in data["frequency"])
        repeat=sum(r["customers"] for r in data["frequency"] if r["invoice_band"]!="1")
        return render_template("customers.html",data=data,has_upload=has_upload,total=total,repeat_rate=repeat/total if total else 0)

    @app.get("/bundles")
    @reporting_access
    def bundles():
        data,has_upload=source()
        scope=request.args.get("segment","all")
        if scope not in ("all","0","1","2"):
            scope="all"
        def number(key,default,lo,hi):
            try:
                return min(hi,max(lo,float(request.args.get(key,default))))
            except ValueError:
                return default
        confidence=number("confidence",35 if data["benchmark"] else 10,0,100)
        pairs=number("pairs",20 if data["benchmark"] else 2,1,1000)
        lift=number("lift",1,0,100)
        q=request.args.get("q","").strip()[:100].casefold()
        rows=[r for r in data["rules"] if ((scope=="all" and r["all_segments"]) or (scope!="all" and str(r["segment"])==scope))
              and (r.get("test_confidence") or 0)>=confidence/100 and (r.get("pair_count") or 0)>=pairs
              and (r.get("test_lift") or 0)>=lift
              and q in (r["lhs_description"]+" "+r["rhs_description"]+" "+r["lhs"]+" "+r["rhs"]).casefold()]
        rows.sort(key=lambda r:-(r.get("test_lift") or 0))
        return render_template("bundles.html",data=data,has_upload=has_upload,rows=rows,scope=scope,confidence=confidence,pairs=pairs,lift=lift,q=q)

    @app.get("/eda")
    @reporting_access
    def eda():
        data,has_upload=source()
        start,end,months=selection(data)
        return render_template("eda.html",data=data,has_upload=has_upload,start=start,end=end,months=months)

    @app.route("/inventory", methods=["GET","POST"])
    @signed_in
    def inventory():
        data,has_upload=source()
        if request.method=="POST":
            sku=request.form.get("sku","").strip().upper()
            desc=request.form.get("description","").strip()
            try:
                on_hand=int(request.form.get("on_hand",""))
                reorder=int(request.form.get("reorder_level",""))
                if not sku or len(sku)>100 or not desc or len(desc)>200 or not 0<=on_hand<=1_000_000_000 or not 0<=reorder<=1_000_000_000:
                    raise ValueError()
            except ValueError:
                flash("Enter a SKU, description and valid non-negative stock quantities.", "error")
                return redirect(url_for("inventory"))
            db.execute("""INSERT INTO inventory(user_id,sku,description,on_hand,reorder_level,updated_at) VALUES(?,?,?,?,?,?)
                        ON CONFLICT(user_id,sku) DO UPDATE SET description=excluded.description,on_hand=excluded.on_hand,
                        reorder_level=excluded.reorder_level,updated_at=excluded.updated_at""",
                       (g.user["id"],sku,desc,on_hand,reorder,now()))
            flash("Stock item saved.", "success")
            return redirect(url_for("inventory"))
        rows=inventory_rows()
        return render_template("inventory.html",data=data,has_upload=has_upload,rows=rows,low=sum(x["on_hand"]<=x["reorder_level"] for x in rows))

    @app.post("/inventory/delete")
    @signed_in
    def inventory_delete():
        db.execute("DELETE FROM inventory WHERE user_id=? AND sku=?", (g.user["id"],request.form.get("sku","")))
        flash("Stock item removed.", "success")
        return redirect(url_for("inventory"))

    @app.route("/data", methods=["GET","POST"])
    @signed_in
    def data_page():
        data,has_upload=source()
        if request.method=="POST":
            f=request.files.get("sales_csv")
            if not f or not f.filename.lower().endswith(".csv"):
                flash("Select a UTF-8 CSV file.", "error")
            else:
                try:
                    result=analyze_csv(f.read(),f.filename)
                    db.execute("INSERT INTO datasets(user_id,payload,uploaded_at) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET payload=excluded.payload,uploaded_at=excluded.uploaded_at",
                               (g.user["id"],json.dumps(result,ensure_ascii=False,allow_nan=False),now()))
                    db.execute("INSERT INTO preferences(user_id,source) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET source=excluded.source",(g.user["id"],"shop"))
                    flash("Sales dataset imported. Your shop analytics are ready.", "success")
                    return redirect(url_for("dashboard"))
                except (ValueError, UnicodeDecodeError, csv.Error) as exc:
                    flash(str(exc), "error")
            return redirect(url_for("data_page"))
        return render_template("data.html",data=data,has_upload=has_upload,max_rows=MAX_ROWS)

    @app.post("/data/delete")
    @signed_in
    def remove_data():
        db.execute("DELETE FROM datasets WHERE user_id=?", (g.user["id"],))
        db.execute("INSERT INTO preferences(user_id,source) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET source=excluded.source",(g.user["id"],"demo"))
        flash("Uploaded analytics deleted.", "success")
        return redirect(url_for("data_page"))

    @app.get("/export/<kind>")
    @reporting_access
    def export(kind):
        data,_=source()
        if kind=="sales":
            _,_,rows=selection(data)
            fields=["month","invoices","sales_gbp"]
        elif kind=="products":
            sort=request.args.get("sort","units")
            if data["benchmark"] and sort=="sales_gbp":
                rows=data["top_revenue"];fields=["stock_code","description","sales_gbp"]
            else:
                rows=data["products"];fields=["stock_code","description","units","sales_gbp"]
        elif kind=="inventory":
            if not g.user:
                return redirect(url_for("login"))
            rows=inventory_rows();fields=["sku","description","on_hand","reorder_level","updated_at"]
        else:
            abort(404)
        output=io.StringIO(); writer=csv.DictWriter(output,fieldnames=fields);writer.writeheader()
        def cell(v):
            return "'"+v if isinstance(v,str) and v.lstrip().startswith(("=","+","-","@")) else v
        for r in rows:
            writer.writerow({k:cell(r[k]) for k in fields})
        return Response(output.getvalue(),mimetype="text/csv",headers={"Content-Disposition":f"attachment; filename=retail-{kind}.csv"})

    @app.get("/sample.csv")
    @signed_in
    def sample_csv():
        return Response("InvoiceNo,StockCode,Description,Quantity,InvoiceDate,UnitPrice,CustomerID,Country\n",mimetype="text/csv",headers={"Content-Disposition":"attachment; filename=sales-template.csv"})

    @app.route("/settings",methods=["GET","POST"])
    @signed_in
    def settings():
        data,has_upload=source()
        if request.method=="POST":
            name=request.form.get("shop","").strip()
            if 2<=len(name)<=100:
                db.execute("UPDATE users SET shop=? WHERE id=?",(name,g.user["id"]))
                flash("Shop settings saved.", "success")
            else:
                flash("Shop name must be 2–100 characters.", "error")
            return redirect(url_for("settings"))
        return render_template("settings.html",data=data,has_upload=has_upload)

    @app.errorhandler(413)
    def too_large(exc):
        return "File too large. Maximum upload size: 10 MB.",413

    @app.get("/health")
    def health():
        if demo_only:
            return {"status":"ok", "mode":"read-only benchmark", "database":"not configured"}
        db.one("SELECT 1")
        return {"status":"ok"}
    return app

app = create_app()
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT","8000")))
