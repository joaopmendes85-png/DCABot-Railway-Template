"""
DCA Bot — versão que corre no Railway do utilizador.
Lê configuração das variáveis de ambiente definidas pela app.
"""
import os
import json
import requests
import schedule
import time
import threading
from datetime import datetime, date

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")
DCA_ASSETS_RAW = os.getenv("DCA_ASSETS", "BTC:1.50;ETH:0.75")
BUY_TIME = os.getenv("BUY_TIME", "09:00")
REPORT_TIME = os.getenv("REPORT_TIME", "21:00")
PAPER_MODE = os.getenv("PAPER_MODE", "true").lower() == "true"

STATE_FILE = "dca_state.json"
EUR_USD_FALLBACK = 1.08


def parse_assets(raw):
    assets = {}
    for chunk in raw.split(";"):
        if ":" in chunk:
            sym, amount = chunk.split(":", 1)
            try:
                assets[f"{sym.strip().upper()}USDT"] = float(amount)
            except ValueError:
                pass
    return assets


DCA_CONFIG = parse_assets(DCA_ASSETS_RAW)


def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE, "r") as f:
            return json.load(f)
    return {
        "portfolio": {s: {"total_eur": 0.0, "total_units": 0.0, "num_compras": 0} for s in DCA_CONFIG},
        "historico": []
    }


def save_state(state):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=2)


def get_price_usdt(symbol):
    try:
        url = f"https://api.binance.com/api/v3/ticker/price?symbol={symbol}"
        r = requests.get(url, timeout=10)
        r.raise_for_status()
        return float(r.json()["price"])
    except Exception as e:
        print(f"[ERRO] Preço {symbol}: {e}")
        return None


def get_eur_usd_rate():
    try:
        r = requests.get("https://api.exchangerate-api.com/v4/latest/EUR", timeout=10)
        r.raise_for_status()
        return float(r.json()["rates"]["USD"])
    except Exception:
        return EUR_USD_FALLBACK


def send_telegram(msg, chat_id=None):
    if not TELEGRAM_TOKEN:
        print(f"[TELEGRAM OFF]\n{msg}")
        return
    target = chat_id or TELEGRAM_CHAT_ID
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
        requests.post(url, json={
            "chat_id": target,
            "text": msg,
            "parse_mode": "Markdown"
        }, timeout=10)
    except Exception as e:
        print(f"[ERRO Telegram] {e}")


def get_updates(offset=None):
    try:
        url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates"
        params = {"timeout": 20, "allowed_updates": ["message"]}
        if offset:
            params["offset"] = offset
        r = requests.get(url, params=params, timeout=30)
        r.raise_for_status()
        return r.json().get("result", [])
    except Exception:
        return []


def simular_compra():
    print(f"\n[{datetime.now()}] Compras DCA...")
    state = load_state()
    eur_usd = get_eur_usd_rate()
    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    for symbol, valor_eur in DCA_CONFIG.items():
        price_usdt = get_price_usdt(symbol)
        if price_usdt is None:
            continue
        valor_usdt = valor_eur * eur_usd
        units = valor_usdt / price_usdt
        price_eur = price_usdt / eur_usd

        if symbol not in state["portfolio"]:
            state["portfolio"][symbol] = {"total_eur": 0.0, "total_units": 0.0, "num_compras": 0}

        p = state["portfolio"][symbol]
        p["total_eur"] += valor_eur
        p["total_units"] += units
        p["num_compras"] += 1
        preco_medio = p["total_eur"] / p["total_units"]

        state["historico"].append({
            "timestamp": timestamp, "symbol": symbol,
            "valor_eur": valor_eur, "price_eur": round(price_eur, 2), "units": units
        })

        nome = symbol.replace("USDT", "")
        tag = "[PAPER]" if PAPER_MODE else "[REAL]"
        msg = (
            f"🟢 *{tag} Compra DCA*\n"
            f"━━━━━━━━━━━━━━━\n"
            f"💰 {nome}\n"
            f"💶 {valor_eur:.2f}€\n"
            f"📈 {price_eur:,.2f}€\n"
            f"🔢 {units:.8f} {nome}\n"
            f"📊 Médio: {preco_medio:,.2f}€\n"
            f"🗓️ #{p['num_compras']}"
        )
        send_telegram(msg)
        time.sleep(1)

    save_state(state)


