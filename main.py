import os
from dotenv import load_dotenv

load_dotenv()

import time
import logging
import psycopg2
import argparse
from decimal import Decimal
from datetime import datetime

from state_reconciler import StateReconciler
from funding_manager import FundingManager
from market_scanner import MarketScanner
from execution_manager import ExecutionManager, calculate_tranche_orders, record_equity_snapshot

logging.info(f"DEBUG:  DB_HOST is currently set to :  {os.getenv('DB_HOST')}")

last_snapshot_hour = None
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')

def run_engine(strategy_id):
    global last_snapshot_hour
    logger = logging.getLogger(f"Engine.{strategy_id.upper()}")

    # 🛡️ STAGGER START: Give the Master bot time to fetch data before Pure bots read it
    if strategy_id != 'master':
        time.sleep(15)

    try:
        db_conn = psycopg2.connect(
            dbname=os.getenv('DB_NAME'), 
            user=os.getenv('DB_USER'), 
            password=os.getenv('DB_PASS'), 
            host=os.getenv('DB_HOST')
        )
    except Exception as e:
        logger.error(f"Failed to connect to database: {e}")
        return

    reconciler = StateReconciler()
    funding = FundingManager()
    scanner = MarketScanner(exchange_id='kraken', sma_period=20, strategy_id=strategy_id)
    executor = ExecutionManager(strategy_id=strategy_id)

    if strategy_id == 'btc_pure': target_symbols = ['BTC/USD']
    elif strategy_id == 'eth_pure': target_symbols = ['ETH/USD']
    elif strategy_id == 'sol_pure': target_symbols = ['SOL/USD']
    else: target_symbols = ['BTC/USD', 'ETH/USD', 'SOL/USD']

    logger.info(f"[{strategy_id.upper()}] Started. Monitoring: {target_symbols}")

    while True:
        try:
            total_balance = reconciler.get_total_balance()
            total_global_reserved = reconciler.get_all_global_reserved()
            current_time = datetime.now()

            logger.info("Retrieving live market signals...")
            active_signals = scanner.update_and_get_signals(target_symbols)

            if not active_signals:
                time.sleep(10)
                continue

            allocations = funding.allocate(total_balance, total_global_reserved, active_signals, strategy_id=strategy_id)
            strategy_pool = funding.get_strategy_pool(total_balance, total_global_reserved, strategy_id)

            logger.info(f"--- Cycle Update ---")
            logger.info(f"Isolated Strategy Pool: ${strategy_pool}")

            current_risk_pct = funding.calculate_drawdown_governor(db_conn, strategy_id=strategy_id, base_risk=0.02, floor_risk=0.005)
            logger.info(f"[RISK CONTROL] Active Sizing Profile: {current_risk_pct * 100:.2f}% risk per asset.")

            # PAIRS TRADING (Only Master)
            if strategy_id == 'master':
                leader = 'BTC/USD'
                for laggard in ['ETH/USD', 'SOL/USD']:
                    spread_data = scanner.calculate_pairs_spread(leader, laggard, lookback_hours=24)
                    if spread_data.get('status') == 'SUCCESS' and spread_data['spread'] >= 4.0:
                        logger.warning(f"🚨 [ARBITRAGE ALERT] 24H Gap is {spread_data['spread']}%! Forcing {laggard} into HUNTING mode.")
                        active_signals[laggard]['is_hunting'] = True
                allocations = funding.allocate(total_balance, total_global_reserved, active_signals, strategy_id=strategy_id)

            live_prices = {sym: data['price'] for sym, data in active_signals.items()}
            executor.enforce_time_stops(live_prices, max_hold_hours=72)

            # EXECUTION LOOP
            for symbol in target_symbols:
                if symbol not in active_signals: continue

                usd_allocation = allocations.get(symbol, Decimal('0'))
                is_holding = executor.is_already_holding(symbol)
                current_price = active_signals[symbol]['price']
                
                # Calculate ATR-based SL/TP
                atr_pct = float(active_signals[symbol].get('atr_pct', 2.0))
                sl_price = round(float(current_price) * (1 - (atr_pct * 2 / 100)), 8)
                tp_price = round(float(current_price) * (1 + (atr_pct * 4 / 100)), 8)

                # Insert this into your loop after price_signal = get_market_signal()
                logger.info(f"DEBUG CHECK: Current Price: {current_price} | TP Price: {tp_price}")

                # BUY LOGIC
                if active_signals[symbol]['is_hunting'] and not is_holding:
                    liquid_cash = float(strategy_pool)

                    if active_signals[symbol].get('momentum_ignition'):
                        logger.warning(f"🚨 [MOMENTUM IGNITION] Breakout on {symbol}! Executing market buy.")
                        target_usd = liquid_cash * current_risk_pct
                        qty = target_usd / float(current_price)

                        try:
                            cursor = db_conn.cursor()
                            cursor.execute("""
                                UPDATE positions
                                SET status = 'OPEN', qty = %s, entry_price = %s,
                                    initial_margin_usd = %s, last_updated = CURRENT_TIMESTAMP,
                                    sl_price = %s, tp_price = %s
                                WHERE symbol = %s AND strategy_id = %s;
                            """, (qty, current_price, target_usd, sl_price, tp_price, symbol, strategy_id))
                            
                            cursor.execute("UPDATE account_balance SET liquid_usd = liquid_usd - %s WHERE account_id = 1;", (target_usd,))
                            db_conn.commit()
                            executor.execute_paper_order(symbol, 'BUY', current_price, qty)
                        except Exception as e: 
                            db_conn.rollback()
                            logger.error(f"DB Update failed: {e}")
                        finally: cursor.close()

                    else:
                        vol_mult = float(active_signals[symbol]['vol_multiplier'])
                        order_plan = calculate_tranche_orders(symbol, liquid_cash, float(current_price), vol_mult, risk_pct=current_risk_pct)

                        if order_plan['status'] == 'APPROVED':
                            t1 = order_plan['orders'][0]
                            try:
                                cursor = db_conn.cursor()
                                cursor.execute("""
                                    UPDATE positions
                                    SET status = 'OPEN', qty = %s, entry_price = %s,
                                        initial_margin_usd = %s, last_updated = CURRENT_TIMESTAMP,
                                        sl_price = %s, tp_price = %s
                                    WHERE symbol = %s AND strategy_id = %s;
                                """, (t1['qty'], current_price, t1['usd_size'], sl_price, tp_price, symbol, strategy_id))

                                cursor.execute("UPDATE account_balance SET liquid_usd = liquid_usd - %s WHERE account_id = 1;", (t1['usd_size'],))
                                db_conn.commit()
                                executor.execute_paper_order(symbol, 'BUY', current_price, t1['qty'])
                            except Exception as e: 
                                db_conn.rollback()
                                logger.error(f"DB Update failed: {e}")
                            finally: cursor.close()

                # SELL LOGIC
                elif usd_allocation == 0 and is_holding:
                    hold_amount = executor.get_current_position_amount(symbol)
                    if hold_amount > 0:
                        total_value = float(hold_amount) * float(current_price)

                        try:
                            cursor = db_conn.cursor()
                            # 1. Reset position to WAITING
                            cursor.execute("""
                                UPDATE positions
                                SET status = 'WAITING', qty = 0, entry_price = 0, initial_margin_usd = 0, sl_price = 0, tp_price = 0
                                WHERE symbol = %s AND strategy_id = %s;
                            """, (symbol, strategy_id))
                            
                            # 2. Return funds to balance
                            cursor.execute("""
                                UPDATE account_balance 
                                SET liquid_usd = liquid_usd + %s 
                                WHERE account_id = 1;
                            """, (total_value,))
                            
                            db_conn.commit()
                            
                            # 3. Log the trade
                            executor.execute_paper_order(symbol, 'SELL', current_price, hold_amount)
                        except Exception as e:
                            db_conn.rollback()
                            logger.error(f"DB Update failed on SELL: {e}")
                        finally:
                            cursor.close()

            # Snapshot Logic
            if last_snapshot_hour != current_time.hour:
                live_prices = {sym: active_signals[sym]['price'] for sym in target_symbols if sym in active_signals}
                record_equity_snapshot(db_conn, float(strategy_pool), live_prices, strategy_id=strategy_id)
                last_snapshot_hour = current_time.hour

            time.sleep(60)

        except KeyboardInterrupt:
            logger.info("Engine shutting down gracefully...")
            db_conn.close()
            break
        except Exception as e:
            logger.error(f"Critical Engine Error: {e}")
            time.sleep(10)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Launch a specific Crypto Trading Strategy.")
    parser.add_argument('--strategy', type=str, required=True, choices=['master', 'btc_pure', 'eth_pure', 'sol_pure'])
    args = parser.parse_args()
    run_engine(args.strategy)
