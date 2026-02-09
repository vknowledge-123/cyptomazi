const fmt2 = (n) => (n === null || n === undefined ? "—" : Number(n).toFixed(2));
const money = (n) => (n === null || n === undefined ? "—" : `${Number(n).toFixed(2)} USDT`);

function setText(id, value) {
  const el = document.getElementById(id);
  if (el) el.textContent = value;
}

function renderMovers(tableId, rows) {
  const t = document.getElementById(tableId);
  if (!t) return;
  t.innerHTML = `
    <tr>
      <th>Symbol</th><th>% (4h)</th><th>Price</th>
    </tr>
    ${rows
      .map((r) => {
        const cls = r.pct_change_4h >= 0 ? "pos" : "neg";
        const px = r.live_price ?? r.current;
        return `<tr>
          <td><span class="badge">${r.symbol}</span></td>
          <td class="${cls}">${fmt2(r.pct_change_4h)}%</td>
          <td>${fmt2(px)}</td>
        </tr>`;
      })
      .join("")}
  `;
}

function renderLadders(rows) {
  const t = document.getElementById("ladders");
  if (!t) return;
  t.innerHTML = `
    <tr>
      <th>Symbol</th><th>Phase</th><th>Dir</th><th>Qty</th><th>Avg</th><th>Last</th><th>Mark</th><th>Price</th>
      <th>U.P&L</th><th>R.P&L</th><th>Target</th><th>TSL</th><th>Adds</th><th></th>
    </tr>
    ${rows
      .map((r) => {
        const pnlCls = r.unrealized_pnl_usdt >= 0 ? "pos" : "neg";
        const dirCls = r.direction === "LONG" ? "pos" : "neg";
        return `<tr>
          <td><span class="badge">${r.symbol}</span></td>
          <td>${r.phase_index + 1}/3</td>
          <td class="${dirCls}">${r.direction}</td>
          <td>${fmt2(r.position_qty)}</td>
          <td>${fmt2(r.avg_entry_price)}</td>
          <td>${fmt2(r.last_price)}</td>
          <td>${fmt2(r.mark_price)}</td>
          <td>${fmt2(r.price)}</td>
          <td class="${pnlCls}">${fmt2(r.unrealized_pnl_usdt)}</td>
          <td>${fmt2(r.realized_pnl_usdt)}</td>
          <td>${fmt2(r.target_price)}</td>
          <td>${fmt2(r.trail_stop_price)}</td>
          <td>${r.adds_done}/${r.max_adds}</td>
          <td><button class="btnSmall" data-sym="${r.symbol}" data-act="close">Square off</button></td>
        </tr>`;
      })
      .join("")}
  `;
}

async function postJson(url, body) {
  const r = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!r.ok) throw new Error(await r.text());
  return await r.json();
}

document.getElementById("sessionForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const apiKey = document.getElementById("apiKey").value || "";
  const apiSecret = document.getElementById("apiSecret").value || "";
  try {
    await postJson("/api/session/start", { apiKey, apiSecret });
    document.getElementById("apiKey").value = "";
    document.getElementById("apiSecret").value = "";
    setText("sessionHint", "Session active.");
  } catch (err) {
    setText("sessionHint", `Error: ${err.message}`);
  }
});

document.getElementById("configForm")?.addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {
    base_order_notional_usdt: Number(document.getElementById("baseNotional").value),
    leverage: Number(document.getElementById("leverage").value),
    step_pct: Number(document.getElementById("stepPct").value),
    trailing_stop_pct: Number(document.getElementById("tslPct").value),
    target_pct_primary: Number(document.getElementById("t1Pct").value),
    target_pct_secondary: Number(document.getElementById("t2Pct").value),
  };
  try {
    await postJson("/api/config", payload);
  } catch (err) {
    console.error(err);
  }
});

document.getElementById("ladders")?.addEventListener("click", async (e) => {
  const btn = e.target.closest("button");
  if (!btn) return;
  if (btn.dataset.act !== "close") return;
  const sym = btn.dataset.sym;
  try {
    await postJson(`/api/ladders/${encodeURIComponent(sym)}/close`, {});
  } catch (err) {
    console.error(err);
  }
});

function applyConfigToInputs(cfg) {
  document.getElementById("baseNotional").value = cfg.base_order_notional_usdt;
  document.getElementById("leverage").value = cfg.leverage;
  document.getElementById("stepPct").value = cfg.step_pct;
  document.getElementById("tslPct").value = cfg.trailing_stop_pct;
  document.getElementById("t1Pct").value = cfg.target_pct_primary;
  document.getElementById("t2Pct").value = cfg.target_pct_secondary;
}

function connectWs() {
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/updates`);
  const stateEl = document.getElementById("wsState");
  ws.onopen = () => (stateEl.textContent = "Live");
  ws.onclose = () => {
    stateEl.textContent = "Reconnecting…";
    setTimeout(connectWs, 800);
  };
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.type === "snapshot") {
      if (msg.movers) {
        renderMovers("gainers", msg.movers.gainers || []);
        renderMovers("losers", msg.movers.losers || []);
        setText("moversTs", msg.movers.computed_at ? `Computed: ${msg.movers.computed_at}` : "");
      }
      if (msg.account) {
        setText("equity", money(msg.account.equity_usdt));
        setText("usedMargin", money(msg.account.used_margin_usdt));
        setText("freeMargin", money(msg.account.free_margin_usdt));
        setText("uPnl", money(msg.account.unrealized_pnl_usdt));
        setText("rPnl", money(msg.account.realized_pnl_usdt));
        setText("gPnl", money((msg.account.unrealized_pnl_usdt || 0) + (msg.account.realized_pnl_usdt || 0)));
      }
      if (msg.config) applyConfigToInputs(msg.config);
      if (msg.ladders) renderLadders(msg.ladders);
    }
  };
}

connectWs();