def relatorio_diario():
    state = load_state()
    eur_usd = get_eur_usd_rate()
    hoje = date.today().strftime("%d/%m/%Y")
    total_inv = 0.0
    total_val = 0.0
    linhas = []
    for symbol, p in state["portfolio"].items():
        if p["num_compras"] == 0:
            continue
        nome = symbol.replace("USDT", "")
        price = (get_price_usdt(symbol) or 0) / eur_usd
        v = p["total_units"] * price
        medio = p["total_eur"] / p["total_units"] if p["total_units"] > 0 else 0
        pnl = v - p["total_eur"]
        pct = (pnl / p["total_eur"] * 100) if p["total_eur"] > 0 else 0
        total_inv += p["total_eur"]
        total_val += v
        s = "📈" if pnl >= 0 else "📉"
        linhas.append(
            f"{s} *{nome}*\n"
            f"   Inv: {p['total_eur']:.2f}€ ({p['num_compras']})\n"
            f"   Médio: {medio:,.2f}€ | Atual: {price:,.2f}€\n"
            f"   P&L: {pnl:+.4f}€ ({pct:+.2f}%)"
        )
    pnl_t = total_val - total_inv
    pct_t = (pnl_t / total_inv * 100) if total_inv > 0 else 0
    s_t = "🟢" if pnl_t >= 0 else "🔴"
    corpo = "\n\n".join(linhas) if linhas else "Sem compras."
    msg = (
        f"📋 *Relatório DCA — {hoje}*\n"
        f"━━━━━━━━━━━━━━━\n{corpo}\n\n"
        f"━━━━━━━━━━━━━━━\n💼 Investido: {total_inv:.2f}€\n"
        f"   Valor: {total_val:.4f}€\n"
        f"   P&L: {s_t} {pnl_t:+.4f}€ ({pct_t:+.2f}%)"
    )
    send_telegram(msg)


def cmd_status(chat_id):
    state = load_state()
    eur_usd = get_eur_usd_rate()
    linhas = []
    total_inv = 0.0
    total_val = 0.0
    for symbol, p in state["portfolio"].items():
        if p["num_compras"] == 0:
            continue
        nome = symbol.replace("USDT", "")
        price = (get_price_usdt(symbol) or 0) / eur_usd
        v = p["total_units"] * price
        medio = p["total_eur"] / p["total_units"] if p["total_units"] > 0 else 0
        pnl = v - p["total_eur"]
        pct = (pnl / p["total_eur"] * 100) if p["total_eur"] > 0 else 0
        total_inv += p["total_eur"]
        total_val += v
        s = "🟢" if pnl >= 0 else "🔴"
        linhas.append(f"{s} {nome}: {p['total_eur']:.2f}€ → {v:.4f}€ ({pct:+.2f}%)")
    if not linhas:
        send_telegram("ℹ️ Sem compras ainda.", chat_id)
        return
    pnl_t = total_val - total_inv
    pct_t = (pnl_t / total_inv * 100) if total_inv > 0 else 0
    s = "🟢" if pnl_t >= 0 else "🔴"
    msg = (
        f"📊 *Status*\n" + "\n".join(linhas)
        + f"\n\n{s} Total: {pnl_t:+.4f}€ ({pct_t:+.2f}%)"
    )
    send_telegram(msg, chat_id)


def telegram_listener():
    offset = None
    while True:
        updates = get_updates(offset)
        for u in updates:
            offset = u["update_id"] + 1
            msg = u.get("message", {})
            text = msg.get("text", "").strip().lower()
            chat_id = str(msg.get("chat", {}).get("id", ""))
            if chat_id != str(TELEGRAM_CHAT_ID):
                continue
            if text in ["/status"]:
                cmd_status(chat_id)
            elif text in ["/relatorio", "/report"]:
                relatorio_diario()
        time.sleep(1)


def main():
    print("=" * 50)
    print("  DCA Bot — corrente no Railway")
    print(f"  Modo: {'PAPER' if PAPER_MODE else 'REAL'}")
    print(f"  Ativos: {list(DCA_CONFIG.keys())}")
    print(f"  Compra: {BUY_TIME} | Relatório: {REPORT_TIME}")
    print("=" * 50)

    threading.Thread(target=telegram_listener, daemon=True).start()
    schedule.every().day.at(BUY_TIME).do(simular_compra)
    schedule.every().day.at(REPORT_TIME).do(relatorio_diario)

    print("⚡ Compra inicial de teste...")
    simular_compra()

    while True:
        schedule.run_pending()
        time.sleep(30)


if __name__ == "__main__":
    main()
