# Backend API for the Angular frontend

Base URL: `http://127.0.0.1:5050`

CORS is enabled for `http://localhost:4200` and `http://127.0.0.1:4200`.
Send cookies with every request (`withCredentials: true` in Angular `HttpClient`).

## Start the backend

```bash
cd backend
pip install -r requirements.txt
python3 app.py
```

## Endpoints

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/health` | | `{ "ok": true }` |
| GET | `/api/products` | `?q=&category=` | products, categories, user |
| GET | `/api/cart` | | `{ items, total, count }` |
| POST | `/api/cart/add` | `{ "product_id": 1 }` | updated cart |
| POST | `/api/cart/update` | `{ "product_id": 1, "qty": 2 }` | updated cart (`qty` 0 removes) |
| POST | `/api/cart/remove` | `{ "product_id": 1 }` | updated cart |
| POST | `/api/account/consent` | `{ "consent": "accept" }` or `"decline"` | `{ accepted: true/false }` |
| POST | `/api/account` | name, email, password, role, preferred_category | new account (no password) |
| POST | `/api/login` | email, password, captcha (after 3 failed attempts) | signed-in user; 401 with `require_captcha`, 400 for a wrong CAPTCHA, 423 while locked (5 failures lock the account for 15 minutes) |
| GET | `/api/captcha` | | `{ image }`: an SVG math question; the answer stays on the server |
| POST | `/api/logout` | | `{ ok: true }` |
| GET | `/api/me` | | current user and consent |
| GET | `/api/seller` | | seller user and `low_stock_alerts`, or 403 if not a seller |
| POST | `/api/seller/alerts` | `{ "enabled": true }` | saves the low-stock alert opt-in |
| GET | `/api/seller/listings` | | the seller's own listings |
| POST | `/api/seller/listings` | name, category, price, stock, description, image_url (optional, http/https) | new listing |
| DELETE | `/api/seller/listings/<id>` | | removes the seller's listing |
| GET | `/api/seller/orders` | | orders that include the seller's items, with only those items and their total |
| PATCH | `/api/seller/orders/<id>/status` | `{ "status": "shipped" }` (pending, processing, shipped, delivered) | `{ ok, status }` |
| GET | `/api/products/<id>/purchase-count` | | `{ count }`: units sold |
| GET | `/api/products/<id>/reviews` | | `{ reviews, avg_rating, count, user_review }` |
| POST | `/api/products/<id>/reviews` | `{ "rating": 5, "comment": "..." }` | new review; 403 unless the user bought the product, 409 if already reviewed |
| DELETE | `/api/reviews/<id>` | | removes the user's own review |
| POST | `/api/orders` | name, email, address, card_number (16 digits), expiry (`MM/YY`), cvv | order with `reference`; guests need consent first |
| GET | `/api/orders` | | signed-in user's orders, or 401 |
| POST | `/api/orders/lookup` | `{ "order_id": 1, "email": "..." }` | one order, so guests can find it later |
| GET | `/api/wishlist` | | signed-in user's saved products, or 401 |
| POST | `/api/wishlist` | `{ "product_id": 1 }` | saves a product |
| DELETE | `/api/wishlist/<id>` | | removes a saved product |

JSON and form bodies both work. Prefer JSON from Angular. Times such as `placed_at` and
`created_at` are UTC in ISO 8601 form, ending in `Z`.

## Product shape

```json
{
  "id": 1,
  "name": "Wireless headphones",
  "category": "Electronics",
  "price": 39.0,
  "stock": 12,
  "label": "In stock",
  "description": null,
  "image_url": null
}
```

Payment is simulated. The card number is validated and never stored; the order keeps a
confirmation `reference` instead.

Starter products use a path to the frontend's own files for `image_url`, such as `assets/products/speaker.svg`.

## Angular example

```ts
this.http.get('http://127.0.0.1:5050/api/products', { withCredentials: true });
this.http.post(
  'http://127.0.0.1:5050/api/cart/add',
  { product_id: 1 },
  { withCredentials: true }
);
```

Account creation requires `POST /api/account/consent` with `"accept"` first.
Search and the cart work with no account.
