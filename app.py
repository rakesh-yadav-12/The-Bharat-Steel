import os, io, re, random, json
from datetime import datetime
from functools import wraps
HERE = os.path.dirname(os.path.abspath(__file__))
if os.path.exists(os.path.join(HERE, ".env")):
    for _l in open(os.path.join(HERE, ".env"), encoding="utf-8"):
        _l = _l.strip()
        if _l and not _l.startswith("#") and "=" in _l:
            _k, _v = _l.split("=", 1); os.environ.setdefault(_k.strip(), _v.strip())
from bson import ObjectId
from flask import Flask, render_template, request, redirect, url_for, flash, session, abort, send_file
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__); app.secret_key = os.getenv("SECRET_KEY", "change-me")
lm = LoginManager(app); lm.login_view = "login"
CONTACT = dict(whatsapp=os.getenv("WHATSAPP", "919999999999"), phone=os.getenv("PHONE", "+919999999999"), email=os.getenv("EMAIL", "sales@bharatsteel.in"))

def connect():
    try:
        from pymongo import MongoClient
        c = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017"), serverSelectionTimeoutMS=2500); c.admin.command("ping")
        print("MongoDB connected."); return c[os.getenv("MONGO_DB", "bharatsteel")]
    except Exception as e:
        import mongomock
        print("\n!! MongoDB not reachable (%s)\n!! Running with a TEMPORARY in-memory database. Data is lost when you stop the app.\n!! Start MongoDB or set MONGO_URI in .env to keep data.\n" % type(e).__name__)
        return mongomock.MongoClient()[os.getenv("MONGO_DB", "bharatsteel")]
db = connect()

def oid(i):
    try: return ObjectId(i)
    except Exception: abort(404)
def fx(d):
    if d: d["id"] = str(d["_id"])
    return d
def many(col, q=None, sort=None, limit=0):
    cur = db[col].find(q or {})
    if sort: cur = cur.sort(*sort)
    if limit: cur = cur.limit(limit)
    return [fx(d) for d in cur]
def one(col, i): return fx(db[col].find_one({"_id": oid(i)}) or abort(404))
def slug(s): return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")

class User(UserMixin):
    def __init__(s, d): s.id = str(d["_id"]); s.name = d["name"]; s.role = d["role"]; s.vendor = d.get("vendor")
@lm.user_loader
def load(i):
    try: d = db.users.find_one({"_id": ObjectId(i)})
    except Exception: return None
    return User(d) if d else None
def role_required(*roles):
    def d(f):
        @wraps(f)
        @login_required
        def w(*a, **k):
            if current_user.role not in roles: abort(403)
            return f(*a, **k)
        return w
    return d
def visitors_count(): return db.ratings.count_documents({})
def rating_summary():
    rs = [r["rating"] for r in db.ratings.find({}, {"rating": 1})]
    return dict(count=len(rs), avg=round(sum(rs) / len(rs), 1) if rs else 0)
@app.context_processor
def ctx(): return dict(C=CONTACT, cats=many("categories"), active_clients=visitors_count(), RS=rating_summary())

@app.route("/")
def index(): return render_template("index.html", featured=many("products", limit=4), latest=many("products", sort=("_id", -1), limit=4))
DID_RE = re.compile(r"^[A-Za-z0-9-]{16,64}$")
@app.route("/api/rate", methods=["POST"])
def api_rate():
    """Store a welcome-screen rating. Each device counts once: a device is recognised by a long-lived cookie
    and by the id kept in the browser's localStorage, so repeat ratings from the same device never raise the total."""
    d = request.get_json(silent=True) or {}
    try: rating = int(d.get("rating")); assert 1 <= rating <= 5
    except Exception: return {"error": "invalid rating"}, 400
    ids = [x for x in {request.cookies.get("bs_did"), d.get("device_id")} if x and DID_RE.match(str(x))]
    if not ids: return {"error": "invalid device"}, 400
    ex = db.ratings.find_one({"ids": {"$in": ids}})
    if ex: db.ratings.update_one({"_id": ex["_id"]}, {"$addToSet": {"ids": {"$each": ids}}}); new = False
    else: db.ratings.insert_one(dict(ids=ids, rating=rating, created=datetime.utcnow().strftime("%d %b %Y %H:%M"))); new = True
    r = app.response_class(json.dumps(dict(counted=new, active_clients=visitors_count(), **{"rating_avg": rating_summary()["avg"], "rating_count": rating_summary()["count"]})), mimetype="application/json")
    r.set_cookie("bs_did", ids[0], max_age=60*60*24*365*5, samesite="Lax", httponly=True)
    return r
