"""Sprint 1 store: HTML pages plus JSON /api routes for the Angular frontend."""

import base64
import hashlib
import math
import os
import secrets
import sqlite3
import random
from datetime import date, datetime, timedelta
from pathlib import Path

from flask import Flask, flash, g, jsonify, redirect, render_template, request, session, url_for
from flask_cors import CORS

BASE = Path(__file__).resolve().parent

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "g49-backend-dev")
app.config["DATABASE"] = os.environ.get("DATABASE", str(BASE / "store.db"))

CORS(
    app,
    resources={
        r"/api/*": {
            "origins": [
                "http://localhost:4200",
                "http://127.0.0.1:4200",
                "http://localhost:4201",
                "http://127.0.0.1:4201",
                "http://localhost:4202",
                "http://127.0.0.1:4202",
            ]
        }
    },
    supports_credentials=True,
)

SEED = [
    ("Wireless headphones", "Electronics", 39.00, 12),
    ("Speaker", "Electronics", 59.00, 20),
    ("Running shoes", "Apparel", 64.00, 4),
    ("Desk lamp", "Home", 25.00, 15),
    ("Coffee mug", "Home", 12.00, 30),
    ("Winter jacket", "Apparel", 89.00, 0),
]

# Served by the Angular frontend from src/assets/products.
SEED_IMAGES = {
    "Wireless headphones": "assets/products/wireless-headphones.svg",
    "Speaker": "assets/products/speaker.svg",
    "Running shoes": "assets/products/running-shoes.svg",
    "Desk lamp": "assets/products/desk-lamp.svg",
    "Coffee mug": "assets/products/coffee-mug.svg",
    "Winter jacket": "assets/products/winter-jacket.svg",
}

DEMO_PASSWORD = "password1"
DEMO_ACCOUNTS = [
    ("Shopper Demo", "shopper@test.local", "shopper"),
    ("Seller Demo", "seller@test.local", "seller"),
]


