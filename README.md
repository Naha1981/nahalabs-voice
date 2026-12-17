# NahaLabs Voice

A Sesotho voice employee for WhatsApp. A customer sends a Sesotho voice note; the system
transcribes it, understands it, answers in Sesotho and sends spoken Sesotho back.

## What is real today

| Stage | Provider | Licence | Runs on |
| --- | --- | --- | --- |
| Speech to text | `dsfsi-anv/whisper-small-anv-sot` | Apache-2.0 | CPU, ~1.3x realtime on one core |
| Text to speech | `UBC-NLP/Simba-TTS-sot` | CC BY 4.0 | CPU, ~0.4x realtime on one core |
| Language model | chain: Groq -> Google AI Studio -> OpenRouter, free tiers | - | - |
| Retrieval | BM25 over the business's own hours, services, answers and documents | in-house | milliseconds |

Measured on real NCHLT Sesotho recordings (cc-by-4.0): mean WER 0.20 over 6 clips.
Round trip (generate speech, transcribe it back): WER 0.37.

The mock providers are labelled everywhere: `is_mock=True` on the result, `mock-` in the
provider name, a warning line in the turn summary, `is_mock` on the stored message, and the
`MOCK PROVIDER - NOT REAL SESOTHO MODEL OUTPUT` banner. No mock output is ever presented as
model output.

## The language-model chain

`app/providers/llm_chain.py` tries providers in order and moves to the next one on a rate limit,
quota error, timeout, 5xx, bad key or empty answer. The caller sees one answer; the turn never dies
because one free tier ran dry. Order and why:

1. **Groq** - fastest of the three (their table lists 280-1000 tokens/second), so the customer waits
   least. Its per-model limits are small: `openai/gpt-oss-120b` is listed at 10 requests/minute and
   100 requests/day, which is a busy morning for one shop.
2. **Google AI Studio** - frontier quality with a per-project daily free quota; slower than Groq but
   a much larger daily budget, so it is the second engine.
3. **OpenRouter** - free models share one global pool with request caps and 429s, so it is the
   safety net at the end, not a primary.

Several models can be listed per provider (comma-separated in `GROQ_MODEL` and friends), so a
retired model costs one attempt instead of the whole provider. Every attempt is logged
(`llm.answered provider=... attempt=... fallback=True`) and written to the `llm_calls` table, so a
fallback is a fact you can query, not a claim.

Keys live only in the server environment. They are sent as bearer headers, never in the request
body, never to the browser, never in the repo.

## Sign in

Every API call needs a session. The tenant comes from the signed-in user, never from a header.

```bash
python scripts/seed_demo.py          # demo workspace, owner@demo.nahalabs.co.za / demo-salon-2026
```

`POST /api/auth/register` creates a business, its owner and a session in one step.
`POST /api/auth/login` sets an HttpOnly, SameSite=Lax cookie; the token is stored only as a hash.
Five failed attempts in fifteen minutes lock that email and IP for the window. Passwords are
scrypt hashes. Writes also require a same-origin `Origin`, and roles are enforced on the server:
a viewer can read but not change anything.

## Business knowledge

The agent answers from this business's own records and nothing else:

- `business_hours`, `business_services`, `business_faqs` for structured facts;
- `knowledge_documents` chunked into `knowledge_chunks` for policies and price lists;
- `context.build(org_id, query)` assembles them, retrieval is scored per organisation;
- every retrieval that feeds an answer is written to `retrieval_logs`, so an answer can be traced.

Retrieval is lexical BM25 today: no embedding model, nothing leaves the machine. The interface is
`build(db, org_id, query)`, so an embedding provider can replace the scoring without touching callers.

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

- Real language model (needs a provider choice and an account). The interface is ready: set
  `LLM_PROVIDER=openai-compatible` with `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL`.
- Dashboard screens and the remaining business tables: leads, bookings, knowledge base,
  agents, usage, subscriptions.
- Password reset, email verification, and team invitations.
- Embedding-based retrieval for large knowledge bases.
- No live Meta test number yet: the webhook is proven against a fake Graph transport.
