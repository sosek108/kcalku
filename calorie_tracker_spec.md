# Calorie tracker — Claude Code build spec

## What we're building
A Telegram bot that accepts meal descriptions (text or photo), extracts ingredients,
looks up macronutrients via external APIs, and stores the results in Postgres.
The user can query their daily and weekly intake via bot commands.

---

## Stack
- Python 3.11+
- Anthropic SDK (`anthropic`) — claude-haiku-4-5 for text agents, claude-sonnet-4-6 for vision
- `python-telegram-bot` — Telegram interface
- `httpx` — async HTTP for nutrition APIs
- `psycopg2-binary` — Postgres
- `python-dotenv` — env vars

---

## Environment variables (`.env`)
```
ANTHROPIC_API_KEY=
TELEGRAM_BOT_TOKEN=
USDA_API_KEY=
POSTGRES_DSN=postgresql://user:password@localhost:5432/calories

# User's daily targets
TARGET_KCAL=2400
TARGET_PROTEIN_G=150
TARGET_CARBS_G=280
TARGET_FAT_G=80
```

---

## Postgres schema

Run this once to set up the database:

```sql
CREATE TABLE IF NOT EXISTS meals (
    id           SERIAL PRIMARY KEY,
    logged_at    TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    meal_name    TEXT,
    raw_input    TEXT,
    kcal         NUMERIC(7,2),
    protein_g    NUMERIC(6,2),
    carbs_g      NUMERIC(6,2),
    fat_g        NUMERIC(6,2),
    fibre_g      NUMERIC(6,2),
    source       TEXT,        -- 'usda' | 'open_food_facts' | 'llm_estimate'
    confidence   TEXT         -- 'high' | 'medium' | 'low'
);

CREATE INDEX IF NOT EXISTS meals_logged_at_idx ON meals (logged_at);
```

---

## Project structure

```
calorie_tracker/
├── .env                          # never committed
├── .gitignore
├── requirements.txt
├── main.py                       # Telegram bot entry point
├── pipeline.py                   # Core meal processing pipeline
├── nutrition_apis.py             # USDA and Open Food Facts clients
├── db.py                         # Postgres read/write helpers
├── prompts.py                    # All LLM prompt strings
└── .github/
    └── workflows/
        └── deploy.yml            # GitHub Actions CI/CD
```

---

## pipeline.py — core logic

The pipeline runs these steps in order for every meal input:

### Step 1 — Extract ingredients (LLM)
Call `claude-sonnet-4-6` if input is a photo (base64 image), otherwise `claude-haiku-4-5`.

System prompt (in `prompts.py`):
```
You are a nutrition assistant. Extract all ingredients from the meal description or photo.
Translate everything to English. Estimate the weight in grams for each ingredient based on
typical portion sizes if not specified.

Return ONLY valid JSON, no explanation, no markdown:
{
  "meal_name": "short English meal name",
  "ingredients": [
    {"name": "chicken breast", "weight_g": 200},
    {"name": "brown rice", "weight_g": 150}
  ]
}
```

### Step 2 — Macro lookup (parallel HTTP)
For each ingredient, try both APIs concurrently using `asyncio.gather`.
Use the first successful result. Priority order: USDA → Open Food Facts.

**USDA FoodData Central** — best for whole/raw ingredients (meat, veg, grains):
```
GET https://api.nal.usda.gov/fdc/v1/foods/search
  ?query={ingredient_name}
  &api_key={USDA_API_KEY}
  &dataType=Foundation,SR Legacy
  &pageSize=1
```
Extract per-100g values for: Energy (kcal), Protein, Carbohydrate, Total lipid (fat), Fiber.

**Open Food Facts** — best for packaged/branded products, no API key required:
```
GET https://world.openfoodfacts.org/cgi/search.pl
  ?search_terms={ingredient_name}
  &search_simple=1
  &action=process
  &json=1
  &page_size=1
```
Extract from `nutriments`: `energy-kcal_100g`, `proteins_100g`, `carbohydrates_100g`,
`fat_100g`, `fiber_100g`.

