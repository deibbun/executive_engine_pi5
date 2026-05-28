import os
from dotenv import load_dotenv

load_dotenv()

import streamlit as st
import psycopg2
import pandas as pd

# --- Page Config ---
st.set_page_config(page_title="Executive Engine Status", layout="wide")
st.title("🚀 Executive Engine Dashboard")

# --- Database Connection ---
@st.cache_resource
def init_connection():
    return psycopg2.connect(
        dbname=os.getenv('DB_NAME'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASS'),
        host=os.getenv('DB_HOST'),
        port=os.getenv('DB_PORT', '5432')
    )

conn = init_connection()

# --- Manual Refresh Button ---
if st.button("🔄 Refresh Data"):
    st.cache_data.clear()

# --- Helper function to run queries ---
@st.cache_data(ttl=5) # Automatically caches data for 5 seconds to prevent spamming your DB
def run_query(query):
    with conn.cursor() as cur:
        cur.execute(query)
        columns = [desc[0] for desc in cur.description]
        return pd.DataFrame(cur.fetchall(), columns=columns)

try:
    # --- 1. Top Level KPIs (Account Balance) ---
    st.subheader("💰 Portfolio Health")
    balance_df = run_query("SELECT liquid_usd FROM account_balance WHERE account_id = 1;")
    if not balance_df.empty:
        liquid_cash = float(balance_df.iloc[0]['liquid_usd'])
        st.metric(label="Liquid USD Available", value=f"${liquid_cash:,.2f}")
    
    st.divider()

    # --- 2. Live Positions Tracker ---
    st.subheader("📊 Live Positions")
    positions_df = run_query("""
        SELECT strategy_id, symbol, status, qty, entry_price, sl_price, tp_price, last_updated 
        FROM positions 
        ORDER BY status ASC, strategy_id ASC;
    """)
    
    # Use Streamlit's native dataframe viewer which allows sorting and scrolling
    st.dataframe(positions_df, use_container_width=True, hide_index=True)

    st.divider()

    # --- 3. Live Market Oracle (Master Bot Data) ---
    st.subheader("🌐 Market Oracle Data")
    market_df = run_query("""
        SELECT symbol, price, sma, atr_pct, is_hunting, momentum_ignition 
        FROM live_market_data;
    """)
    st.dataframe(market_df, use_container_width=True, hide_index=True)

    st.divider()

    # --- 4. Live Bot Journals ---
    st.subheader("📜 Bot Journals (Latest 20 Events)")
    # This assumes you added the bot_journals table we discussed!
    try:
        logs_df = run_query("""
            SELECT timestamp, strategy_id, log_level, message 
            FROM bot_journals 
            ORDER BY timestamp DESC 
            LIMIT 20;
        """)
        st.dataframe(logs_df, use_container_width=True, hide_index=True)
    except Exception:
        st.warning("⚠️ `bot_journals` table not found or empty. Ensure the PostgreSQL log handler is running in `main.py`.")

except Exception as e:
    st.error(f"Failed to fetch data from PostgreSQL: {e}")
