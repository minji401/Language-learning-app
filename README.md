# Contextual Echo

Language-learning MVP. A conversation is captured, transcribed, turned into reusable local expressions, and reviewed on a simple spaced-repetition schedule.

## Architecture

The app uses three services with different jobs:

- **Supabase** owns accounts, Postgres, and the private `recordings` audio bucket. Row-level security keeps each user on their own rows. The app uploads audio directly to Storage at `{userId}/{file}`.
- **Express API** (`apps/api`) owns the slow work. With the service-role key it downloads that audio, sends it to Whisper, asks GPT-4o for key sentences, and writes `sentences` plus `review_cards`.
- **FastAPI beta** (`beta_pipeline/api.py`) receives audio directly from the capture screen, runs the local preservation/transcription pipeline, and returns a transient timeline with AI-generated English suggestions.

Express is the MVP processor because a transcription plus a generation call is a poor fit for a short-lived Edge Function. The analysis service is isolated, so Claude can replace GPT-4o later without touching storage or review.

The capture screen also has a beta speech-analysis path backed by `beta_pipeline/api.py`:

```
Capture (record / pick audio)
  -> GET /health
  -> POST /api/v1/analyze (multipart audio, hesitation_threshold_ms, target_lang)
  -> Analysis result (original speech/filler/pause events + English suggestions)
```

The API keeps the uploaded audio and intermediate files in a temporary directory, removes them after the response, and does not persist analysis results. The preserved transcript and original event text are returned separately from AI-generated English suggestions. Transcription runs through the local Whisper pipeline; when an OpenAI key is configured, the resulting transcript is sent to OpenAI for native-expression conversion. The endpoint is unauthenticated and intended for local beta testing only; do not expose it to the public internet.

```
Home (record / upload)
  -> Supabase Storage + POST /recordings
  -> POST /recordings/:id/process
       Whisper transcript
       GPT-4o sentences (original, local expression, Korean, context, examples)
  -> Analysis screen
  -> Sentence detail (save / unsave)
  -> Review tab (again / hard / good / easy)
```

## Layout

```
apps/mobile          Expo Router app (Home, Capture, Analysis, Sentence, Review)
apps/api             Express API
packages/shared      Types shared by the app and the API
supabase/migrations  Postgres schema, RLS, and the recordings bucket
```

The mobile app contains the beta speech-analysis result screen and the Supabase-backed recording, sentence, and review screens. Sample recordings remain available as local examples. The Express routes require Supabase/OpenAI configuration; the speech-analysis API has its own Python dependencies.

## Run

```bash
npm install --prefix apps/api
npm install --prefix apps/mobile
npm run api
npm run mobile
```

Copy `apps/api/.env.example` to `apps/api/.env`, `apps/mobile/.env.example` to `apps/mobile/.env`, and `beta_pipeline/.env.example` to `beta_pipeline/.env`. Generate a random token with `python -c "import secrets; print(secrets.token_urlsafe(32))"`, then set the same value as `BETA_API_TOKEN` in `beta_pipeline/.env` and `EXPO_PUBLIC_SPEECH_API_TOKEN` in `apps/mobile/.env`. Replace the example token before starting the API.

```bash
python -m pip install -r beta_pipeline/requirements.txt
python -m uvicorn beta_pipeline.api:app --host 127.0.0.1 --port 8000
```

Restart both services after changing the token. Analysis requests require this bearer token; `/health` remains public and does not trigger analysis.

The beta API allows 10 analysis requests per client IP per hour by default. Adjust `BETA_ANALYZE_RATE_LIMIT` and `BETA_ANALYZE_RATE_WINDOW_SECONDS` in `beta_pipeline/.env` if needed. This in-memory limit resets when the API restarts and is intended only for local development; it is not a production quota or a substitute for user authentication. Keep `OPENAI_API_KEY` in `beta_pipeline/.env` (never in the mobile app). The mobile example points to `http://10.0.2.2:8000` for an Android emulator. For a physical device, bind the API to `0.0.0.0`, set `EXPO_PUBLIC_SPEECH_API_URL` in `apps/mobile/.env` to the development computer's LAN IP, and allow the device to reach port 8000 on a trusted network only. The Expo `EXPO_PUBLIC_` token is bundled into the development app, so do not treat it as a secret for a publicly distributed app or expose this beta API to the internet.

Apply `supabase/migrations/20260924120000_init.sql` in the Supabase SQL editor, or with the Supabase CLI.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | Liveness |
| GET | `/recordings` | Recent history |
| POST | `/recordings` | Register an uploaded audio path |
| GET | `/recordings/:id` | Transcript and extracted sentences |
| POST | `/recordings/:id/process` | Transcribe, extract, and schedule review cards |
| GET | `/sentences/:id` | Sentence detail |
| PATCH | `/sentences/:id` | Save or unsave |
| GET | `/reviews/due` | Cards due now |
| POST | `/reviews/:id/grade` | `{ "grade": "again" \| "hard" \| "good" \| "easy" }` |

Authenticated routes expect `Authorization: Bearer <supabase access token>`.

### Speech-analysis beta API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/health` | API liveness |
| POST | `/api/v1/analyze` | Bearer-token protected multipart audio analysis; rate limited per client IP |

The analysis response contains `preserved_transcript`, timestamped speech/filler/pause events, per-speaker statistics, learning feedback, context-aware English suggestions, and AI/fallback validation status. Uploaded files and intermediate results are temporary and removed after the response.
