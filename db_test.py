import psycopg2
from decimal import Decimal

import os
from dotenv import load_dotenv

load_dotenv()

# Replace with your actual DB credentials
conn = psycopg2.connect(
    dbname=os.getenv('DB_NAME'),
    user=os.getenv('DB_USER'),
    password=os.getenv('DB_PASS'), 
    host='localhost' # Ensure this points to your Pi 5 IP
)
cur = conn.cursor()

try:
    print("Testing DB connection and column access...")
    
    # Try to update the SL/TP for a dummy row or a test symbol
    # Note: Using 'test_symbol' - replace with a real one if needed
    cur.execute("""
        UPDATE positions 
        SET sl_price = %s, tp_price = %s 
        WHERE symbol = 'BTC/USD' AND strategy_id = 'master';
    """, (Decimal('65000.00'), Decimal('80000.00')))
    
    conn.commit()
    print("Update successful!")

    # Verify the read
    cur.execute("SELECT symbol, sl_price, tp_price FROM positions WHERE symbol = 'BTC/USD' AND strategy_id = 'master';")
    row = cur.fetchone()
    print(f"Verified data: {row}")

except Exception as e:
    print(f"Error: {e}")
finally:
    cur.close()
    conn.close()