def connect():
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.row_factory = sqlite3.Row
    return conn


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = connect()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            price REAL NOT NULL,
            stock INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL,
            preferred_category TEXT
        );
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY,
            account_id INTEGER,
            total REAL NOT NULL,
            placed_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE IF NOT EXISTS order_items (
            id INTEGER PRIMARY KEY,
            order_id INTEGER NOT NULL REFERENCES orders(id),
            product_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            price REAL NOT NULL,
            qty INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS wishlist (
            account_id INTEGER NOT NULL,
            product_id INTEGER NOT NULL,
            PRIMARY KEY (account_id, product_id)
        );
        CREATE TABLE IF NOT EXISTS reviews (
            id INTEGER PRIMARY KEY,
            product_id INTEGER NOT NULL,
            account_id INTEGER NOT NULL,
            rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
            comment TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE (product_id, account_id)
        );
        """
    )
    # Sprint 1 databases made orders.account_id NOT NULL; guest orders need it nullable.
    if db.execute("SELECT \"notnull\" FROM pragma_table_info('orders') WHERE name = 'account_id'").fetchone()[0]:
        db.executescript(
            """
            PRAGMA legacy_alter_table = ON;
            ALTER TABLE orders RENAME TO orders_old;
            CREATE TABLE orders (
                id INTEGER PRIMARY KEY,
                account_id INTEGER,
                total REAL NOT NULL,
                placed_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            INSERT INTO orders (id, account_id, total, placed_at)
                SELECT id, account_id, total, placed_at FROM orders_old;
            DROP TABLE orders_old;
            PRAGMA legacy_alter_table = OFF;
            """
        )
    for table, column in [
        ("products", "seller_id INTEGER"),
        ("products", "description TEXT"),
        ("products", "image_url TEXT"),
        ("accounts", "low_stock_alerts INTEGER NOT NULL DEFAULT 0"),
        ("accounts", "failed_attempts INTEGER NOT NULL DEFAULT 0"),
        ("accounts", "locked_until TEXT"),
        ("orders", "email TEXT"),
        ("orders", "shipping_address TEXT"),
        ("orders", "reference TEXT"),
        ("orders", "status TEXT NOT NULL DEFAULT 'pending'"),
    ]:
        try:
            db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")
        except sqlite3.OperationalError:
            pass  # column already exists
    # Without AUTOINCREMENT, a new listing can take the id of a removed one, and that
    # listing's old orders (buyer email and address) would show up for the new seller.
    if "AUTOINCREMENT" not in db.execute("SELECT sql FROM sqlite_master WHERE name = 'products'").fetchone()[0]:
        db.executescript(
            """
            PRAGMA legacy_alter_table = ON;
            ALTER TABLE products RENAME TO products_old;
            CREATE TABLE products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                price REAL NOT NULL,
                stock INTEGER NOT NULL,
                seller_id INTEGER,
                description TEXT,
                image_url TEXT
            );
            INSERT INTO products (id, name, category, price, stock, seller_id, description, image_url)
                SELECT id, name, category, price, stock, seller_id, description, image_url FROM products_old;
            DROP TABLE products_old;
            UPDATE sqlite_sequence
                SET seq = MAX(seq, (SELECT IFNULL(MAX(product_id), 0) FROM order_items))
                WHERE name = 'products';
            PRAGMA legacy_alter_table = OFF;
            """
        )
    count = db.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    if count == 0:
        db.executemany(
            "INSERT INTO products (name, category, price, stock) VALUES (?, ?, ?, ?)",
            SEED,
        )
    # Demo accounts for the user manual. Known passwords: remove before any public deployment.
    for name, email, role in DEMO_ACCOUNTS:
        if not db.execute("SELECT 1 FROM accounts WHERE email = ?", (email,)).fetchone():
            db.execute(
                "INSERT INTO accounts (name, email, password_hash, role) VALUES (?, ?, ?, ?)",
                (name, email, hash_password(DEMO_PASSWORD), role),
            )
    # Also fills in starter products from databases made before they had pictures.
    for name, image_url in SEED_IMAGES.items():
        db.execute(
            "UPDATE products SET image_url = ? WHERE name = ? AND seller_id IS NULL AND image_url IS NULL",
            (image_url, name),
        )
    db.commit()
    db.close()


def hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
    return f"{salt}${digest}"


def check_password(password, stored):
    salt, digest = stored.split("$", 1)
    test = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000).hex()
    return secrets.compare_digest(test, digest)


def stock_label(stock):
    if stock <= 0:
        return "Out of stock"
    if stock < 5:
        return "Low stock"
    return "In stock"


def product_dict(row):
    return {
        "id": row["id"],
        "name": row["name"],
        "category": row["category"],
        "price": row["price"],
        "stock": row["stock"],
        "label": stock_label(row["stock"]),
        "description": row["description"],
        "image_url": row["image_url"],
    }


def user_dict(user):
    if not user:
        return None
    return {
        "id": user["id"],
        "name": user["name"],
        "email": user["email"],
        "role": user["role"],
        "preferred_category": user.get("preferred_category"),
    }


def cart_payload():
    items, total = cart_lines()
    return {
        "items": items,
        "total": total,
        "count": sum(item["qty"] for item in items),
    }


def cart_lines():
    cart = session.get("cart", {})
    db = get_db()
    items = []
    for product_id, qty in cart.items():
        product = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if product is None:
            continue
        qty = int(qty)
        items.append(
            {
                "id": product["id"],
                "name": product["name"],
                "price": product["price"],
                "stock": product["stock"],
                "qty": qty,
                "line": round(product["price"] * qty, 2),
                "label": stock_label(product["stock"]),
            }
        )
    total = round(sum(item["line"] for item in items), 2)
    return items, total


def categories():
    rows = get_db().execute("SELECT DISTINCT category FROM products ORDER BY category")
    return [row[0] for row in rows]


def request_data():
    """Read JSON body fields, or fall back to form fields."""
    if request.is_json:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}
    return request.form.to_dict()


def query_products(keyword="", category="", use_preference=False):
    user = session.get("user") or {}
    if use_preference and not keyword and not category:
        category = user.get("preferred_category") or ""
    sql = "SELECT * FROM products WHERE 1 = 1"
    params = []
    if keyword:
        sql += " AND (name LIKE ? ESCAPE '\\' OR category LIKE ? ESCAPE '\\')"
        escaped = keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params += [f"%{escaped}%", f"%{escaped}%"]
    if category:
        sql += " AND category = ?"
        params.append(category)
    sql += " ORDER BY name"
    return get_db().execute(sql, params).fetchall(), keyword, category


@app.errorhandler(OverflowError)
def number_too_large(_error):
    return jsonify({"error": "That number is too large."}), 400


@app.context_processor
def inject_nav():
    cart = session.get("cart", {})
    count = sum(int(qty) for qty in cart.values())
    return {"cart_count": count, "current_user": session.get("user")}


# ----- HTML pages (unchanged for Sprint 1 demos) -----

@app.get("/")
def search():
    keyword = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    use_pref = request.args.get("q") is None and request.args.get("category") is None
    products, keyword, category = query_products(keyword, category, use_preference=use_pref)
    return render_template(
        "search.html",
        products=products,
        categories=categories(),
        keyword=keyword,
        category=category,
        stock_label=stock_label,
    )


@app.post("/cart/add")
def add_to_cart():
    product_id = request.form.get("product_id", "")
    product = get_db().execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if product is None or product["stock"] <= 0:
        flash("That product is not available.")
        return redirect(url_for("search"))
    cart = session.setdefault("cart", {})
    current = int(cart.get(product_id, 0))
    if current + 1 > product["stock"]:
        flash(f"Only {product['stock']} in stock.")
    else:
        cart[product_id] = current + 1
        session["cart"] = cart
        flash(f"Added {product['name']} to the cart.")
    return redirect(request.referrer or url_for("search"))


@app.get("/cart")
def view_cart():
    items, total = cart_lines()
    return render_template("cart.html", items=items, total=total)


@app.post("/cart/update")
def update_cart():
    product_id = request.form.get("product_id", "")
    qty = request.form.get("qty", type=int)
    product = get_db().execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    cart = session.get("cart", {})
    if product is None or qty is None or qty <= 0:
        cart.pop(product_id, None)
    elif qty > product["stock"]:
        cart[product_id] = product["stock"]
        flash(f"Only {product['stock']} in stock. The quantity was kept at that number.")
    else:
        cart[product_id] = qty
    session["cart"] = cart
    return redirect(url_for("view_cart"))


@app.post("/cart/remove")
def remove_from_cart():
    product_id = request.form.get("product_id", "")
    cart = session.get("cart", {})
    cart.pop(product_id, None)
    session["cart"] = cart
    return redirect(url_for("view_cart"))


@app.get("/checkout")
def checkout():
    items, total = cart_lines()
    return render_template("checkout.html", items=items, total=total)


@app.route("/account/new", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("consent.html")
    if request.form.get("consent") != "accept":
        session["consent"] = "declined"
        flash("You declined account data collection. Search and the cart are still available.")
        return redirect(url_for("search"))
    session["consent"] = "accepted"
    return render_template("register.html", categories=categories())


@app.post("/account")
def create_account():
    if session.get("consent") != "accepted":
        flash("Accept the data notice before creating an account.")
        return redirect(url_for("register"))
    name = request.form.get("name", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")
    role = request.form.get("role", "shopper")
    preferred = request.form.get("preferred_category", "").strip() or None
    if role not in {"shopper", "seller"}:
        role = "shopper"
    if not name or "@" not in email or len(password) < 8:
        flash("Enter a name, a valid email, and a password of at least 8 characters.")
        return render_template("register.html", categories=categories())
    db = get_db()
    try:
        db.execute(
            """
            INSERT INTO accounts (name, email, password_hash, role, preferred_category)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name, email, hash_password(password), role, preferred if role == "shopper" else None),
        )
        db.commit()
    except sqlite3.IntegrityError:
        flash("An account with that email already exists.")
        return render_template("register.html", categories=categories())
    flash("Account created. Sign in to use it.")
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        result = api_login()  # same lockout and CAPTCHA rules as the app's sign-in
        if isinstance(result, tuple):
            flash(result[0].get_json()["error"])
        else:
            flash(result.get_json()["message"])
            return redirect(url_for("seller" if session["user"]["role"] == "seller" else "search"))
    return render_template("login.html")