A result is considered valid only if `kcal_per_100g > 0`. Discard zero-filled responses.

### Step 3 — LLM fallback (first-class step, not a last resort)
If both APIs return no valid result, call `claude-haiku-4-5`. This covers restaurant
dishes (e.g. "Salad Story pumpkin bowl"), regional meals, and anything homemade:

```
Estimate the macronutrients per 100g for: {ingredient_name}
This may be a restaurant dish, regional meal, or homemade recipe.
Return ONLY valid JSON, no explanation:
{"kcal": 0, "protein_g": 0, "carbs_g": 0, "fat_g": 0, "fibre_g": 0, "confidence": "medium"}

Use "high" confidence for common dishes you know well, "medium" for estimates,
"low" for highly uncertain guesses.
```

### Step 4 — Calculate totals
For each ingredient (from API results):
```python
factor = ingredient["weight_g"] / 100
kcal     += api_result["kcal_per_100g"]     * factor
protein  += api_result["protein_per_100g"]  * factor
carbs    += api_result["carbs_per_100g"]    * factor
fat      += api_result["fat_per_100g"]      * factor
fibre    += api_result["fibre_per_100g"]    * factor
```

### Step 5 — Write to Postgres
Insert one row into `meals` with all totals, the source API used, and the raw input text.

---

## db.py — database helpers

```python
def insert_meal(meal_name, raw_input, kcal, protein_g, carbs_g, fat_g, fibre_g, source, confidence)
def get_today_totals() -> dict   # SUM macros WHERE logged_at::date = CURRENT_DATE
def get_week_rows() -> list      # SELECT * WHERE logged_at >= NOW() - INTERVAL '7 days'
```

`get_today_totals` query:
```sql
SELECT
    COALESCE(SUM(kcal), 0)       AS kcal,
    COALESCE(SUM(protein_g), 0)  AS protein_g,
    COALESCE(SUM(carbs_g), 0)    AS carbs_g,
    COALESCE(SUM(fat_g), 0)      AS fat_g,
    COALESCE(SUM(fibre_g), 0)    AS fibre_g,
    COUNT(*)                     AS meal_count
FROM meals
WHERE logged_at::date = CURRENT_DATE;
```

---

## main.py — Telegram bot

### Handlers

**Any text message** → run pipeline → reply with meal summary:
```
Logged: Chicken rice bowl
  Calories  720 kcal
  Protein   54 g
  Carbs     78 g
  Fat       22 g
  Fibre      4 g
Source: USDA
```

**Any photo message** → download photo → convert to base64 → run pipeline with vision
prompt → same reply format.

**`/today` command** → query `get_today_totals()` → reply:
```
Today — 3 meals logged

  Calories   1,840 / 2,400 kcal  (560 remaining)
  Protein      112 / 150 g       (38 remaining)
  Carbs        210 / 280 g       (70 remaining)
  Fat           58 / 80 g        (22 remaining)
```
If any macro is within 10% of the target, append a warning line:
`! Protein is close to your daily limit.`

**`/week` command** → query `get_week_rows()` → reply with one line per day:
```
Last 7 days
  Mon  1,840 kcal  P 112g  C 210g  F 58g
  Tue  2,100 kcal  P 145g  C 245g  F 71g
  ...
```

### Error handling
- If the LLM returns invalid JSON, retry once with a stricter prompt asking for JSON only.
- If both nutrition APIs fail for an ingredient, use the LLM fallback — this is expected for restaurant dishes and regional meals, not an error condition.
- If Postgres is unreachable, reply: "Could not save meal — database unavailable. Try again."
- Wrap all handlers in try/except and reply with a friendly error message rather than silently failing.

---

## Deployment

