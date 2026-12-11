# WorkPilot AI — Credential Setup Guide

This guide explains **exactly** how to obtain and configure your real **Gemini API** and **Google Workspace OAuth 2.0** credentials without editing any Python or TypeScript source code.

---

## 1. Obtain Your Gemini API Key

1. Open **Google AI Studio**: `https://aistudio.google.com/apikey`
2. Sign in with your Google account and click **Create API key**.
3. Select (or create) a Google Cloud project for WorkPilot AI and copy the generated key.
4. Set `GEMINI_API_KEY` in `backend/.env` (or root `.env` when using Docker Compose).

---

## 2. Enable Required Google Workspace APIs

1. Open **Google Cloud Console**: `https://console.cloud.google.com/`
2. Select the same Google Cloud project you used (or create a dedicated project named **WorkPilot AI**).
3. Go to **APIs & Services -> Library** (`https://console.cloud.google.com/apis/library`) and enable all four APIs:
   - **Gmail API** (`gmail.googleapis.com`)
   - **Google Calendar API** (`calendar-json.googleapis.com`)
   - **Google Sheets API** (`sheets.googleapis.com`)
   - **Google Drive API** (`drive.googleapis.com`) *(required to list accessible spreadsheets via `sheets.list_spreadsheets`)*

---

## 3. Configure the OAuth Consent Screen

1. Open **APIs & Services -> OAuth consent screen** (`https://console.cloud.google.com/apis/credentials/consent`).
2. Select **External** (or **Internal** if using a Google Workspace organization).
3. Fill in:
   - **App name**: `WorkPilot AI`
   - **User support email**: your Google email address
   - **Developer contact information**: your Google email address
4. Under **Scopes**, add:
   - `openid`
   - `email`
   - `profile`
   - `https://www.googleapis.com/auth/gmail.modify`
   - `https://www.googleapis.com/auth/calendar.events`
   - `https://www.googleapis.com/auth/spreadsheets`
   - `https://www.googleapis.com/auth/drive.metadata.readonly`
5. Under **Test users** (while the app is in Testing status), click **Add Users** and add your Google account email (this must match `OWNER_EMAIL` if configured).

---

## 4. Create the OAuth 2.0 Client ID & Secret

1. Open **APIs & Services -> Credentials** (`https://console.cloud.google.com/apis/credentials`).
2. Click **+ CREATE CREDENTIALS -> OAuth client ID**.
3. Set **Application type** to **Web application**.
4. Set **Name** to `WorkPilot AI Local Web Client`.
5. Under **Authorized JavaScript origins**, add:
   - `http://localhost:5173`
   - `http://localhost:8000`
6. Under **Authorized redirect URIs**, add the exact callback URI:
   - `http://localhost:8000/api/v1/integrations/google/callback`
7. Click **Create**, then copy the **Client ID** and **Client secret**.

---

## 5. Generate Security & Encryption Keys

If you need fresh keys (or before production deployment), generate random cryptographic secrets:

```powershell
python -c "import secrets; from cryptography.fernet import Fernet; print('APP_SECRET_KEY=' + secrets.token_urlsafe(48)); print('TOKEN_ENCRYPTION_KEY=' + Fernet.generate_key().decode())"
```

---

## 6. Enter Credentials into Environment Files (No Code Changes)

Open `C:\Users\Vansh\WorkPilot-AI\backend\.env` (already gitignored) and fill in:

| Variable | Value to Enter | Required For |
| :--- | :--- | :--- |
| `AI_PROVIDER` | `gemini` | Enables real Gemini inference |
| `GEMINI_API_KEY` | Your Google AI Studio key | Gemini LLM planning & grounding |
| `GEMINI_MODEL` | `gemini-2.5-flash` (or supported model) | Gemini model selection |
| `INTEGRATIONS_PROVIDER` | `google` | Enables real Gmail, Calendar, Sheets APIs |
| `GOOGLE_CLIENT_ID` | Your OAuth 2.0 Web Client ID | Google OAuth Sign-In & API tokens |
| `GOOGLE_CLIENT_SECRET` | Your OAuth 2.0 Web Client Secret | Google OAuth token exchange & refresh |
| `GOOGLE_REDIRECT_URI` | `http://localhost:8000/api/v1/integrations/google/callback` | Must match Cloud Console exactly |
| `APP_SECRET_KEY` | Random 48+ byte secret | Backend cryptographic secret |
| `TOKEN_ENCRYPTION_KEY` | Valid Fernet base64 key | Encrypts OAuth access/refresh tokens in DB |
| `LOCAL_DEV_AUTH_ENABLED` | `false` | Enforces real authenticated sessions |
| `OWNER_EMAIL` | Your Google email (e.g. `you@gmail.com`) | Restricts single-owner access to your account |
| `OWNER_PASSWORD` | Optional local owner password | Allows login before linking Google OAuth |
| `DATABASE_URL` | PostgreSQL or SQLite URL | Persistent workflows, sessions, checkpoints |

For **Docker Compose**, copy `.env.example` to `.env` in `WorkPilot-AI/` and set the same variables there.

---

## 7. Run Migrations & Restart Backend

After editing `backend/.env`:

```powershell
cd C:\Users\Vansh\WorkPilot-AI\backend
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Start the frontend in a second terminal:

```powershell
cd C:\Users\Vansh\WorkPilot-AI\frontend
npm run dev
```

Then open `http://localhost:5173`, click **Sign in with Google Workspace** (or sign in with `OWNER_EMAIL` + `OWNER_PASSWORD` and click **Connect Google Workspace** under **Tools & Integrations**).