@app.post("/logout")
def logout():
    session.pop("user", None)
    flash("Signed out.")
    return redirect(url_for("search"))


@app.get("/seller")
def seller():
    user = session.get("user")
    if not user or user.get("role") != "seller":
        flash("Seller features require a seller account.")
        return redirect(url_for("login"))
    return render_template("seller.html")


# ----- JSON API for Angular (http://localhost:4200) -----

@app.get("/api/health")
def api_health():
    return jsonify({"ok": True, "service": "g49-backend"})


@app.get("/api/products")
def api_products():
    keyword = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    use_pref = "q" not in request.args and "category" not in request.args
    products, keyword, category = query_products(keyword, category, use_preference=use_pref)
    return jsonify(
        {
            "products": [product_dict(row) for row in products],
            "categories": categories(),
            "q": keyword,
            "category": category,
            "user": user_dict(session.get("user")),
        }
    )


@app.get("/api/cart")
def api_cart():
    return jsonify(cart_payload())


@app.post("/api/cart/add")
def api_cart_add():
    data = request_data()
    product_id = str(data.get("product_id", ""))
    product = get_db().execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if product is None or product["stock"] <= 0:
        return jsonify({"error": "That product is not available.", "cart": cart_payload()}), 400
    cart = session.setdefault("cart", {})
    current = int(cart.get(product_id, 0))
    if current + 1 > product["stock"]:
        return jsonify(
            {
                "error": f"Only {product['stock']} in stock.",
                "cart": cart_payload(),
            }
        ), 400
    cart[product_id] = current + 1
    session["cart"] = cart
    return jsonify({"message": f"Added {product['name']} to the cart.", "cart": cart_payload()})