@app.route("/api/rating-summary")
def api_rating_summary():
    s = rating_summary()
    return app.response_class(json.dumps(dict(active_clients=visitors_count(), rating_avg=s["avg"], rating_count=s["count"])), mimetype="application/json", headers={"Cache-Control": "no-store"})
@app.route("/favicon.ico")
def favicon(): return send_file(os.path.join(app.static_folder, "favicon.ico"), mimetype="image/x-icon")
@app.route("/connect")
def connect_page(): return render_template("connect.html")
@app.route("/products")
def products():
    s = request.args; q = {}
    if s.get("q"): q["$or"] = [{"name": {"$regex": re.escape(s["q"]), "$options": "i"}}, {"grade": {"$regex": re.escape(s["q"]), "$options": "i"}}]
    if s.get("cat"): q["cat"] = s["cat"]
    if s.get("grade"): q["grade"] = {"$regex": re.escape(s["grade"]), "$options": "i"}
    return render_template("products.html", items=many("products", q, ("name", -1 if s.get("sort") == "name_desc" else 1)))
@app.route("/product/<i>")
def product(i): return render_template("product.html", p=one("products", i))
@app.route("/compare")
def compare(): return render_template("compare.html", items=many("products", {"_id": {"$in": [oid(x) for x in request.args.getlist("id")]}}))
@app.route("/enquiry/<i>", methods=["POST"])
def enquiry(i):
    f = request.form; p = one("products", i)
    try: qty = float(f["qty"]); assert qty > 0
    except Exception: flash("Enter a valid quantity.", "err"); return redirect(url_for("product", i=i))
    db.enquiries.insert_one(dict(user=current_user.id if current_user.is_authenticated else None, product=p["name"], name=f.get("name", ""), phone=f.get("phone", ""),
        qty=qty, grade=f.get("grade"), location=f.get("location"), notes=f.get("notes"), status="New", created=datetime.utcnow().strftime("%d %b %Y %H:%M")))
    flash("Enquiry sent. We will send you a quotation shortly.", "ok"); return redirect(url_for("product", i=i))

def send_otp(uid):
    code = f"{random.randint(0, 999999):06d}"; session["otp"] = (str(uid), code); print(f"\n[OTP] verification code: {code}\n")
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        f = request.form; em = f["email"].lower()
        if len(f["pw"]) < 8: flash("Password needs at least 8 characters.", "err")
        elif db.users.find_one({"email": em}): flash("Email already registered. Log in instead.", "err")
        else:
            r = db.users.insert_one(dict(name=f["name"], email=em, phone=f["phone"], pw=generate_password_hash(f["pw"]), role="customer", verified=False))
            send_otp(r.inserted_id); return redirect(url_for("verify"))
    return render_template("auth.html", mode="register")
@app.route("/verify", methods=["GET", "POST"])
def verify():
    if request.method == "POST" and session.get("otp"):
        uid, code = session["otp"]
        if request.form["otp"] == code:
            db.users.update_one({"_id": ObjectId(uid)}, {"$set": {"verified": True}}); session.pop("otp"); login_user(load(uid)); return redirect(url_for("dashboard"))
        flash("Wrong code. Check and try again.", "err")
    return render_template("auth.html", mode="verify")
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        u = db.users.find_one({"email": request.form["email"].lower()})
        if u and check_password_hash(u["pw"], request.form["pw"]):
            if not u.get("verified"): send_otp(u["_id"]); return redirect(url_for("verify"))
            login_user(User(u)); return redirect(url_for("dashboard"))
        flash("Email or password is incorrect.", "err")
    return render_template("auth.html", mode="login")
