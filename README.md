# Kcalku — Telegram Calorie Tracker

Kcalku is a Telegram bot that logs your meals from text descriptions or photos. It identifies ingredients, looks up their macronutrients, and stores everything in Postgres. You can check your daily calorie and macro totals at any time with a single command.

---

## Manual Setup Checklist

Work through these steps once before running the bot.

### 1. Anthropic API Key

- Go to https://console.anthropic.com
- Sign up → API Keys → Create Key
- Copy the key
- Maps to: `ANTHROPIC_API_KEY`
- Cost: pay-as-you-go, no subscription. Roughly $0.50/month at 3 meals/day.

### 2. Telegram Bot Token

- Open Telegram → search for **@BotFather** → start a chat
- Send `/newbot` and follow the prompts (choose a name and username)
- BotFather will send you a token — save it immediately (you cannot retrieve it again)
- Maps to: `TELEGRAM_BOT_TOKEN`

### 3. USDA FoodData Central API Key

- Go to https://fdc.nal.usda.gov/api-guide.html and click "Get an API Key"
- Free, no credit card required — key arrives by email instantly
- Maps to: `USDA_API_KEY`

### 4. Open Food Facts

- No account or API key needed. The bot uses it automatically.

### 5. Mikr.us Server

- Purchase the **Mikrus 2.1** plan at https://mikr.us (75 zł/year)
- After purchase, check your panel for:
  - SSH host → `SSH_HOST`
  - SSH port (not 22 — Mikr.us assigns a non-standard port) → `SSH_PORT`
  - SSH username → `SSH_USER`
- Enable the shared Postgres add-on in the Mikr.us panel and copy the DSN → `POSTGRES_DSN`

### 6. GitHub Actions Secrets

Generate a dedicated deploy key (do this on your local machine):

```bash
ssh-keygen -t ed25519 -C "deploy" -f ~/.ssh/kcalku_deploy
ssh-copy-id -i ~/.ssh/kcalku_deploy.pub -p YOUR_SSH_PORT user@YOUR_SERVER
```

Then in your GitHub repo go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret | Value |
|---|---|
| `SSH_HOST` | Your Mikr.us server hostname or IP |
| `SSH_PORT` | SSH port from the Mikr.us panel |
| `SSH_USER` | Your SSH username |
| `SSH_PRIVATE_KEY` | Contents of `~/.ssh/kcalku_deploy` |

---

## `.env` Reference

Copy `.env.example` to `.env` and fill in your values.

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

---

## First Deploy

Run these steps once on the Mikr.us server over SSH.

```bash
# 1. SSH into the server
ssh -p YOUR_SSH_PORT user@YOUR_SERVER

# 2. Clone the repo
sudo mkdir -p /opt/calorie_tracker
sudo chown $USER /opt/calorie_tracker
cd /opt/calorie_tracker
git clone https://github.com/YOUR_USERNAME/YOUR_REPO.git .

# 3. Create virtualenv and install dependencies
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt

# 4. Create .env with real values
nano .env

# 5. Run the database migration
python db.py --migrate

# 6. Install the systemd service
sudo cp calorie-tracker.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable calorie-tracker
sudo systemctl start calorie-tracker
```

After this, every push to `main` triggers an automatic deploy via GitHub Actions.

---

## Bot Commands

| Command | What it does |
|---|---|
| Any text message | Log a meal from a description (e.g. "chicken rice bowl with salad") |
| Any photo | Log a meal from a photo — the bot identifies what's on the plate |
| `/today` | Daily macro summary vs your targets |
| `/week` | 7-day calorie and macro breakdown |

---

## How Deploys Work

Every push to `main` triggers GitHub Actions, which SSHes into the Mikr.us server, pulls the latest code, reinstalls dependencies, and restarts the bot service automatically.
