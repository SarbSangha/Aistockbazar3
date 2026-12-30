# AIStockBazar · option 3

A third, separate version of AI Stock Bazar, built from the design in `AIStockBazar-v2.pdf`: a
clean white gallery with a full-width hero carousel, search with colour matching, filters, a
Style Match quiz, featured collections, a Layout studio for headline mock-ups, moodboards and a
usage guide. The backend is the option 2 backend copied here, so this folder holds the whole site
with its own database and images; nothing is shared with options 1 or 2.

- **frontend/**: React 19 + Vite + React Router (port 5176)
- **backend/**: Python FastAPI + SQLAlchemy (SQLite locally, Postgres in production), Pillow image
  pipeline, local disk or S3/R2 storage (port 8020)
- **tools/push_images.py**: sends a folder of images to a running site
- The design delivery is kept alongside: `AIStockBazar-Source-v2/` and its zip (static source),
  `AIStockBazar-v2.html` (single-file build) and `AIStockBazar-v2.pdf`.

## Run locally

Use two terminals, from this folder.

**Backend** (http://127.0.0.1:8020, API docs at `/docs`)

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8020
```

On first start the database (`backend/data/aistockbazar3.db`) is created and seeded with the
design's 33 images, 6 categories (People, Travel, Festivals, Business, Food, Lifestyle) and
6 collections, from `backend/seed_images/`, then the four Uttarayan images and collection from
design v3.2. A database that already has the design's images gets those four once, on its next start. Reset it with `python -m app.seed --reset`.
Tests: `pip install -r requirements-dev.txt`, then `python -m pytest -q`.

**Frontend** (http://localhost:5176)

```bash
cd frontend
npm install
npm run dev
```

Vite forwards `/api` and `/media` to the backend on port 8020 (change with `VITE_API_PROXY`).
Options 1 and 2 use ports 8000/5174 and 8010/5175, so all three can run at the same time.

## What talks to the backend

| Feature | API |
| --- | --- |
| Gallery, search, type, category, mood and format filters, Show more | `GET /api/images?q=&kind=&category=&mood=&orientation=&page=` |
| Search words | filler words ignored, plurals match, "photos"/"illustrations" set the type |
| Search by colour (the palette button next to search) | `POST /api/images/colour-match` |
| Style Match results | `GET /api/images/recommend?codes=` |
| Find similar | `GET /api/images/{code}/similar` |
| Explore menu, collections, featured shelf | `GET /api/categories`, `GET /api/collections` |
| Image dialog download (watermarked preview, counted) | `GET /api/images/{code}/preview` |

Saved images stay in the visitor's browser (localStorage), as in the design. The Layout studio,
crop previews and moodboards are drawn in the browser from the watermarked previews.

### Design v3.2

The header (rearranged from the design: Pricing, icons, Style Match), "More to explore", the image of the week, search suggestions,
card quick actions, compare and share links follow design v3.2 (`styles/stock.css`,
`components/Discover.jsx`, `components/shop.jsx`). They use the site's real accounts, not the design's demo checkout:

- The cart lists images to license together, one credit each. Pricing shows the active plans from
  admin, and Request plan sends the same request as the account page. Nothing is charged online.
- "Fresh arrivals" shows your newest uploads, filled up with the Uttarayan series until there are four.
  "Trending now" starts with the most downloaded images. The curated lists are in `frontend/src/lib.js`.
- Cart, compare, recent searches and recently viewed images stay in the visitor's browser.
- Share links look like `/#image=AB-2` and `/#set=AB-2,AB-9`.

Not built from v3.2: folders, search alerts, ZIP downloads, search by composition, Hindi search words, and the extra filters
(people, setting, region and so on), which need details the catalogue doesn't store yet.

### Colour search

Every image keeps a small colour histogram (216 colour bins from a 56 × 56 thumbnail), computed
when it is uploaded. The browser builds the same histogram from the reference picture the visitor
chooses and sends only the numbers, never the picture; the server ranks the catalogue by how closely the
histograms overlap. For images uploaded before this existed, run
`python -m app.cli palettes` once to fill them in.

Originals are stored without GPS, camera and other hidden data, with the line in `COPYRIGHT_NOTICE` added. For files uploaded
before that was automatic, run `python -m app.cli clean-originals` once. Search is measured by
`tests/test_search_quality.py`: add a line there when a buyer's search goes wrong, and synonyms in `app/words.py`.

## Accounts, plans and licences

Same as option 2. Customers sign up with email and password, or Google (set `GOOGLE_CLIENT_ID`;
without it the button is hidden). Signed-in customers see their credits in the header and on
`/account`, where they also choose a plan. In the image dialog they license the full-resolution
original with one credit; licensed images download again for free.

Until online payment is added, choosing a plan files a request and shows
`PAYMENT_INSTRUCTIONS`. The customer pays you offline; an owner then activates the plan in admin.

## Admin

The first visit to **`/admin`** creates the owner account (when the server has an `ADMIN_TOKEN`,
it asks for it once). After that, owners manage requests, customers, plans, sales, uploads, the
library, the team and the staff log; contributors can only upload and manage images.

**Browsing** shows what people do on the site: searches (and which found nothing), images viewed,
saved and downloaded, visits to the plans, plan requests, licences and sign-ins. Filter it by
customer, plan, type of activity or period. A customer's own timeline is under Customers > the
customer > Browsing activity; their signed-in devices, with "Sign out everywhere", are under Plan
and account.

- The browser sends browsing events in batches to `POST /api/activity` (`frontend/src/track.js`);
  sign-ins, plan requests, licences and downloads are recorded by the server.
- Signed-out visitors are recorded without a name and are not linked to an account later. Staff
  and IP addresses are not recorded. The sign-up form and About dialog tell visitors about it.
- Events are deleted after `ACTIVITY_DAYS` (default 365).

Moods in the upload form are the design's **Warm, Calm and Bright**.

### AI details

With a Claude API key on the server, the upload page fills in each image's title, description,
category, tags, moods and type, so photos with random file names can still be found by search.

- Up to 40 files: each image is read as soon as it is added. Check the forms, then press Upload.
- More than 40: each image is read as it uploads. Those the AI has doubts about are saved as drafts;
  filter the Library by Drafts, tick them and press **Publish selected**.
- The AI does not guess places or events. Write what you know in the note above the drop area first.
- Fields you typed, and the category, moods or type chosen for the batch, are never replaced.
- Files already on the site are skipped before they are read, so they cost nothing.

Turn it on with `ANTHROPIC_API_KEY` in the host's environment. Locally, put `ANTHROPIC_API_KEY=...`
in `backend/.env` (ignored by git) and start with `uvicorn app.main:app --reload --port 8020 --env-file .env`.
`AI_MODEL` changes the model (default `claude-opus-5-6`). Every image read is billed to the key's
account, contributors' uploads included, so set a spend limit in the Claude Console. A 1024 px copy
without location data is sent to Anthropic, which may keep it for up to 30 days. If the model's safety
check declines a picture, another Claude model is tried automatically (`fallbacks` in `app/describe.py`).

### PC uploader

`uploader/` is a Windows app for filling the catalogue: choose a folder, Claude Code on that PC writes
the details, and the images go to the site through the admin API. It needs no Claude API key. See
`uploader/README.md`.

To send thousands of images to the live site from any computer with Python 3.9+:

```bash
python tools/push_images.py PHOTOS_DIR --site https://aistockbazar3.onrender.com --category-from-folder --create-categories
```

## Deploy

### On a Windows PC

`deploy/windows/GO-LIVE.txt` is the step-by-step guide. Build the package for that PC with
`cd frontend && npm run build`, then `backend/.venv/Scripts/python deploy/windows/package.py`, which writes
`AiBazar-Server.zip` (site, setup scripts, nightly backup, Caddy settings; no data or secrets).

### On Render

`render.yaml` is a Render Blueprint: on Render choose **New > Blueprint**, pick the repository,
and it builds the `Dockerfile` (one container: FastAPI serving the built React app) on the free
plan with a generated `ADMIN_TOKEN`. The free plan's disk is wiped on every deploy, so the
catalogue is seeded again on start, and **uploads, customer accounts, plans and licences only
last with `DATABASE_URL` (Postgres) and S3 storage set**, as described in `render.yaml`.

Set both together, starting with an empty database. With Postgres alone, the database remembers
images whose files the next deploy wipes, so every picture on the site breaks.

To run the tests on Postgres, give each test file its own empty, throwaway database:
`TEST_DATABASE_URL=postgresql://... python -m pytest -q tests/test_races.py`.
