# CP317Capstone: G49 E-Commerce Application

A small online store for CP317A (Group G49). Shoppers search, add to a cart and check out, with or without an account. Sellers list products, get low-stock alerts and update order status.

- Frontend: Angular 17 in `CP317Capstone-Frontend/` (port 4200)
- Backend: Flask 3 JSON API in `backend/` (port 5050), with a SQLite database

## Requirements

- Python 3.10 or newer
- Node.js 18 or newer, with npm
- A modern web browser

On Windows, use `python` instead of `python3` and activate the virtual environment with `.venv\Scripts\activate`.

## Run it

**1. Backend** (first terminal):

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 app.py
```

The API runs at http://127.0.0.1:5050. On the first run it creates `backend/store.db` with starter products and the two test accounts below.

**2. Frontend** (second terminal):

```bash
cd CP317Capstone-Frontend
npm install
npx ng serve --port 4200
```

**3.** Open http://localhost:4200. The Products page is the home page.

## Test accounts

| Role | Email | Password |
|---|---|---|
| Shopper | `shopper@test.local` | `password1` |
| Seller | `seller@test.local` | `password1` |

Guest checkout needs no account. To check out, use the simulated test card `4242 4242 4242 4242`, any future expiry such as `12/40`, and CVV `123`. No real payment is made.

## Run the tests

```bash
cd backend
python3 -m unittest test_app
```

## Reset the data

Stop the backend, delete `backend/store.db`, and start the backend again. A fresh database with the starter products and test accounts is created.

## Notes

- The test accounts have known passwords. Remove them (see `DEMO_ACCOUNTS` in `backend/app.py`) before any public deployment.
- For a shared machine, set your own secret before starting the backend: `export SECRET_KEY=your-own-long-random-value`.
- Payment is simulated. Card numbers are validated and never stored.
- API reference: `backend/API.md`.
