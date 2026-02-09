# Binance USDⓈ-M Perps Dashboard

FastAPI app that:

- Computes top 5 gainers and top 5 losers for USDⓈ-M PERPETUAL symbols using % change vs ~4 hours ago
- Subscribes to Binance Futures websocket streams for those 10 symbols
- Runs a ladder/pyramiding strategy and shows positions + P&L in a dashboard

Important: this build does not place real orders (public market data only).

## Run

```powershell
python -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --reload
```

Open `http://127.0.0.1:8000`.

