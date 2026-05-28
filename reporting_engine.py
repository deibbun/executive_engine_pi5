import os
from dotenv import load_dotenv

load_dotenv()

import psycopg2

def get_dashboard_data():
    conn = psycopg2.connect(
        dbname=os.getenv('DB_NAME'), user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASS'), host=os.getenv('DB_HOST')
    )
    cur = conn.cursor()
    
    # Get open positions for all strategies
    cur.execute("""
        SELECT strategy_id, symbol, qty, entry_price, sl_price, tp_price 
        FROM positions WHERE status = 'OPEN';
    """)
    rows = cur.fetchall()
    
    print(f"{'STRATEGY':<12} | {'SYMBOL':<10} | {'SL':<10} | {'TP':<10}")
    print("-" * 50)
    for row in rows:
        print(f"{row[0]:<12} | {row[1]:<10} | {row[4]:<10.2f} | {row[5]:<10.2f}")

    # 1. Get Positions
    cur.execute("SELECT strategy_id, symbol, status, entry_price FROM positions;")
    positions = cur.fetchall()

    # 2. Get Signals (If you have a way to fetch them, otherwise, just report state)
    print(f"{'STRATEGY':<12} | {'SYMBOL':<10} | {'STATUS':<10} | {'entry':<10}")
    print("-" * 55)

    for row in positions:
        strategy, symbol, status, entry = row
        print(f"{strategy:<12} | {symbol:<10} | {status:<10} | {entry:<10.2f}")

    cur.close()
    conn.close()

if __name__ == "__main__":
    get_dashboard_data()