@app.route("/logout")
def logout(): logout_user(); return redirect(url_for("index"))

@app.route("/dashboard")
@login_required
def dashboard():
    u = current_user
    if u.role == "admin": return redirect(url_for("admin"))
    if u.role == "vendor": return render_template("dash.html", purchases=many("purchases", {"vendor": u.vendor}), orders=[], enq=[], wish=[])
    return render_template("dash.html", purchases=None, orders=many("orders", {"user": u.id}, ("_id", -1)), enq=many("enquiries", {"user": u.id}), wish=many("wishlist", {"user": u.id}))
@app.route("/wishlist/<i>")
@login_required
def wishlist(i):
    p = one("products", i)
    if not db.wishlist.find_one({"user": current_user.id, "pid": i}): db.wishlist.insert_one(dict(user=current_user.id, pid=i, name=p["name"]))
    flash("Saved to wishlist.", "ok"); return redirect(request.referrer or url_for("products"))
@app.route("/cart", methods=["GET", "POST"])
@login_required
def cart():
    if request.method == "POST":
        p = one("products", request.form["pid"])
        try: qty = float(request.form.get("qty", 1)); assert qty > 0
        except Exception: flash("Enter a valid quantity.", "err"); return redirect(request.referrer or url_for("cart"))
        db.cart.insert_one(dict(user=current_user.id, pid=p["id"], name=p["name"], unit=p.get("unit", "MT"), qty=qty)); flash("Added to cart.", "ok"); return redirect(url_for("cart"))
    return render_template("cart.html", items=many("cart", {"user": current_user.id}))
@app.route("/checkout", methods=["POST"])
@login_required
def checkout():
    items = many("cart", {"user": current_user.id})
    if not items: return redirect(url_for("cart"))
    r = db.orders.insert_one(dict(user=current_user.id, customer=current_user.name, status="Pending", created=datetime.utcnow().strftime("%d %b %Y"),
        items=[dict(name=c["name"], qty=c["qty"], unit=c["unit"]) for c in items]))
    for c in items: db.products.update_one({"_id": ObjectId(c["pid"])}, {"$inc": {"stock": -c["qty"]}})
    db.cart.delete_many({"user": current_user.id}); flash("Order placed. We will confirm pricing and dispatch with you.", "ok"); return redirect(url_for("dashboard"))
@app.route("/slip/<i>")
@login_required
def slip(i):
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    o = one("orders", i)
    if current_user.role != "admin" and o["user"] != current_user.id: abort(403)
    b = io.BytesIO(); c = canvas.Canvas(b, pagesize=A4)
    c.drawImage(os.path.join(app.static_folder, "logo.png"), 40, 760, 150, 70, preserveAspectRatio=True, mask="auto")
    c.setFont("Helvetica-Bold", 16); c.drawString(40, 735, f"ORDER SLIP #{o['id'][-6:].upper()}"); c.setFont("Helvetica", 10)
    c.drawString(40, 718, f"Customer: {o['customer']} | {o['created']} | Status: {o['status']}"); y = 690
    for it in o["items"]: c.drawString(40, y, it["name"]); c.drawRightString(555, y, f"{it['qty']:g} {it['unit']}"); y -= 18
    c.save(); b.seek(0); return send_file(b, mimetype="application/pdf", download_name="order-slip.pdf")

