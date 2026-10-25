# CryptoPilot

CryptoPilot is a multi-wallet crypto portfolio intelligence MVP. Users enter public wallet addresses; the application consolidates holdings, retrieves wallet P&L, checks token-market and contract-security signals, calculates a deterministic risk score, asks Groq to interpret the evidence, and generates a PDF report.

## Architecture

- **FastAPI** serves the static HTML/CSS/JavaScript dashboard and API.
- **LangGraph** orchestrates four agents sequentially:
  1. Market Intelligence — Zerion portfolio, positions and P&L APIs.
  2. Token Intelligence — DEX Screener, GeckoTerminal and GoPlus.
  3. Portfolio Risk — deterministic Python metrics with a bounded Groq review.
  4. Portfolio Advisor — Groq-generated findings and informational recommendations.
- **ReportLab + Matplotlib** generate the PDF report.
- The PDF is streamed to the browser as the final analysis event. The browser creates a temporary Blob URL for preview and download; the server does not save reports to disk, a database, or object storage.

## Project structure

```text
cryptopilot/
├── main.py
├── frontend/
│   ├── index.html
│   ├── style.css
│   └── script.js
├── agents/
│   ├── __init__.py
│   ├── market_intelligence.py
│   ├── token_intelligence.py
│   ├── portfolio_risk.py
│   └── portfolio_advisor.py
├── workflow/
│   ├── __init__.py
│   ├── graph.py
│   └── state.py
├── reporting/
│   ├── __init__.py
│   ├── pdf_generator.py
│   └── charts.py
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

## 1. Requirements

- Python 3.10 or newer (Python 3.11 recommended).
- A Zerion API key.
- A Groq API key (optional for the deterministic fallback, but required for full AI narrative).
- GoPlus API key is optional; the public security endpoint may work without it depending on current provider policy.

## 2. Get API keys

- Zerion: https://dashboard.zerion.io/
- Groq: https://console.groq.com/keys
- GoPlus: https://gopluslabs.io/

DEX Screener and GeckoTerminal use their public API endpoints in this MVP.

## 3. Install and run locally

From the project root:

### Windows PowerShell

```powershell
py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

Open `.env` and add your API keys. Then load the environment variables and start the app:

```powershell
Get-Content .env | ForEach-Object {
  if ($_ -match '^([^#=]+)=(.*)$') {
    [Environment]::SetEnvironmentVariable($matches[1], $matches[2], 'Process')
  }
}
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
cp .env.example .env
set -a
source .env
set +a
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000

Health check: http://127.0.0.1:8000/health

## 4. Deploy to Leapcell

Create a Python service from the project repository.

- **Root / working directory:** repository root (`cryptopilot/`).
- **Build command:** `pip install -r requirements.txt`
- **Start command:** `uvicorn main:app --host 0.0.0.0 --port ${PORT:-8080}`
- **Runtime:** Python 3.11 (or a supported Python 3.10+ runtime).
- Add the following as Leapcell environment variables/secrets:
  - `ZERION_API_KEY`
  - `GROQ_API_KEY`
  - `GOPLUS_API_KEY` (optional)
  - `GROQ_MODEL` (optional; default `llama-3.3-70b-versatile`)

Do not commit `.env` or API keys. The frontend is served by FastAPI from the same service; no separate frontend deployment is needed.

## 5. How to use

1. Open the deployed or local dashboard.
2. Enter up to five EVM or Solana public wallet addresses, one per line.
3. Click **Analyze portfolio**.
4. Follow the live agent progress timeline.
5. View the PDF in the dashboard or download it.

The PDF is held temporarily in the browser's memory as a Blob URL. Download it before refreshing or closing the page. The server does not retain a report copy.

## Data and risk methodology

- Wallet holdings are merged by chain + contract address, never by ticker symbol.
- Wallet-level provenance is retained internally during consolidation.
- Zerion's `only_simple` filter is used to avoid adding DeFi positions on top of their underlying wallet assets in this MVP.
- P&L values are summed across supplied wallets. A missing P&L response is reported as unavailable/partial coverage rather than interpreted as zero performance.
- Token checks are performed on up to 25 contract holdings (prioritizing top valued positions plus unpriced/lesser-known memecoins) using batched provider calls.
- Risk metrics are value-weighted in Python: concentration (0–25), liquidity & exit depth (0–25), contract/authority security (0–30), speculative/memecoin exposure (0–10), and a 24-hour price-move proxy (0–10), alongside per-token 0–100 risk scores.
- Groq can adjust the deterministic baseline by at most five points and must provide a reason. Groq does not calculate portfolio balances or invent numeric metrics.
- Missing data lowers confidence and is not treated as proof of safety.
- A 24-hour price change is only a proxy; it is not historical realized volatility.

## Important implementation notes / MVP limitations

- Zerion response schemas and provider coverage can evolve. Validate the returned fields against your API plan and current API documentation before production use.
- The chain identifier mapping in `agents/token_intelligence.py` covers major EVM chains and Solana. Add mappings for any additional Zerion chain identifiers you want to support.
- Solana token contracts are checked through DEX Screener, GeckoTerminal, and GoPlus's Solana token security endpoint (`/api/v1/solana/token_security`).
- The app limits token checks to 25 contract holdings (20 top valued + up to 5 unpriced/lesser-known tokens) and pagination to 10 pages per wallet to keep request volume bounded.
- The PDF is sent to the browser in the final streamed event, so the server does not need persistent or shared report storage. The browser holds the PDF temporarily for preview and download.
- For a public deployment, add authentication, per-IP rate limiting, abuse controls, request concurrency limits and stronger wallet-input quotas before sharing widely. Public wallet addresses are not secrets, but analysis requests can consume your API quotas.
- This is an educational portfolio-screening tool, not financial, tax or legal advice. It does not trade or connect to wallets.

## Troubleshooting

- `ZERION_API_KEY is not configured`: add the key to the environment where the server process runs.
- Zerion `401`: check the key and Basic Auth configuration.
- Zerion `429`: API quota or rate limit reached; wait and retry.
- Groq errors: the app falls back to a deterministic narrative if Groq is unavailable. Confirm the key and model availability.
- Missing token data: the chain or contract may not be indexed by the provider. Missing data is not a safe-token result.
- The PDF preview disappears after refreshing or closing the page; run the analysis again if you did not download it.
