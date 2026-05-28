import os
from dotenv import load_dotenv

load_dotenv()

import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask, jsonify, render_template_string

app = Flask(__name__)

# --- Database Helper ---
def get_db_connection():
    return psycopg2.connect(
        dbname=os.getenv('DB_NAME'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASS'),
        host=os.getenv('DB_HOST'),
        port=os.getenv('DB_PORT', '5432')
    )

# --- API Routes ---
@app.route('/api/test_connection')
def test_connection():
    try:
        conn = get_db_connection()
        conn.close()
        return jsonify({"status": "success", "message": f"Successfully connected to {os.getenv('DB_NAME')} at {os.getenv('DB_HOST')}"})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)})

@app.route('/api/data')
def get_data():
    data = {"balance": 0, "positions": [], "market": [], "journals": []}
    try:
        conn = get_db_connection()
        cur = conn.cursor(cursor_factory=RealDictCursor)
        
        # Portfolio Health
        cur.execute("SELECT liquid_usd FROM account_balance WHERE account_id = 1;")
        balance_row = cur.fetchone()
        if balance_row: data["balance"] = float(balance_row['liquid_usd'])
        
        # Positions
        cur.execute("SELECT strategy_id, symbol, status, qty, entry_price, sl_price, tp_price FROM positions ORDER BY status ASC, strategy_id ASC;")
        data["positions"] = cur.fetchall()
        
        # Market Oracle
        cur.execute("SELECT symbol, price, sma, atr_pct, is_hunting, momentum_ignition FROM live_market_data;")
        data["market"] = cur.fetchall()
        
        # Bot Journals
        cur.execute("SELECT timestamp, strategy_id, log_level, message FROM bot_journals ORDER BY timestamp DESC LIMIT 15;")
        # Convert datetime to string for JSON serialization
        journals = []
        for row in cur.fetchall():
            row['timestamp'] = row['timestamp'].strftime("%H:%M:%S")
            journals.append(row)
        data["journals"] = journals
        
        cur.close()
        conn.close()
        return jsonify({"status": "success", "data": data})
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)})

