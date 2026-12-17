# NahaLabs Voice

A Sesotho voice employee for WhatsApp. A customer sends a Sesotho voice note; the system
transcribes it, understands it, answers in Sesotho and sends spoken Sesotho back.

## What is real today

| Stage | Provider | Licence | Runs on |
| --- | --- | --- | --- |
| Speech to text | `dsfsi-anv/whisper-small-anv-sot` | Apache-2.0 | CPU, ~1.3x realtime on one core |
| Text to speech | `UBC-NLP/Simba-TTS-sot` | CC BY 4.0 | CPU, ~0.4x realtime on one core |
| Language model | **mock** until a provider is chosen | - | - |

Measured on real NCHLT Sesotho recordings (cc-by-4.0): mean WER 0.20 over 6 clips.
Round trip (generate speech, transcribe it back): WER 0.37.

The mock providers are labelled everywhere: `is_mock=True` on the result, `mock-` in the
provider name, a warning line in the turn summary, `is_mock` on the stored message, and the
`MOCK PROVIDER - NOT REAL SESOTHO MODEL OUTPUT` banner. No mock output is ever presented as
model output.

## Layout

```
app/providers/      ASR, TTS and LLM interfaces, real providers, labelled mocks
app/audio/          ffmpeg: validation by content, 16 kHz normalise, Opus for WhatsApp
app/pipeline/       one conversation turn: audio in -> ASR -> LLM -> TTS -> audio out
app/whatsapp/       webhook (signature, dedupe, queue), Graph client, worker
app/db/             SQLAlchemy models, tenant-scoped repository, Alembic migrations
app/api/            FastAPI app, health, tenant-scoped dashboard endpoints
scripts/            demo_pipeline.py, demo_webhook.py
tests/              16 tests: signature, dedupe, tenancy, audio, pipeline
```

## Run it

```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
pip install transformers soundfile pyarrow fastapi uvicorn httpx sqlalchemy alembic pytest
python -m alembic upgrade head
python scripts/demo_pipeline.py <sesotho-voice-note.wav>   # audio in, Sesotho audio out
python scripts/demo_webhook.py <sesotho-voice-note.wav>    # signed webhook, queue, worker
python -m pytest tests -q
uvicorn app.api.main:app --reload
```

## WhatsApp endpoint

`GET /api/whatsapp/webhook` answers the Meta challenge with `WHATSAPP_VERIFY_TOKEN`.
`POST /api/whatsapp/webhook` requires a valid `X-Hub-Signature-256`, deduplicates on the
WhatsApp message id, writes a job row and returns 200 immediately. All model work happens in
`app/whatsapp/worker.py`.

## Not done yet

- Real language model (needs a provider choice and an account).
- Dashboard screens and the remaining business tables: leads, bookings, knowledge base,
  agents, usage, subscriptions.
- Authentication: the API currently takes the tenant from an `X-Org-Id` header, which must be
  replaced with real sessions before a customer touches it.
- No live Meta test number yet: the webhook is proven against a fake Graph transport.