@app.post("/api/cart/update")
def api_cart_update():
    data = request_data()
    product_id = str(data.get("product_id", ""))
    try:
        qty = int(data.get("qty"))
    except (TypeError, ValueError):
        qty = None
    product = get_db().execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    cart = session.get("cart", {})
    message = None
    if product is None or qty is None or qty <= 0:
        cart.pop(product_id, None)
        message = "Item removed from the cart."
    elif qty > product["stock"]:
        cart[product_id] = product["stock"]
        message = f"Only {product['stock']} in stock. The quantity was kept at that number."
    else:
        cart[product_id] = qty
        message = "Cart updated."
    session["cart"] = cart
    return jsonify({"message": message, "cart": cart_payload()})


@app.post("/api/cart/remove")
def api_cart_remove():
    data = request_data()
    product_id = str(data.get("product_id", ""))
    cart = session.get("cart", {})
    cart.pop(product_id, None)
    session["cart"] = cart
    return jsonify({"message": "Item removed from the cart.", "cart": cart_payload()})


@app.post("/api/account/consent")
def api_consent():
    data = request_data()
    consent = str(data.get("consent", "")).strip().lower()
    if consent == "accept":
        session["consent"] = "accepted"
        return jsonify({"accepted": True, "message": "Consent accepted. You can create an account."})
    session["consent"] = "declined"
    return jsonify(
        {
            "accepted": False,
            "message": "Consent declined. Search and the cart are still available.",
        }
    )