# --- Frontend HTML/CSS/JS ---
HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <title>Executive Engine</title>
    <style>
        body { background-color: #121212; color: #e0e0e0; font-family: monospace; margin: 0; padding: 10px; height: 100vh; display: flex; flex-direction: column; box-sizing: border-box; overflow: hidden; }
        h2, h3 { margin: 5px 0; color: #4CAF50; }
        .header { display: flex; justify-content: space-between; align-items: center; border-bottom: 1px solid #333; padding-bottom: 10px; margin-bottom: 10px; }
        .controls button { background: #333; color: #fff; border: 1px solid #555; padding: 5px 15px; cursor: pointer; border-radius: 3px; font-family: monospace; }
        .controls button:hover { background: #444; }
        .grid { display: grid; grid-template-columns: 1fr 1fr; grid-template-rows: auto 1fr; gap: 10px; flex: 1; overflow: hidden; }
        .panel { background: #1e1e1e; border: 1px solid #333; border-radius: 5px; padding: 10px; display: flex; flex-direction: column; overflow: hidden; }
        .span-2 { grid-column: span 2; }
        .table-container { overflow-y: auto; flex: 1; }
        table { width: 100%; border-collapse: collapse; font-size: 0.9em; }
        th, td { text-align: left; padding: 4px 8px; border-bottom: 1px solid #333; }
        th { position: sticky; top: 0; background: #2c2c2c; color: #bbb; }
        .status-message { font-size: 0.9em; margin-top: 5px; }
        .success { color: #4CAF50; }
        .error { color: #f44336; }
    </style>
</head>
<body>
    <div class="header">
        <h2>🚀 Executive Engine</h2>
        <div class="controls">
            <span id="balance-display" style="font-size: 1.2em; font-weight: bold; margin-right: 20px;">Balance: $0.00</span>
            <button onclick="testConnection()">Test Connection</button>
            <button onclick="fetchData()">Manual Refresh</button>
            <div id="conn-status" class="status-message"></div>
        </div>
    </div>

    <div class="grid">
        <div class="panel">
            <h3>🌐 Market Oracle</h3>
            <div class="table-container">
                <table id="market-table">
                    <thead><tr><th>Symbol</th><th>Price</th><th>SMA</th><th>ATR%</th><th>Hunting</th></tr></thead>
                    <tbody></tbody>
                </table>
            </div>
        </div>

        <div class="panel">
            <h3>📊 Live Positions</h3>
            <div class="table-container">
                <table id="positions-table">
                    <thead><tr><th>Strategy</th><th>Symbol</th><th>Status</th><th>Qty</th><th>Entry</th><th>TP</th></tr></thead>
                    <tbody></tbody>
                </table>
            </div>
        </div>

        <div class="panel span-2" style="max-height: 250px;">
            <h3>📜 Live Journals</h3>
            <div class="table-container">
                <table id="journals-table">
                    <thead><tr><th>Time</th><th>Strategy</th><th>Level</th><th>Message</th></tr></thead>
                    <tbody></tbody>
                </table>
            </div>
        </div>
    </div>

    <script>
        function formatUSD(num) { return '$' + parseFloat(num).toFixed(2); }
        
        async function testConnection() {
            const statusDiv = document.getElementById('conn-status');
            statusDiv.innerHTML = '<span style="color: #aaa;">Testing...</span>';
            try {
                const res = await fetch('/api/test_connection');
                const json = await res.json();
                if (json.status === 'success') {
                    statusDiv.innerHTML = `<span class="success">✓ ${json.message}</span>`;
                } else {
                    statusDiv.innerHTML = `<span class="error">✗ ${json.message}</span>`;
                }
            } catch (e) {
                statusDiv.innerHTML = `<span class="error">✗ Network Error</span>`;
            }
            setTimeout(() => statusDiv.innerHTML = '', 5000);
        }

        async function fetchData() {
            try {
                const res = await fetch('/api/data');
                const json = await res.json();
                if (json.status !== 'success') {
                    console.error("Data error:", json.message);
                    return;
                }
                const data = json.data;

                // Update Balance
                document.getElementById('balance-display').innerText = 'Balance: ' + formatUSD(data.balance);

                // Update Market Table
                document.querySelector('#market-table tbody').innerHTML = data.market.map(row => 
                    `<tr><td>${row.symbol}</td><td>${row.price}</td><td>${row.sma}</td><td>${row.atr_pct}%</td>
                    <td style="color: ${row.is_hunting ? '#4CAF50' : '#bbb'}">${row.is_hunting}</td></tr>`
                ).join('');

                // Update Positions Table
                document.querySelector('#positions-table tbody').innerHTML = data.positions.map(row => 
                    `<tr><td>${row.strategy_id}</td><td>${row.symbol}</td>
                    <td style="color: ${row.status === 'OPEN' ? '#4CAF50' : '#bbb'}">${row.status}</td>
                    <td>${row.qty}</td><td>${row.entry_price}</td><td>${row.tp_price}</td></tr>`
                ).join('');

                // Update Journals Table
                document.querySelector('#journals-table tbody').innerHTML = data.journals.map(row => 
                    `<tr><td>${row.timestamp}</td><td>${row.strategy_id}</td>
                    <td style="color: ${row.log_level === 'WARNING' ? '#ff9800' : '#bbb'}">${row.log_level}</td>
                    <td>${row.message}</td></tr>`
                ).join('');

            } catch (e) {
                console.error("Failed to fetch data", e);
            }
        }

        // Auto-refresh every 5 seconds
        setInterval(fetchData, 5000);
        // Initial fetch
        fetchData();
    </script>
</body>
</html>
"""

@app.route('/')
def index():
    return render_template_string(HTML_TEMPLATE)

if __name__ == '__main__':
    # Run on all network interfaces on port 5000
    app.run(host='0.0.0.0', port=5000, debug=False)