### Server: Mikr.us 2.1
- Use the shared Postgres instance provided by Mikr.us (no self-hosted DB needed).
- Update `POSTGRES_DSN` in `.env` to the shared instance credentials from the Mikr.us panel.
- Mikr.us does not provide a public IPv4 — the bot uses **polling**, so no inbound port
  is needed. This works fine out of the box.

### One-time server setup (run manually via SSH)
```bash
# On the Mikr.us server
sudo mkdir -p /opt/calorie_tracker
sudo chown $USER /opt/calorie_tracker
cd /opt/calorie_tracker

python3 -m venv venv
source venv/bin/activate
pip install anthropic python-telegram-bot httpx psycopg2-binary python-dotenv

# Create .env with real values (never commit this file)
nano .env

# Run schema migration once
python db.py --migrate
```

### systemd service
Create `/etc/systemd/system/calorie-tracker.service`:

```ini
[Unit]
Description=Calorie tracker Telegram bot
After=network.target

[Service]
WorkingDirectory=/opt/calorie_tracker
ExecStart=/opt/calorie_tracker/venv/bin/python main.py
Restart=always
RestartSec=5
EnvironmentFile=/opt/calorie_tracker/.env

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable calorie-tracker
sudo systemctl start calorie-tracker
```

---

## CI/CD — GitHub Actions

Every push to `main` automatically deploys to the Mikr.us server.

### How it works
1. GitHub SSHes into the server using a stored private key
2. Pulls latest code from the repo
3. Reinstalls dependencies
4. Restarts the systemd service

### Required GitHub secrets
Add these in your repo → Settings → Secrets → Actions:

| Secret | Value |
|---|---|
| `SSH_HOST` | Your Mikr.us server IP or hostname |
| `SSH_PORT` | SSH port assigned by Mikr.us (not 22 — check your panel) |
| `SSH_USER` | Your SSH username on the server |
| `SSH_PRIVATE_KEY` | Contents of your `~/.ssh/id_ed25519` private key |

### `.github/workflows/deploy.yml`
Add this file to your repo:

```yaml
name: Deploy to Mikr.us

on:
  push:
    branches: [main]

jobs:
  deploy:
    runs-on: ubuntu-latest

    steps:
      - name: Deploy via SSH
        uses: appleboy/ssh-action@v1.0.3
        with:
          host: ${{ secrets.SSH_HOST }}
          port: ${{ secrets.SSH_PORT }}
          username: ${{ secrets.SSH_USER }}
          key: ${{ secrets.SSH_PRIVATE_KEY }}
          script: |
            set -e
            cd /opt/calorie_tracker
            git pull origin main
            source venv/bin/activate
            pip install -q -r requirements.txt
            sudo systemctl restart calorie-tracker
            echo "Deploy complete"
```

### `requirements.txt`
Claude Code should generate this file. It must be committed to the repo so the CI step
can install dependencies. Generate with:
```bash
pip freeze > requirements.txt
```

### `.gitignore`
Make sure `.env` is never committed:
```
.env
venv/
__pycache__/
*.pyc
```

### SSH key setup (one-time)
```bash
# On your local machine — generate a deploy key
ssh-keygen -t ed25519 -C "github-actions-deploy" -f ~/.ssh/calorie_deploy

# Copy the public key to the server
ssh-copy-id -i ~/.ssh/calorie_deploy.pub -p YOUR_SSH_PORT user@YOUR_SERVER

# Add the private key contents to GitHub secrets as SSH_PRIVATE_KEY
cat ~/.ssh/calorie_deploy
```

---

## README.md

Claude Code must generate a `README.md` in the project root covering everything the user
needs to set up manually before running the bot. Write it in clear English, no jargon.

### Required sections

#### 1. What this does
Three-sentence summary: Telegram bot, logs meals via text or photo, tracks daily macros
against personal targets, stores data in Postgres.

#### 2. Manual setup checklist
A numbered checklist the user works through once before touching any code.
Each item must include: what it is, where to get it, and which `.env` key it maps to.

Items to cover:

