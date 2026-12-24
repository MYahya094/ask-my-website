# Ask My Website

Ask My Website is a small chat widget you host yourself. It reads the pages of your own website and then answers your visitors' questions using only what those pages say, with links to the pages it used.

## Who it is for

Small and mid-size businesses that get the same questions by email and phone every week: opening hours, delivery areas, prices that are already on the site, how to book, what is included. You put one line of code on your website and the widget answers those questions around the clock. When it cannot answer, it says so and points the visitor to your email or phone number.

You need a website, a server or a laptop that can run Docker or Python, and an API key from Anthropic or OpenAI. You pay the model provider directly for what you use. There is no subscription for this tool.

## What it will not do

- It will not make things up. If the answer is not on your website, it says "I don't have that information on this website" and offers your contact details.
- It will not read private pages, forms, logins or PDFs. Only public HTML pages are used.
- It will not quote prices or opening hours that are not written on your pages.
- It will not learn from visitor conversations. Each question is answered fresh from the index.
- It will not re-crawl your site on its own in v0.1. Run the crawl command again after you change your pages.

## Quick start with Docker

Build the image once, then replace the values and run it:

```bash
git clone https://github.com/MYahya094/ask-my-website
cd ask-my-website
docker build -t ask-my-website .

docker run -d --name ask-my-website \
  -e SITE_URL=https://www.example.com \
  -e BUSINESS_NAME="Example Bakery" \
  -e ANTHROPIC_API_KEY=sk-ant-... \
  -e HANDOFF_EMAIL=hello@example.com \
  -v ./data:/app/data \
  -p 8000:8000 \
  ask-my-website
```

On first start it crawls your site (a few minutes for 200 pages), saves the index in `./data`, and starts serving. Open http://localhost:8000 to try the widget and copy the embed snippet.

Prefer Compose? Copy `.env.example` to `.env`, fill it in, then run `docker compose up -d`.

## Quick start without Docker

Python 3.11 or newer is required.

```bash
pipx install git+https://github.com/MYahya094/ask-my-website
export SITE_URL=https://www.example.com
export BUSINESS_NAME="Example Bakery"
export ANTHROPIC_API_KEY=sk-ant-...
export HANDOFF_EMAIL=hello@example.com

ask-my-website crawl               # builds ./data/index.json
ask-my-website serve --host 0.0.0.0 --port 8000
```

On Windows PowerShell use `$env:SITE_URL = "https://www.example.com"` instead of `export`. You can also put the settings in a `.env` file in the folder where you run the commands.

Try a question from the terminal without the widget:

```bash
ask-my-website ask "What are your opening hours?"
```

## Add the widget to your website

Paste this one line before the closing `</body>` tag of your pages, replacing `YOUR-HOST` with the address your server is reachable on:

```html
<script src="https://YOUR-HOST/widget.js" defer></script>
```

A round chat button appears in the bottom right corner. It opens a 360 pixel panel with your business name in the header, shows source links under each answer, and shows your email or phone when it cannot answer. It works on phones, respects the visitor's reduced motion setting, and keeps the last six turns of the conversation in memory while the page is open.

If your widget is served from a different domain than your website, set `ALLOWED_ORIGINS=https://www.example.com` so only your site can call the API.

## How it answers

1. Crawl. The crawler starts at `SITE_URL`, follows links on the same domain, respects `robots.txt`, skips images, PDFs and other non HTML files, and stops at `MAX_PAGES`. It waits `CRAWL_DELAY_SECONDS` between requests and identifies itself as `AskMyWebsite/0.1`.
2. Index. Each page is cleaned (menus, footers, scripts and forms removed), split into passages of about 300 words with 50 words of overlap, and stored in a local BM25 search index at `DATA_DIR/index.json`. No vector database and no embedding key are needed.
3. Retrieve. For every question the `TOP_K` best matching passages are selected locally.
4. Answer with sources. Only those passages are sent to the model, with strict instructions to answer from them alone, keep it short, never invent prices or hours, and reply in the visitor's language. The pages behind the cited passages are returned as source links.
5. Handover. If the passages do not cover the question, or no passage matches, the widget says it does not have that information and shows `HANDOFF_EMAIL` and `HANDOFF_PHONE`.

Every answer is logged as one JSON line with token counts and the estimated cost, so you can see what visitors ask and what it costs.

## Privacy

Only the public pages of your own website are read, and the index stays on your server. Each visitor question, together with the matching passages from your pages, is sent to the model provider you configured (Anthropic or OpenAI) to generate the answer. Nothing is sent anywhere else. Check your provider's data policy for how long they keep API requests.

## Running cost

