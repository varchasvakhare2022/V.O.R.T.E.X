# VORTEX Django Backend

This backend powers the React + Electron frontend in `../frontend`.

## What It Does

- Stores conversations and messages
- Exposes chat APIs used by the frontend
- Uses an LLM provider for richer assistant replies
- Falls back to the existing VORTEX personality brain if the LLM is unavailable
- Reuses the existing VORTEX memory system for notes and note recall

## API Endpoints

- `GET /api/health/`
- `GET /api/conversations/`
- `POST /api/conversations/`
- `GET /api/conversations/<id>/messages/`
- `POST /api/chat/`

## LLM Providers

Configured in `.env`:

- `ollama` for local models
- `openai` for cloud models
- fallback personality replies if neither is available

## Setup

```bash
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

Create `.env` from `.env.example` and adjust values if needed.

## Run

```bash
python manage.py migrate
python manage.py runserver
```

The frontend should point to:

```text
http://localhost:8000/api/
```