**Anthropic API key**
- URL: https://console.anthropic.com
- Steps: sign up → API Keys → Create Key
- Maps to: `ANTHROPIC_API_KEY`
- Note: pay-as-you-go, no subscription. ~$0.50/month for 3 meals/day.

**Telegram bot token**
- Steps: open Telegram → search @BotFather → `/newbot` → follow prompts
- Maps to: `TELEGRAM_BOT_TOKEN`
- Note: save the token BotFather sends — you can't retrieve it again.

**USDA FoodData Central API key**
- URL: https://fdc.nal.usda.gov/api-guide.html → "Get an API Key"
- Free, no credit card, key arrives by email instantly
- Maps to: `USDA_API_KEY`

**Open Food Facts**
- No account or key needed. Used automatically. Nothing to set up.

**Mikr.us server**
- Plan: Mikrus 2.1 (75 zł/year) — https://mikr.us
- After purchase: note the SSH host, SSH port (not 22 — check the panel), and username
- Enable shared Postgres in the Mikr.us panel → copy the DSN
- Maps to: `SSH_HOST`, `SSH_PORT`, `SSH_USER`, `POSTGRES_DSN`

**GitHub Actions secrets**
- In your repo: Settings → Secrets and variables → Actions → New repository secret
- Generate a deploy key: `ssh-keygen -t ed25519 -C "deploy" -f ~/.ssh/calorie_deploy`
- Copy public key to server: `ssh-copy-id -i ~/.ssh/calorie_deploy.pub -p SSH_PORT user@host`
- Secrets to add: `SSH_HOST`, `SSH_PORT`, `SSH_USER`, `SSH_PRIVATE_KEY` (contents of private key file)

#### 3. `.env` reference
Full list of every variable, what it does, and whether it's required or optional:

```
ANTHROPIC_API_KEY      # required — Anthropic console
TELEGRAM_BOT_TOKEN     # required — @BotFather on Telegram
USDA_API_KEY           # required — fdc.nal.usda.gov
POSTGRES_DSN           # required — from Mikr.us panel (shared Postgres)

TARGET_KCAL=2400       # optional — your daily calorie target
TARGET_PROTEIN_G=150   # optional — grams
TARGET_CARBS_G=280     # optional — grams
TARGET_FAT_G=80        # optional — grams
```

#### 4. First deploy
Step-by-step for the one-time manual server setup:
1. SSH into the Mikr.us server
2. Clone the repo into `/opt/calorie_tracker`
3. Create the virtualenv and install deps: `python3 -m venv venv && source venv/bin/activate && pip install -r requirements.txt`
4. Create `.env` with real values
5. Run the schema migration: `python db.py --migrate`
6. Install and start the systemd service
7. Push any commit to `main` — GitHub Actions handles all future deploys automatically

#### 5. Bot commands
| Command | What it does |
|---|---|
| (any text) | Log a meal from a description |
| (any photo) | Log a meal from a photo |
| `/today` | Daily macro summary vs your targets |
| `/week` | 7-day calorie and macro trend |

#### 6. How deploys work
One sentence: every push to `main` triggers GitHub Actions which SSHes into the server,
pulls the latest code, reinstalls dependencies, and restarts the bot service.

---

## Build order for Claude Code

1. Create project structure, `requirements.txt`, and `.gitignore`
2. Write `README.md` following the spec in the README section above
3. Write `db.py` with `--migrate` CLI flag and run the schema migration
4. Write `nutrition_apis.py` — implement and test USDA and Open Food Facts clients
5. Write `prompts.py` — extraction prompt and LLM fallback prompt
6. Write `pipeline.py` — wire steps 1–5 together, test with a hardcoded meal string
7. Write `main.py` — add Telegram handlers, test `/today` and `/week` with dummy DB data
8. Write `.github/workflows/deploy.yml` and `calorie-tracker.service`
9. Push to GitHub, verify CI deploys cleanly
10. Test end-to-end with a real Telegram message and a real photo