@app.post("/api/account")
def api_create_account():
    if session.get("consent") != "accepted":
        return jsonify({"error": "Accept the data notice before creating an account."}), 400
    data = request_data()
    name = str(data.get("name", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    role = str(data.get("role", "shopper")).strip().lower()
    preferred = str(data.get("preferred_category", "")).strip() or None
    if role not in {"shopper", "seller"}:
        role = "shopper"
    if not name or "@" not in email or len(password) < 8:
        return jsonify(
            {"error": "Enter a name, a valid email, and a password of at least 8 characters."}
        ), 400
    db = get_db()
    try:
        cursor = db.execute(
            """
            INSERT INTO accounts (name, email, password_hash, role, preferred_category)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name, email, hash_password(password), role, preferred if role == "shopper" else None),
        )
        db.commit()
        account_id = cursor.lastrowid
    except sqlite3.IntegrityError:
        return jsonify({"error": "An account with that email already exists."}), 409
    return jsonify(
        {
            "message": "Account created. Sign in to use it.",
            "account": {
                "id": account_id,
                "name": name,
                "email": email,
                "role": role,
                "preferred_category": preferred if role == "shopper" else None,
            },
        }
    ), 201


CAPTCHA_AFTER_FAILURES = 3
LOCK_AFTER_FAILURES = 5

# Seven-segment strokes in a 12x20 box; the CAPTCHA draws these as paths so no text node exists to copy.
_SEGMENTS = {
    "a": ((0, 0), (12, 0)), "b": ((12, 0), (12, 10)), "c": ((12, 10), (12, 20)),
    "d": ((0, 20), (12, 20)), "e": ((0, 10), (0, 20)), "f": ((0, 0), (0, 10)),
    "g": ((0, 10), (12, 10)),
}
_GLYPHS = {
    "0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc",
    "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abcdfg",
}
_SYMBOLS = {
    "+": [((1, 10), (11, 10)), ((6, 5), (6, 15))],
    "=": [((1, 7), (11, 7)), ((1, 13), (11, 13))],
    "?": [((0, 3), (3, 0)), ((3, 0), (9, 0)), ((9, 0), (12, 3)), ((12, 3), (12, 6)),
          ((12, 6), (6, 11)), ((6, 11), (6, 15)), ((6, 19), (6, 20))],
}


def captcha_image(expression):
    jitter = lambda: random.uniform(-1.2, 1.2)
    parts = [
        f'<line x1="{random.randint(0, 40)}" y1="{random.randint(0, 56)}" '
        f'x2="{random.randint(190, 230)}" y2="{random.randint(0, 56)}" stroke="#aaa" stroke-width="1.2"/>'
        for _ in range(4)
    ]
    for i, ch in enumerate(expression):
        segs = [_SEGMENTS[s] for s in _GLYPHS[ch]] if ch in _GLYPHS else _SYMBOLS[ch]
        d = " ".join(
            f"M{x1 + jitter():.1f},{y1 + jitter():.1f} L{x2 + jitter():.1f},{y2 + jitter():.1f}"
            for (x1, y1), (x2, y2) in segs
        )
        parts.append(
            f'<path d="{d}" fill="none" stroke="{random.choice(("#1a1a1a", "#b34a00", "#223355"))}" '
            f'stroke-width="2.4" stroke-linecap="round" transform="translate({34 + i * 36},'
            f'{15 + random.uniform(-3, 3):.1f}) scale(1.3) rotate({random.uniform(-12, 12):.1f} 6 10)"/>'
        )
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" width="230" height="56" viewBox="0 0 230 56">'
           + "".join(parts) + "</svg>")
    return "data:image/svg+xml;base64," + base64.b64encode(svg.encode()).decode()


# Flask session cookies are signed but readable, so the cookie holds only a random token
# and the answer stays here on the server.
# shortcut: in memory, so answers reset on restart and need a single process; move to a table to scale out.
CAPTCHA_ANSWERS = {}
MAX_CAPTCHAS = 10_000


@app.get("/api/captcha")
def api_captcha():
    a, b = random.randint(1, 9), random.randint(1, 9)
    CAPTCHA_ANSWERS.pop(session.get("captcha"), None)
    while len(CAPTCHA_ANSWERS) >= MAX_CAPTCHAS:
        CAPTCHA_ANSWERS.pop(next(iter(CAPTCHA_ANSWERS)), None)  # drop the oldest
    token = secrets.token_urlsafe(16)
    CAPTCHA_ANSWERS[token] = a + b
    session["captcha"] = token
    return jsonify({"image": captcha_image(f"{a}+{b}=?")})


@app.post("/api/login")
def api_login():
    data = request_data()
    email = str(data.get("email", "")).strip().lower()
    password = str(data.get("password", ""))
    db = get_db()
    account = db.execute("SELECT * FROM accounts WHERE email = ?", (email,)).fetchone()

    if account is None:
        return jsonify({"error": "Email or password does not match."}), 401

    # Lock check
    locked_until = account["locked_until"]
    if locked_until:
        lock_dt = datetime.strptime(locked_until, "%Y-%m-%d %H:%M:%S")
        if datetime.utcnow() < lock_dt:
            remaining = max(1, int((lock_dt - datetime.utcnow()).total_seconds() / 60) + 1)
            return jsonify({"error": f"Account locked. Try again in {remaining} minute(s)."}), 423

    if account["failed_attempts"] >= CAPTCHA_AFTER_FAILURES:
        try:
            captcha_input = int(data.get("captcha", ""))
        except (ValueError, TypeError):
            captcha_input = None
        expected = CAPTCHA_ANSWERS.pop(session.pop("captcha", None), None)
        if expected is None or captcha_input != expected:
            return jsonify({"error": "Incorrect CAPTCHA.", "require_captcha": True}), 400

    if not check_password(password, account["password_hash"]):
        new_attempts = account["failed_attempts"] + 1
        if new_attempts >= LOCK_AFTER_FAILURES:
            locked = (datetime.utcnow() + timedelta(minutes=15)).strftime("%Y-%m-%d %H:%M:%S")
            db.execute(
                "UPDATE accounts SET failed_attempts = 0, locked_until = ? WHERE id = ?",
                (locked, account["id"]),
            )
            db.commit()
            return jsonify({"error": "Too many failed attempts. Account locked for 15 minutes."}), 401
        db.execute(
            "UPDATE accounts SET failed_attempts = ? WHERE id = ?", (new_attempts, account["id"])
        )
        db.commit()
        return jsonify({
            "error": "Email or password does not match.",
            "require_captcha": new_attempts >= CAPTCHA_AFTER_FAILURES,
        }), 401

    db.execute(
        "UPDATE accounts SET failed_attempts = 0, locked_until = NULL WHERE id = ?", (account["id"],)
    )
    db.commit()
    CAPTCHA_ANSWERS.pop(session.pop("captcha", None), None)
    session["user"] = {
        "id": account["id"],
        "name": account["name"],
        "email": account["email"],
        "role": account["role"],
        "preferred_category": account["preferred_category"],
    }
    return jsonify({"message": f"Signed in as {account['name']}.", "user": user_dict(session["user"])})


@app.post("/api/logout")
def api_logout():
    session.pop("user", None)
    return jsonify({"ok": True, "message": "Signed out."})


@app.get("/api/me")
def api_me():
    return jsonify({"user": user_dict(session.get("user")), "consent": session.get("consent")})


def checkout_error(data, user):
    """Validate shipping and simulated payment fields; return an error message or None."""
    if not user and session.get("consent") != "accepted":
        return "Accept the data notice before checking out as a guest."
    email = str(data.get("email", "")).strip()
    if not str(data.get("name", "")).strip() or "@" not in email:
        return "Enter your name and a valid email."
    if not str(data.get("address", "")).strip():
        return "Enter a shipping address."
    card = str(data.get("card_number", "")).replace(" ", "")
    if not (card.isdigit() and len(card) == 16):
        return "Card number must be 16 digits."
    try:
        month, year = str(data.get("expiry", "")).split("/")
        expiry = (2000 + int(year), int(month))
        valid_month = 1 <= expiry[1] <= 12 and 0 <= int(year) <= 99
    except ValueError:
        valid_month = False
    today = date.today()
    if not valid_month or expiry < (today.year, today.month):
        return "Enter a future expiry date as MM/YY."
    cvv = str(data.get("cvv", ""))
    if not (cvv.isdigit() and len(cvv) == 3):
        return "CVV must be 3 digits."
    return None


def utc_iso(sqlite_time):
    return sqlite_time.replace(" ", "T") + "Z"  # SQLite stores UTC without a zone


def order_dict(db, o):
    items = db.execute("SELECT * FROM order_items WHERE order_id = ?", (o["id"],)).fetchall()
    return {
        "id": o["id"],
        "total": o["total"],
        "placed_at": utc_iso(o["placed_at"]),
        "reference": o["reference"],
        "email": o["email"],
        "shipping_address": o["shipping_address"],
        "status": o["status"],
        "items": [
            {"id": i["id"], "name": i["name"], "price": i["price"], "qty": i["qty"]}
            for i in items
        ],
    }


@app.post("/api/orders")
def api_place_order():
    user = session.get("user")
    data = request_data()
    error = checkout_error(data, user)
    if error:
        return jsonify({"error": error}), 400
    cart = session.get("cart", {})
    if not cart:
        return jsonify({"error": "Your cart is empty."}), 400
    db = get_db()
    items = []
    for product_id, qty in cart.items():
        qty = int(qty)
        product = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
        if product is None:
            continue
        items.append({"product": product, "qty": qty})
    if not items:
        return jsonify({"error": "Your cart is empty."}), 400
    total = round(sum(i["product"]["price"] * i["qty"] for i in items), 2)
    # Payment is simulated: keep a confirmation reference, never the card number.
    reference = "G49-" + secrets.token_hex(4).upper()
    cursor = db.execute(
        """
        INSERT INTO orders (account_id, total, email, shipping_address, reference)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            user["id"] if user else None,
            total,
            str(data["email"]).strip().lower(),
            str(data["address"]).strip(),
            reference,
        ),
    )
    order_id = cursor.lastrowid
    for i in items:
        db.execute(
            "INSERT INTO order_items (order_id, product_id, name, price, qty) VALUES (?, ?, ?, ?, ?)",
            (order_id, i["product"]["id"], i["product"]["name"], i["product"]["price"], i["qty"]),
        )
        # Checked in the UPDATE itself so two orders at once cannot oversell the last unit.
        updated = db.execute(
            "UPDATE products SET stock = stock - ? WHERE id = ? AND stock >= ?",
            (i["qty"], i["product"]["id"], i["qty"]),
        )
        if updated.rowcount == 0:
            db.rollback()
            return jsonify({"error": f"Not enough '{i['product']['name']}' left in stock."}), 400
    db.commit()
    session["cart"] = {}
    order = db.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    return jsonify({"order_id": order_id, "total": total, "order": order_dict(db, order)}), 201


@app.get("/api/orders")
def api_orders():
    user = session.get("user")
    if not user:
        return jsonify({"error": "Sign in to view orders."}), 401

    db = get_db()

    order_rows = db.execute(
        "SELECT * FROM orders WHERE account_id = ? ORDER BY placed_at DESC",
        (user["id"],)
    ).fetchall()

    return jsonify({"orders": [order_dict(db, o) for o in order_rows]})

@app.post("/api/orders/lookup")
def api_order_lookup():
    """Guests open an order later with its number and the email used at checkout."""
    data = request_data()
    email = str(data.get("email", "")).strip().lower()
    db = get_db()
    order = db.execute(
        "SELECT * FROM orders WHERE id = ? AND email = ?", (str(data.get("order_id")), email)
    ).fetchone()
    if order is None or not email:
        return jsonify({"error": "No order matches that number and email."}), 404
    return jsonify({"order": order_dict(db, order)})


@app.get("/api/seller")
def api_seller():
    user = session.get("user")
    if not user or user.get("role") != "seller":
        return jsonify({"error": "Seller features require a seller account."}), 403
    alerts = get_db().execute(
        "SELECT low_stock_alerts FROM accounts WHERE id = ?", (user["id"],)
    ).fetchone()
    return jsonify({"user": user_dict(user), "low_stock_alerts": bool(alerts and alerts[0])})


@app.post("/api/seller/alerts")
def api_seller_alerts():
    user = session.get("user")
    if not user or user.get("role") != "seller":
        return jsonify({"error": "Seller features require a seller account."}), 403
    enabled = str(request_data().get("enabled")).lower() in {"true", "1"}
    db = get_db()
    db.execute("UPDATE accounts SET low_stock_alerts = ? WHERE id = ?", (int(enabled), user["id"]))
    db.commit()
    return jsonify({"low_stock_alerts": enabled})


@app.get("/api/seller/listings")
def api_seller_listings():
    user = session.get("user")
    if not user or user.get("role") != "seller":
        return jsonify({"error": "Seller features require a seller account."}), 403
    rows = get_db().execute(
        "SELECT * FROM products WHERE seller_id = ? ORDER BY name", (user["id"],)
    ).fetchall()
    return jsonify({"listings": [product_dict(row) for row in rows]})


@app.post("/api/seller/listings")
def api_seller_add_listing():
    user = session.get("user")
    if not user or user.get("role") != "seller":
        return jsonify({"error": "Seller features require a seller account."}), 403
    data = request_data()
    name = str(data.get("name", "")).strip()
    category = str(data.get("category", "")).strip()
    try:
        price = float(data.get("price"))
        stock = int(data.get("stock"))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid price or stock."}), 400
    if not math.isfinite(price):
        return jsonify({"error": "Invalid price or stock."}), 400
    price = round(price, 2)
    if not name or not category or price <= 0 or stock < 0:
        return jsonify({"error": "Enter a name, a category, a price above 0, and a whole-number stock."}), 400
    description = str(data.get("description", "")).strip()
    image_url = str(data.get("image_url", "")).strip()
    if not description:
        return jsonify({"error": "Enter a description."}), 400
    if image_url and not image_url.startswith(("http://", "https://")):
        return jsonify({"error": "Image link must start with http:// or https://."}), 400
    db = get_db()
    cursor = db.execute(
        """
        INSERT INTO products (name, category, price, stock, seller_id, description, image_url)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (name, category, price, stock, user["id"], description, image_url or None),
    )
    db.commit()
    row = db.execute("SELECT * FROM products WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return jsonify({"listing": product_dict(row)}), 201


@app.get("/api/seller/orders")
def api_seller_orders():
    user = session.get("user")
    if not user or user.get("role") != "seller":
        return jsonify({"error": "Seller features require a seller account."}), 403
    db = get_db()
    rows = db.execute(
        """
        SELECT o.id, o.placed_at, o.total, o.email, o.shipping_address, o.reference, o.status,
               oi.id AS item_id, oi.product_id, oi.name AS product_name, oi.price, oi.qty
        FROM orders o
        JOIN order_items oi ON oi.order_id = o.id
        JOIN products p ON p.id = oi.product_id
        WHERE p.seller_id = ?
        ORDER BY o.placed_at DESC
        """,
        (user["id"],),
    ).fetchall()
    orders: dict = {}
    for r in rows:
        oid = r["id"]
        if oid not in orders:
            orders[oid] = {
                "id": oid,
                "placed_at": utc_iso(r["placed_at"]),
                "total": 0,  # only this seller's items; other sellers' items are not shown
                "email": r["email"],
                "shipping_address": r["shipping_address"],
                "reference": r["reference"],
                "status": r["status"],
                "items": [],
            }
        orders[oid]["items"].append({
            "id": r["item_id"],
            "product_id": r["product_id"],
            "name": r["product_name"],
            "price": r["price"],
            "qty": r["qty"],
        })
        orders[oid]["total"] = round(orders[oid]["total"] + r["price"] * r["qty"], 2)
    return jsonify({"orders": list(orders.values())})


@app.patch("/api/seller/orders/<int:order_id>/status")
def api_seller_order_status(order_id):
    user = session.get("user")
    if not user or user.get("role") != "seller":
        return jsonify({"error": "Seller features require a seller account."}), 403
    status = str(request_data().get("status", "")).strip()
    if status not in {"pending", "processing", "shipped", "delivered"}:
        return jsonify({"error": "Status must be pending, processing, shipped, or delivered."}), 400
    db = get_db()
    owns = db.execute(
        """
        SELECT 1 FROM order_items oi
        JOIN products p ON p.id = oi.product_id
        WHERE oi.order_id = ? AND p.seller_id = ?
        """,
        (order_id, user["id"]),
    ).fetchone()
    if not owns:
        return jsonify({"error": "Order not found."}), 404
    db.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
    db.commit()
    return jsonify({"ok": True, "status": status})


@app.delete("/api/seller/listings/<int:product_id>")
def api_seller_remove_listing(product_id):
    user = session.get("user")
    if not user or user.get("role") != "seller":
        return jsonify({"error": "Seller features require a seller account."}), 403
    db = get_db()
    row = db.execute(
        "SELECT id FROM products WHERE id = ? AND seller_id = ?", (product_id, user["id"])
    ).fetchone()
    if row is None:
        return jsonify({"error": "Listing not found."}), 404
    db.execute("DELETE FROM products WHERE id = ?", (product_id,))
    db.execute("DELETE FROM wishlist WHERE product_id = ?", (product_id,))
    db.commit()
    return jsonify({"ok": True})


@app.get("/api/wishlist")
def api_wishlist():
    user = session.get("user")
    if not user:
        return jsonify({"error": "Sign in to use the wish list."}), 401
    rows = get_db().execute(
        """
        SELECT p.* FROM wishlist w JOIN products p ON p.id = w.product_id
        WHERE w.account_id = ? ORDER BY p.name
        """,
        (user["id"],),
    ).fetchall()
    return jsonify({"items": [product_dict(row) for row in rows]})


@app.post("/api/wishlist")
def api_wishlist_add():
    user = session.get("user")
    if not user:
        return jsonify({"error": "Sign in to use the wish list."}), 401
    product_id = str(request_data().get("product_id"))
    db = get_db()
    if db.execute("SELECT 1 FROM products WHERE id = ?", (product_id,)).fetchone() is None:
        return jsonify({"error": "That product does not exist."}), 404
    db.execute(
        "INSERT OR IGNORE INTO wishlist (account_id, product_id) VALUES (?, ?)",
        (user["id"], product_id),
    )
    db.commit()
    return jsonify({"ok": True}), 201


@app.delete("/api/wishlist/<int:product_id>")
def api_wishlist_remove(product_id):
    user = session.get("user")
    if not user:
        return jsonify({"error": "Sign in to use the wish list."}), 401
    db = get_db()
    db.execute(
        "DELETE FROM wishlist WHERE account_id = ? AND product_id = ?", (user["id"], product_id)
    )
    db.commit()
    return jsonify({"ok": True})


@app.get("/api/products/<int:product_id>/purchase-count")
def api_purchase_count(product_id):
    row = get_db().execute(
        "SELECT COALESCE(SUM(qty), 0) AS total FROM order_items WHERE product_id = ?",
        (product_id,),
    ).fetchone()
    return jsonify({"count": row["total"]})


@app.get("/api/products/<int:product_id>/reviews")
def api_get_reviews(product_id):
    user = session.get("user")
    db = get_db()
    rows = db.execute(
        "SELECT r.id, r.rating, r.comment, r.created_at, a.name AS reviewer_name, r.account_id "
        "FROM reviews r JOIN accounts a ON a.id = r.account_id "
        "WHERE r.product_id = ? ORDER BY r.created_at DESC",
        (product_id,),
    ).fetchall()
    reviews = [dict(r) for r in rows]
    for r in reviews:
        del r["account_id"]
        r["created_at"] = utc_iso(r["created_at"])
    avg = round(sum(r["rating"] for r in reviews) / len(reviews), 1) if reviews else None
    user_review = None
    if user:
        ur = db.execute(
            "SELECT id, rating, comment, created_at FROM reviews WHERE product_id = ? AND account_id = ?",
            (product_id, user["id"]),
        ).fetchone()
        if ur:
            user_review = {**ur, "created_at": utc_iso(ur["created_at"])}
    return jsonify({"reviews": reviews, "avg_rating": avg, "count": len(reviews), "user_review": user_review})


@app.post("/api/products/<int:product_id>/reviews")
def api_post_review(product_id):
    user = session.get("user")
    if not user:
        return jsonify({"error": "Sign in to leave a review."}), 401
    db = get_db()
    purchased = db.execute(
        "SELECT 1 FROM order_items oi JOIN orders o ON o.id = oi.order_id "
        "WHERE o.account_id = ? AND oi.product_id = ?",
        (user["id"], product_id),
    ).fetchone()
    if not purchased:
        return jsonify({"error": "You can only review products you have purchased."}), 403
    data = request_data()
    try:
        rating = int(data.get("rating", 0))
    except (ValueError, TypeError):
        rating = 0
    comment = str(data.get("comment", "")).strip()
    if not (1 <= rating <= 5):
        return jsonify({"error": "Rating must be between 1 and 5."}), 400
    if not comment:
        return jsonify({"error": "Comment cannot be empty."}), 400
    cur = db.execute(
        "INSERT OR IGNORE INTO reviews (product_id, account_id, rating, comment) VALUES (?, ?, ?, ?)",
        (product_id, user["id"], rating, comment),
    )
    db.commit()
    if cur.rowcount == 0:
        return jsonify({"error": "You have already reviewed this product."}), 409
    review = db.execute(
        "SELECT r.id, r.rating, r.comment, r.created_at, a.name AS reviewer_name "
        "FROM reviews r JOIN accounts a ON a.id = r.account_id WHERE r.id = ?",
        (cur.lastrowid,),
    ).fetchone()
    return jsonify({"review": {**review, "created_at": utc_iso(review["created_at"])}}), 201


@app.delete("/api/reviews/<int:review_id>")
def api_delete_review(review_id):
    user = session.get("user")
    if not user:
        return jsonify({"error": "Sign in to delete a review."}), 401
    db = get_db()
    review = db.execute("SELECT * FROM reviews WHERE id = ?", (review_id,)).fetchone()
    if review is None or review["account_id"] != user["id"]:
        return jsonify({"error": "Review not found."}), 404
    db.execute("DELETE FROM reviews WHERE id = ?", (review_id,))
    db.commit()
    return jsonify({"ok": True})


init_db()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5050, debug=False)
