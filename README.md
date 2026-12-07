# CryptoPilot

CryptoPilot is a multi-wallet crypto portfolio intelligence MVP. Users enter public wallet addresses; the application consolidates holdings, retrieves wallet P&L, checks token-market and contract-security signals, calculates a deterministic risk score, asks Groq to interpret the evidence, and generates a PDF report.

**[Live Demo](https://socketcircuit.onrender.com)** - Try it out now!

<img width="750" height="400" alt="image" src="https://github.com/user-attachments/assets/7833eb0e-8fd2-4fae-bdb3-21d038badcd3" />


## Architecture

- **FastAPI** serves the static HTML/CSS/JavaScript dashboard and API.
- **LangGraph** orchestrates four agents sequentially:
  1. Market Intelligence — Zerion portfolio, positions and P&L APIs.
  2. Token Intelligence — DEX Screener, GeckoTerminal and GoPlus.
  3. Portfolio Risk — deterministic Python metrics with a bounded Groq review.
  4. Portfolio Advisor — Groq-generated findings and informational recommendations.
- **ReportLab + Matplotlib** generate the PDF report.
- The PDF is streamed to the browser as the final analysis event. The browser creates a temporary Blob URL for preview and download; the server does not save reports to disk, a database, or object storage.


## 1. Requirements

- Python 3.10 or newer (Python 3.11 recommended).
- Update API Keys in .env
  - Zerion API key: https://dashboard.zerion.io/
  - Groq API key: https://console.groq.com/keys
  - GoPlus API key(optional): https://gopluslabs.io/
  - DEX Screener and GeckoTerminal use their public API endpoints

## 2. Install and run locally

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



Open http://127.0.0.1:8000 to access the app


## 3. How to use

1. Open the deployed or local dashboard.
2. Enter up to five EVM or Solana public wallet addresses, one per line.
3. Click **Analyze portfolio**.
4. Follow the live agent progress timeline.
5. View the PDF in the dashboard or download it.

The PDF is held temporarily in the browser's memory as a Blob URL. Download it before refreshing or closing the page. The server does not retain a report copy.

## 4. Agent Workflow and methodology
The system uses **LangGraph** to orchestrate four agents sequentially.





