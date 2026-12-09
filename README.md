# VORTEX Personal Assistant & Biometric OS Shell

VORTEX is a local-first React + Electron + Django personal assistant with:

- **24/7 Biometric Face Lock**: Multi-monitor always-on-top kiosk lock on startup, low-light/backlight-enhanced ONNX SCRFD + ArcFace verification, multi-pose face calibration, backup PBKDF2 PIN, automatic absence/intruder locking, spoken countdown alerts, and optional Windows login auto-launch.
- **Always-On Selective Mic Guard**: Zero-clipping Web Audio VAD ring buffer, self-TTS echo suppression, `"Vortex"` wake-phrase & direct-address filtering (ignores normal conversations/phone calls), `12s` follow-up conversation window, `faster-whisper` local transcription, and Resemblyzer owner voiceprint verification.
- **Desktop & Intelligence Tools**: App launch/close, volume/media/brightness control, active window & screen capture, local file/codebase reading, live web/Wikipedia/finance search, semantic RAG memory, and persistent local SQLite + `data/` backups.

## Fresh Laptop Restore / Setup

```powershell
git clone git@github.com:varchasvakhare2022/V.O.R.T.E.X.git
cd V.O.R.T.E.X
.\setup.ps1
```

This creates `backend/.venv`, installs all backend & frontend packages, sets up local `backend/.env` (local SQLite mode), applies migrations to `backend/db.sqlite3`, and builds `frontend/dist/`.

## Run VORTEX

```powershell
cd frontend
npm run start
```

(Electron automatically starts the local Django backend on `127.0.0.1:8000`.)

## Back Up Local Data & Database to GitHub

Your local chat database (`backend/db.sqlite3`), biometric face/voice profiles (`data/*.npy`, `data/*.npz`), memory notes (`data/memory.json`), and workflows (`data/workflows/`) are tracked locally so nothing is lost across laptop resets (`.env` and `data/security_config.json` PIN hashes remain excluded from Git).

```powershell
.\sync-backup.ps1 "Update local backup"
```