@app.route("/wa-qr.svg")
def wa_qr():
    import segno
    u = request.args.get("u", "")
    if not u.startswith("https://wa.me/") or len(u) > 1200: abort(400)
    b = io.BytesIO(); segno.make(u, error="m").save(b, kind="svg", scale=8, border=1, dark="#0B2447")
    return app.response_class(b.getvalue(), mimetype="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})

COLS = {"products": ["name", "category", "grade", "size", "thickness", "weight", "stock", "unit"], "vendors": ["name", "gst", "phone", "email", "address"],
    "purchases": ["vendor", "item", "qty", "created"], "orders": ["customer", "created", "status"], "enquiries": ["name", "phone", "product", "qty", "location", "status"],
    "customers": ["name", "email", "phone", "verified"]}
FIELDS = {"products": COLS["products"] + ["image"], "vendors": COLS["vendors"], "purchases": ["vendor", "item", "qty"]}
def col(k): return "users" if k == "customers" else k
@app.route("/admin")
@role_required("admin")
def admin():
    st = {"Products": db.products.count_documents({}), "Customers": db.users.count_documents({"role": "customer"}), "Orders": db.orders.count_documents({}),
        "New enquiries": db.enquiries.count_documents({"status": "New"}), "Vendors": db.vendors.count_documents({}), "Website visitors": visitors_count()}
    return render_template("admin.html", st=st, kinds=COLS.keys())
@app.route("/admin/<kind>", methods=["GET", "POST"])
@role_required("admin")
def admin_list(kind):
    if kind not in COLS: abort(404)
    if request.method == "POST" and kind in FIELDS:
        d = {f: request.form.get(f, "").strip() for f in FIELDS[kind]}
        for f in ("stock", "qty"):
            if f in d:
                try: d[f] = float(d[f] or 0)
                except ValueError: flash("Quantity and stock must be numbers.", "err"); return redirect(request.url)
        if kind == "products": d["cat"] = slug(d["category"])
        if kind == "purchases": d["created"] = datetime.utcnow().strftime("%d %b %Y")
        db[kind].insert_one(d)
        if kind == "products" and not db.categories.find_one({"slug": d["cat"]}): db.categories.insert_one(dict(name=d["category"], slug=d["cat"]))
        flash("Saved.", "ok"); return redirect(request.url)
    return render_template("admin_list.html", kind=kind, cols=COLS[kind], rows=many(col(kind), {"role": "customer"} if kind == "customers" else None, ("_id", -1)), fields=FIELDS.get(kind))
@app.route("/admin/<kind>/<i>/status", methods=["POST"])
@role_required("admin")
def admin_status(kind, i):
    if kind in ("orders", "enquiries"): db[kind].update_one({"_id": oid(i)}, {"$set": {"status": request.form["status"]}})
    return redirect(url_for("admin_list", kind=kind))

def seed():
    if db.users.count_documents({}): return
    for n, g, s, t, w in [("TMT Bar Fe500D", "Fe500D", "8-32 mm", "-", "0.39-6.31 kg/m"), ("ERW Steel Pipe", "IS 1161", '1/2"-6"', "2-6 mm", "1.2-20 kg/m"),
        ("MS Sheet", "IS 2062 E250", "1250x2500 mm", "2-12 mm", "-"), ("HR Coil", "IS 10748", "1250 mm", "1.6-12 mm", "-"), ("CR Coil", "IS 513 CR2", "1000 mm", "0.4-3 mm", "-"),
        ("MS Angle", "IS 2062", "25x25-100x100", "3-10 mm", "1.1-14.9 kg/m"), ("MS Channel", "IS 2062", "75-300 mm", "-", "7.1-46 kg/m"), ("I Beam (ISMB)", "IS 2062", "100-600 mm", "-", "11.5-122 kg/m"), ("MS Plate", "IS 2062 E350", "1500x6000 mm", "10-100 mm", "-")]:
        cat = {"TMT Bar Fe500D": "TMT Bars", "ERW Steel Pipe": "Steel Pipes", "MS Sheet": "MS Sheets", "HR Coil": "HR Coils", "CR Coil": "CR Coils", "MS Angle": "Angles", "MS Channel": "Channels", "I Beam (ISMB)": "Beams", "MS Plate": "Plates"}[n]
        if not db.categories.find_one({"slug": slug(cat)}): db.categories.insert_one(dict(name=cat, slug=slug(cat)))
        db.products.insert_one(dict(name=n, category=cat, cat=slug(cat), grade=g, size=s, thickness=t, weight=w, stock=100.0, unit="MT"))
    db.users.insert_one(dict(name="Admin", email="admin@bharatsteel.in", pw=generate_password_hash("admin12345"), role="admin", verified=True))

def seed_more():
    rows = [
        ("MS ERW Pipes", "Steel Pipes", "IS 1239 / IS 3589", '1/2"-8"', "2-8 mm", "1.2-28 kg/m", "MT"),
        ("GI Pipes", "Steel Pipes", "IS 1239 Part 1", '1/2"-6"', "2-6 mm", "1.2-20 kg/m", "MT"),
        ("GP Pipes", "Steel Pipes", "IS 4736", '1/2"-6"', "1.6-5 mm", "1-16 kg/m", "MT"),
        ("Seamless Pipes", "Steel Pipes", "IS 1978 / API 5L", '1/2"-24"', "3-40 mm", "1.5-250 kg/m", "MT"),
        ("Spiral Welded Pipes", "Steel Pipes", "IS 3589", "200-3000 mm", "4-20 mm", "20-800 kg/m", "MT"),
        ("Fire Fighting Pipes", "Steel Pipes", "IS 3589 / IS 1239 Sch 40", '1/2"-12"', "2.5-10 mm", "1.2-60 kg/m", "MT"),

        ("Grooved Elbows", "Fire Fighting Fittings", "UL/FM Ductile Iron", '1"-12"', "-", "0.4-15 kg", "PCS"),
        ("Grooved Tees", "Fire Fighting Fittings", "UL/FM Ductile Iron", '1"-12"', "-", "0.5-18 kg", "PCS"),
        ("Grooved Couplings", "Fire Fighting Fittings", "UL/FM Ductile Iron", '1"-12"', "-", "0.3-10 kg", "PCS"),
        ("Grooved Flanges", "Fire Fighting Fittings", "UL/FM Ductile Iron", '1"-12"', "-", "0.5-12 kg", "PCS"),
        ("Grooved Reducers", "Fire Fighting Fittings", "UL/FM Ductile Iron", '1"-12"', "-", "0.4-14 kg", "PCS"),
        ("Other Fire Fighting Fittings", "Fire Fighting Fittings", "UL/FM Ductile Iron", '1"-12"', "-", "0.3-15 kg", "PCS"),

        ("Round Hollow Sections", "Hollow Sections", "IS 4923", "15-508 mm OD", "2-12 mm", "0.6-120 kg/m", "MT"),
        ("Square Hollow Sections", "Hollow Sections", "IS 4923", "20x20-300x300 mm", "2-12 mm", "1.1-100 kg/m", "MT"),
        ("Rectangular Hollow Sections", "Hollow Sections", "IS 4923", "40x20-400x200 mm", "2-12 mm", "1.3-110 kg/m", "MT"),

        ("MS Flats", "Structural Steel", "IS 2062", "20x5-200x25 mm", "5-25 mm", "0.8-39 kg/m", "MT"),
        ("Other Structural Products", "Structural Steel", "IS 2062", "As per drawing", "-", "-", "MT"),
    ]
    for n, cat, g, s, t, w, u in rows:
        if db.products.find_one({"name": n}): continue
        if not db.categories.find_one({"slug": slug(cat)}): db.categories.insert_one(dict(name=cat, slug=slug(cat)))
        db.products.insert_one(dict(name=n, category=cat, cat=slug(cat), grade=g, size=s, thickness=t, weight=w, stock=100.0, unit=u))
seed()
seed_more()
if __name__ == "__main__":
    import socket
    port = int(os.getenv("PORT", "5000"))
    try:
        _s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); _s.connect(("8.8.8.8", 80)); ip = _s.getsockname()[0]; _s.close()
    except Exception: ip = "127.0.0.1"
    print(f"\n>>> This computer : http://127.0.0.1:{port}\n>>> Phone / other devices on same Wi-Fi : http://{ip}:{port}\n>>> (Ctrl+C to stop)\n")
    app.run(host="0.0.0.0", port=port, debug=False)