The default model is Claude Sonnet 5.5 (`claude-sonnet-5-5`), which is accurate enough for answering from your own pages at a fraction of the top model's price. You can switch with the `MODEL` setting: `claude-haiku-5-5` for the lowest cost, `claude-opus-5-5` for the strongest answers. Estimated cost per 1,000 answered questions, assuming about 3,000 input tokens (instructions plus six passages) and 150 output tokens per question at Anthropic list prices:

| Model | Input per 1M tokens | Output per 1M tokens | About per 1,000 questions |
|---|---|---|---|
| `claude-sonnet-5-5` (default) | $2.00 | $10.00 | $7.50 |
| `claude-opus-5-5` | $4.00 | $20.00 | $15.00 |
| `claude-haiku-5-5` | $0.10 | $0.50 | $0.40 |

A shop that gets 300 questions a month on the default model pays roughly $2.25 a month in model usage. `GET /api/stats` shows the running estimate for your server, plus how many questions were handed over to you and how many never needed a model call. Prices for OpenAI models are not built in, so the estimate shows 0 for them; check OpenAI's pricing page.

## Configuration

All settings are environment variables. A `.env` file in the working directory is read too. See `.env.example`.

| Variable | Default | What it does |
|---|---|---|
| `SITE_URL` | (required) | The website to crawl, for example `https://www.example.com` |
| `BUSINESS_NAME` | `Our website` | Name shown in the widget header and used in the prompt |
| `ANTHROPIC_API_KEY` | empty | Anthropic key. Used first when both keys are set |
| `OPENAI_API_KEY` | empty | OpenAI key, used when no Anthropic key is set |
| `MODEL` | `claude-sonnet-5-5` or `gpt-4o-mini` | Model id for the chosen provider |
| `MAX_PAGES` | `200` | Maximum number of pages to crawl |
| `CRAWL_DELAY_SECONDS` | `0.5` | Pause between page requests |
| `HANDOFF_EMAIL` | empty | Email shown when the widget cannot answer |
| `HANDOFF_PHONE` | empty | Phone number shown when the widget cannot answer |
| `ALLOWED_ORIGINS` | `*` | Comma separated list of website origins allowed to call the API |
| `DATA_DIR` | `./data` | Folder where the index is stored |
| `RATE_LIMIT_PER_MINUTE` | `20` | Questions allowed per visitor IP per minute |
| `TRUSTED_PROXIES` | `0` | Reverse proxies in front of the server. `0` ignores `X-Forwarded-*` headers; set `1` behind a single nginx or Caddy |
| `MAX_QUESTION_CHARS` | `500` | Longest question accepted |
| `TOP_K` | `6` | Passages sent to the model per question |

## For developers

- Package layout: `src/ask_my_website/` with `config.py`, `crawler.py`, `extract.py`, `chunker.py`, `index.py`, `providers.py`, `answer.py`, `ratelimit.py`, `api.py`, `cli.py` and the plain JS and CSS widget in `static/`.
- API: `POST /api/ask` with `{"question": "...", "history": [{"role": "user", "content": "..."}]}` returns `{"answer", "sources": [{"url", "title"}], "handoff", "handoff_email", "handoff_phone"}`. `GET /api/stats` returns `pages`, `chunks`, `questions_answered`, `handoffs`, `handoff_rate`, `model_calls_skipped` and `estimated_cost_usd` (counts only: visitor questions stay in the answer log and are never exposed there), `GET /health`, `GET /widget.js`, `GET /widget.css`, and `GET /` for the demo page.
- Providers implement `answer(system, messages) -> ProviderResult(text, input_tokens, output_tokens, model)`. `FakeProvider` is used in tests; nothing in the test suite touches the network.
- The Anthropic provider uses the official `anthropic` SDK with `output_config={"effort": "low"}`, which suits short factual answers on current Claude models. The OpenAI provider uses the official `openai` SDK Chat Completions API.
- Forwarded headers are only trusted when `TRUSTED_PROXIES` is set. With `TRUSTED_PROXIES=N`, the rate limit key is the `X-Forwarded-For` entry N places from the right (the address your own outermost proxy added), so a client cannot get a fresh window by sending a made up header. `X-Forwarded-Proto` is used for the widget URL under the same setting.

Local development:

```bash
git clone https://github.com/MYahya094/ask-my-website
cd ask-my-website
python -m pip install -e ".[dev]"
ruff check .
pytest -q
```

## Roadmap

- v0.2: scheduled re-crawl so the index follows your site changes.
- v0.3: optional OpenAI embeddings for better matching on large sites.
- v0.4: thumbs up and down on answers so you can see what to improve.

## Licence

MIT. See `LICENSE`.

Built by Muhammad Yahya, https://www.myahya.com
