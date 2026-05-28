import os
from dotenv import load_dotenv

load_dotenv()

import ccxt
import pandas as pd
import psycopg2
from psycopg2.extras import RealDictCursor
from decimal import Decimal
import logging

DB_CONFIG = {
    'dbname': os.getenv('DB_NAME'),
    'user': os.getenv('DB_USER'),
    'password': os.getenv('DB_PASS'),
    'host': os.getenv('DB_HOST'),
    'port': os.getenv('DB_PORT')
}

class MarketScanner:
    def __init__(self, exchange_id='kraken', sma_period=20, strategy_id='master'):
        self.strategy_id = strategy_id
        self.sma_period = sma_period
        self.logger = logging.getLogger(f"ExecutiveEngine.Scanner.{self.strategy_id.upper()}")
        
        # Only initialize the Kraken connection if this is the Master bot
        if self.strategy_id == 'master':
            exchange_class = getattr(ccxt, exchange_id)
            self.exchange = exchange_class({'enableRateLimit': True})

    def update_and_get_signals(self, symbols):
        """
        Master Bot: Fetches from Kraken & writes to DB.
        Pure Bots: Reads from DB.
        """
        # If this is a pure bot, skip Kraken and just read the database
        if self.strategy_id != 'master':
            return self.read_signals_from_db(symbols)

        # -------------------------------------------------------------
        # MASTER BOT LOGIC: Fetch from Kraken and update the Oracle DB
        # -------------------------------------------------------------
        signals = {}
        conn = None
        try:
            conn = psycopg2.connect(**DB_CONFIG)
            cursor = conn.cursor()

            for symbol in symbols:
                try:
                    limit = self.sma_period + 14 
                    ohlcv = self.exchange.fetch_ohlcv(symbol, timeframe='1h', limit=limit)
                    
                    if not ohlcv:
                        self.logger.warning(f"No data returned for {symbol}")
                        continue

                    df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
                    
                    df['sma'] = df['close'].rolling(window=self.sma_period).mean()
                    df['prev_close'] = df['close'].shift(1)
                    df['tr1'] = df['high'] - df['low']
                    df['tr2'] = (df['high'] - df['prev_close']).abs()
                    df['tr3'] = (df['low'] - df['prev_close']).abs()
                    df['tr'] = df[['tr1', 'tr2', 'tr3']].max(axis=1)
                    df['atr'] = df['tr'].rolling(window=14).mean()
                    
                    latest = df.iloc[-1]
                    current_price = Decimal(str(latest['close']))
                    current_sma = Decimal(str(latest['sma']))
                    current_atr = Decimal(str(latest['atr']))
                    
                    atr_pct = (current_atr / current_price) * 100
                    vol_multiplier = max(Decimal("1.0"), atr_pct)
                    
                    rolling_24h_high = df['high'].iloc[-25:-1].max()
                    avg_24h_volume = df['volume'].iloc[-25:-1].mean()
                    
                    volume_spike = latest['volume'] > (avg_24h_volume * 2.5)
                    is_breaking_out = float(current_price) > rolling_24h_high
                    momentum_ignition = is_breaking_out and volume_spike
                    
                    is_hunting = (current_price > current_sma) and (atr_pct > Decimal("0.5"))
                    
                    # WRITE TO THE ORACLE DATABASE
                    cursor.execute("""
                        UPDATE live_market_data 
                        SET price = %s, sma = %s, atr_pct = %s, vol_multiplier = %s, 
                            is_hunting = %s, momentum_ignition = %s, last_updated = CURRENT_TIMESTAMP
                        WHERE symbol = %s;
                    """, (current_price, current_sma, atr_pct, vol_multiplier, is_hunting, momentum_ignition, symbol))
                    
                    signals[symbol] = {
                        'price': current_price.quantize(Decimal("0.01")),
                        'sma': current_sma.quantize(Decimal("0.01")),
                        'atr_pct': atr_pct.quantize(Decimal("0.01")),
                        'vol_multiplier': vol_multiplier.quantize(Decimal("0.01")),
                        'is_hunting': is_hunting,
                        'momentum_ignition': momentum_ignition
                    }
                except Exception as e:
                    self.logger.error(f"Error scanning {symbol}: {e}")
                    
            conn.commit()
        except Exception as e:
            self.logger.error(f"Database error writing signals: {e}")
        finally:
            if conn: conn.close()
            
        return signals

    def read_signals_from_db(self, symbols):
        """Pure Bot Logic: Read the master's data from PostgreSQL."""
        signals = {}
        conn = None
        try:
            conn = psycopg2.connect(**DB_CONFIG)
            cursor = conn.cursor(cursor_factory=RealDictCursor)
            
            for symbol in symbols:
                cursor.execute("SELECT * FROM live_market_data WHERE symbol = %s;", (symbol,))
                row = cursor.fetchone()
                
                if row:
                    signals[symbol] = {
                        'price': Decimal(str(row['price'])),
                        'sma': Decimal(str(row['sma'])),
                        'atr_pct': Decimal(str(row['atr_pct'])),
                        'vol_multiplier': Decimal(str(row['vol_multiplier'])),
                        'is_hunting': row['is_hunting'],
                        'momentum_ignition': row['momentum_ignition']
                    }
                else:
                    self.logger.warning(f"No database signal found for {symbol}")
                    
        except Exception as e:
            self.logger.error(f"Error reading DB signals: {e}")
        finally:
            if conn: conn.close()
            
        return signals
        
    def calculate_pairs_spread(self, leader_symbol='BTC/USD', laggard_symbol='SOL/USD', lookback_hours=24) -> dict:
        """Master Bot Only: Checks spread for arbitrage opportunities."""
        if self.strategy_id != 'master':
            return {"status": "ERROR"}
            
        try:
            leader_ohlcv = self.exchange.fetch_ohlcv(leader_symbol, timeframe='1h', limit=lookback_hours)
            laggard_ohlcv = self.exchange.fetch_ohlcv(laggard_symbol, timeframe='1h', limit=lookback_hours)
            
            if not leader_ohlcv or not laggard_ohlcv: return {"status": "ERROR"}

            leader_pct_change = ((float(leader_ohlcv[-1][4]) - float(leader_ohlcv[0][1])) / float(leader_ohlcv[0][1])) * 100
            laggard_pct_change = ((float(laggard_ohlcv[-1][4]) - float(laggard_ohlcv[0][1])) / float(laggard_ohlcv[0][1])) * 100

            return {
                "status": "SUCCESS",
                "spread": round(leader_pct_change - laggard_pct_change, 2)
            }
        except Exception as e:
            return {"status": "ERROR"}
