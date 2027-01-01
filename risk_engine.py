"""RISK 13 INTRADAY RISK ENGINE FOR METATRADER 5 RUNNING ON MACOS AND WINDOWS"""
# https://github.com/street13capital/risk13/blob/master/LICENSE
# MIT License, Copyright 2026 苏昭鸣

import platform
import os
import csv
import math
from datetime import datetime, timezone, timedelta
from decimal import Decimal
from indicators import FastEMAEngine
import time
import sys
import subprocess
import pandas as pd
import numpy as np
import urllib.request
from threading import Thread

# check for -update command line argument to download latest version
risk_engine_latest_version_url = \
    'https://raw.githubusercontent.com/street13capital/risk13/master/risk_engine.py'
if len(sys.argv) > 1 and sys.argv[1] == '-update':
    if urllib.request.urlretrieve(risk_engine_latest_version_url, 'risk_engine.py'):
        print('Latest version of risk engine downloaded')
    else:
        print('Issue encountered downloading risk engine')
    quit()

# use correct MT5 package for OS
if platform.system() == 'Darwin':
    import mt5_mac as mt5
    import keyring
    import select
    import termios
    import atexit
    import tty
elif platform.system() == 'Windows':
    import MetaTrader5 as mt5
    import msvcrt
else:
    print('Unknown OS detected - ' + platform.system())
    quit()

# parameters for intraday risk engine

# light trading option to trade 1/2 size
# for testing and developing of engine
# micro trading will override this
# since it is at 1/10 trade size
# auto dynamic light trading setting
# will also override this because it
# will control this setting dynamically
# depending on winning or losing trade
light_trading_enabled = False

# micro trading option to trade 1/10 size
# for testing and development of engine
micro_trading_enabled = False

# time-based daily risk allocation
# trading window in UTC 24h format
# split risk to different sessions
distributed_daily_risk = True
trading_start_utc_time = '0000'
trading_end_utc_time = '2000'
total_trading_sessions = 4

# URL to read instruction and control auto-trading remotely
# can be any public website URL, in this case use GitHub gist
# this allows risk engine to be run and controlled remotely
# provide instruction RUN = run, PAUSE = pause (no STOP)
# set this flag to enable or disable remote control
# disable by default to avoid small overhead (non-blocking)
# at each period interval to read from GitHub website
enable_remote_instruction = False

# set this URL to a webpage you control and can edit
# for example a GitHub gist using this URL format
remote_instruction_url = \
'https://gist.githubusercontent.com/kensoh/efe3bbebdc16b2488d2d33de352426a9/raw'
# below for internal use, don't touch
remote_enable_auto_trading = True

# reduce terminal size to fit output
resize_terminal_window = True

# show debug info for algo trading
show_auto_trade_debug_info = True

# enable entry detection and execution
enable_auto_trade_entry_testing = True
enable_auto_trade_place_trades = True

# whether to log auto entry signals
log_auto_trade_signals = True

# automated dynamic light trading option
# wins and losses tend to cluster vs silos
# depending on prevailing market conditions
auto_dynamic_light_trading = True
if auto_dynamic_light_trading:
    # override both to False if option is on
    # because trade sizing will be automated
    light_trading_enabled = False
    micro_trading_enabled = False

# conservative trading mode if total consecutive
# losses reached specific threshold to minimise
# more losses during a sustained losing streak
# this would mean even smaller sizes than the
# light trading mode which is activated first
# specifically 1/2 of 1/2 so it's at 25% size
# this setting does not make light trading
# mandatory so it can be used separately
auto_conservative_trading_enabled = True
auto_conservative_threshold = 4

# setting to revert from 1/4 to 1/2 or to 1x directly
# False will revert directly on a single win
# True will need 2 wins to return to 1x
# reference threshold is 6 losses, defined by
# variable auto_conservative_snooze_threshold
# ie 6 straight losses or more revert over 2 wins
# to avoid reverting to 1x on a false positive
revert_size_over_two_steps = True

# another pair of parameters to snooze trading
# after hitting certain number of straight losses
# to mitigate further drawdown in adversarial regime
auto_conservative_snooze_enabled = True
auto_conservative_snooze_threshold = 6
# this setting overrides to enable conservative trading
# because that tracks the counter for number of losses
if auto_conservative_snooze_enabled:
    auto_conservative_trading_enabled = True

# explosive mode to handle extreme volatility
# overrides exit strategy with breaking 13ema
# and snoozing for a long period after exit
# to let the market digest the huge move
# and avoid whispaws in the interim
auto_handling_explosive_mode = True
# protective 12h delay after exit
# to let market digest large move
# 12h is based on 5-min timeframe
# if 30-min timeframe will be 24h
# for 1-min timeframe will be 6h
# variable adjusted at later section
explosive_mode_snooze_delay = 86400

# including heuristics to flip strategy
# when there are consecutive trade losses
# defined by heuristics lookback number
# these are for ema_rejection_setup()
auto_trade_heuristics_switch = True
auto_trade_heuristics_lookback = 1

# flag to track if reverse trade signal
# default True as market is mostly ranging
# variable is defined at later section
# after watchlist_symbols is defined
# auto_trade_reverse_signals

# snooze on consecutive threshold losses
# because market is just taking money away
# from the trade strateg(ies) at the moment
auto_trade_snooze_enabled = True
auto_trade_snooze_threshold = 3
# variable is defined at later section
# after watchlist_symbols is defined
# auto_trade_snooze_seed_delay

# aggressive mode for ema_breakout_setup()
# by ignoring the impact of larger 78ema
# this catches sharp reversals across it
# where it's not yet aligned to other emas
aggressive_expanding_universe = True

# setting to allow open and close of the
# same candle as a change in price zone
# instead of just previous candle close
# and current candle close as the signal
# apply it only to 3ema at the moment to
# avoid false positive in larger periods
flexible_price_zone_change = True

# filtering for sma_reversion_setup()
# and possibly ema_breakout_setup()
# if there is a loss skip the next trade
# chance of failure may be higher than baseline
# both setups sharp moves attract same traders
breakout_loss_cooldown_enabled = True
# another variable to store reversing
# of signal for ema_breakout_setup()
# defined later in the code
# breakout_reverse_signals

# threshold to trigger momentum setup signal
momentum_setup_candles_threshold = 10
# another threshold on price not touching ema
momentum_ema_candles_threshold = 6

# max period for major continuation signal
# after the initial rejection candle pair
# set to 4 for max twice whipsaw trades
major_continuation_max_period = 4
# for this setup, exit either at breakeven
# or at cut loss or at a multiple reward
major_continuation_r_multiple = 5.0

# set some min acct amount for auto trade
# in case infinte loop denial of service
# when sending failed orders repeatedly
account_autotrade_minimum_balance = 25

# need below override to run auto-trading code block and
# enable distributed daily risk to avoid deep drawdown
if enable_auto_trade_place_trades:
    enable_auto_trade_entry_testing = True
    distributed_daily_risk = True

# parameter to check at each timeframe candle
# eg 1-min, not every sub-second loop
last_entry_checked_bucket = -1

# enable keys to long, short, close trades
# b = buy (long), n = close, m = sell (short)
# x = emergency flatten and close all positions
# h = unwind least profitable position of stack
# (useful for exit when adding to winning trades)
# j = reverse trade direction with risk sizing
# ,./ = set cut loss to 25% 50% 100% trade risk
# k = toggle profit and protective stops on/off
# edit watchlist_symbols and selected_trade_symbol
# in the later section below to set what to trade
enable_keys_to_trade = True

# trading capital outside brokerage account
# modify risk_engine.txt last field directly
# below is just to initialise the variable
# to create the initial risk_engine.txt file
capital_park_in_bank = 0

# enable block against countertrend trades
block_countertrend_trades = True

# disable adding of trades to limit risk
disable_adding_trades = True

# cut at fraction of trade risk instead
# as price hit -0.382R before +0.382R
# so it might mean the bias is wrong
# normally this exits prematurely,
# so it's not a good idea to enable
enable_tight_cut_loss = False
if enable_tight_cut_loss:
    cut_loss_multiplier = 0.382
else: 
    cut_loss_multiplier = 1.0

# setting to automatically adjust
# trade size and stop loss base on
# the current market volatility
# trade, daily, weekly risks same
auto_adjust_volatility = True
# explosive mode overrides this
if auto_handling_explosive_mode:
    auto_adjust_volatility = True

# range multiplier optional setting
# for heightened or tightened range
# in various markets across symbols
volatile_markets = False
very_quiet_markets = False
volatile_range_multiplier = 1.8
normal_range_multiplier = 1.0
quiet_range_multiplier = 0.8
if volatile_markets:
    trade_range_multiplier = volatile_range_multiplier
elif very_quiet_markets:
    trade_range_multiplier = quiet_range_multiplier
else:
    trade_range_multiplier = normal_range_multiplier

# risk limits to flatten positions
# that's the core of the risk engine
trade_risk_percentage = 0.010
daily_risk_percentage = 0.080
weekly_risk_percentage = 0.24
if micro_trading_enabled:
    trade_risk_percentage /= 10
    daily_risk_percentage /= 10
    weekly_risk_percentage /= 10
elif light_trading_enabled:
    trade_risk_percentage /= 2
    daily_risk_percentage /= 2
    weekly_risk_percentage /= 2

# show trade size factoring risk limit
display_trade_size = True

# show maximum balance for today
# show current account balance
# show current account equity
display_max_balance = True
display_balance = True
display_equity = False

# show current symbol trend bias
# based on EMAs on 5-min chart
# the default selected timeframe
display_trend_bias = True
trend_bias_timeframes = [('1-min', mt5.TIMEFRAME_M1, 60),
                         ('5-min', mt5.TIMEFRAME_M5, 300),
                         ('30-min', mt5.TIMEFRAME_M30, 1800)]

# set selected timeframe from above list
# 0 is the first one, 1 is the second one etc.
# stop loss points generally defined for 30-min
# which will be halved for 5-min timeframe,
# and one-quartered for 1-min timeframe.
# at the moment not providing option to
# switch timeframe while running to avoid
# changing trading plan because of market.
selected_trade_timeframe = 1

# multiplier to adjust stops and trade risk
one_minute_tf_multiplier = 0.25
five_minute_tf_multiplier = 0.50
thirty_minute_tf_multiplier = 1.00
if selected_trade_timeframe == 0:
    timeframe_multiplier = one_minute_tf_multiplier
elif selected_trade_timeframe == 1:
    timeframe_multiplier = five_minute_tf_multiplier
elif selected_trade_timeframe == 2:
    timeframe_multiplier = thirty_minute_tf_multiplier

trade_risk_percentage *= timeframe_multiplier
explosive_mode_snooze_delay *= timeframe_multiplier

# define symbols with their parameters
# - lot size ratio relative to capital
# - point for stop loss at trade risk
# - points are adjusted for timeframe
# - for eg below is 45, 250, 125 points
# - pip for forex pairs, points for others
# - points baselined for 30-min timeframe
watchlist_symbols = [('EURUSD', 0.000222 / trade_range_multiplier, 
                                4.5 * timeframe_multiplier * trade_range_multiplier),
                     ('BTCUSD', 0.000040 / trade_range_multiplier,
                                250 * timeframe_multiplier * trade_range_multiplier),
                     ('USTEC',  0.000080 / trade_range_multiplier,
                                125 * timeframe_multiplier * trade_range_multiplier),
                     ('XAUUSD', 0.0000125 / trade_range_multiplier,
                                8.0 * timeframe_multiplier * trade_range_multiplier)]

# set selected symbol from above watchlist
# 0 is the first one, 1 is second one etc
selected_trade_symbol = 1

# define baseline watchlist for volatility handling
watchlist_symbols_baseline = []
for symbol in watchlist_symbols:
    watchlist_symbols_baseline.append((symbol[0], symbol[1] * trade_range_multiplier, \
                                       symbol[2] / timeframe_multiplier / trade_range_multiplier))

# load selected trade symbol parameters
default_trade_symbol = watchlist_symbols[selected_trade_symbol][0]
trade_size_constant = watchlist_symbols[selected_trade_symbol][1]
default_stop_loss_pips = watchlist_symbols[selected_trade_symbol][2]
if micro_trading_enabled:
    trade_size_constant /= 10
elif light_trading_enabled:
    trade_size_constant /= 2

# define list to track peak profits for symbols
trade_peak_profit = [0] * len(watchlist_symbols)

# define lists to track trades P&L for symbols
# for heuristics purpose of automated entries
# and other operational metrics and counters
trade_position_open = [False] * len(watchlist_symbols)
account_balance_history = [[] for _ in range(len(watchlist_symbols))]
symbol_snooze_time = [0] * len(watchlist_symbols)
breakout_pre_trade_balance = [0] * len(watchlist_symbols)
have_breakout_loss_recently = [False] * len(watchlist_symbols)
breakout_reverse_signals = [False] * len(watchlist_symbols)
symbol_consecutive_losses = [0] * len(watchlist_symbols)
auto_trade_reverse_signals = [True] * len(watchlist_symbols)
auto_trade_snooze_seed_delay = [4800 * timeframe_multiplier] * len(watchlist_symbols)
symbol_total_consecutive_losses = [0] * len(watchlist_symbols)
symbol_in_explosive_mode = [False] * len(watchlist_symbols)
symbol_in_explosive_direction = ['NULL'] * len(watchlist_symbols)
symbol_in_explosive_snooze_time = [0] * len(watchlist_symbols)
symbol_major_rejection_direction = [0] * len(watchlist_symbols)
symbol_profit_taking_multiple = [0] * len(watchlist_symbols)

# define major forex pairs for detection and stop loss calculation
FOREX_PAIRS = ['EURUSD', 'USDJPY', 'GBPUSD', 'USDCHF', 'AUDUSD', 'USDCAD', 'NZDUSD']  

# various stops to limit loss and protect profit

# for eg if price moved +0.382R and goes back,
# exit breakeven to avoid cut at normal cutloss.
# it could be price moved but not working out
# so the entry signal might be invalidated.
# breakeven cutout below breakeven to give
# some buffer instead of premature exit
breakeven_stop = True
breakeven_setting = 0.382
breakeven_cutout = -0.382

# profit stops at pre-defined thresholds.
# rationale is if price moved by an amount
# but retraces back instead of continuing,
# it suggests the trend isn't that strong
# to switch to the trailing stop approach.
# the percentage is at how much of target
# after hitting it and easing back down
# before locking profits closing trade
# if 1.0 too easily triggered with 1 tick.
# disable by default because this easily
# exits too early and prevent larger gains
profit_stop = False
profit_stop_percentage = 0.618
profit_setting = [0.618, 0.786]

# if price moved +1.0R, exit positions when
# price retraces 0.39R from the peak profit.
# similarly for +2.0R, +4.0R to lock profits,
# trailing even tighter with 0.26R and 0.13R.
# newly added +0.618R with 1.0R trailing stop
# to cover gap between +0.382R BE stop to +1.0R
protective_stop = True
protective_setting = [(0.618, 1.00),
                      (1.000, 0.39),
                      (2.000, 0.26),
                      (4.000, 0.13)]

# swing (or gangster) trading mode where no stops
# no limits are imposed other than weekly risk limit
# the rogue trader has to do everything else manually
# - cut loss at very small risk doesn't make sense
# - not being able to add doesn't make any sense
# - limited by daily risk limit doesn't make sense
# - various trailing stops don't make any sense
# - desired setup is being able to hold overnight
# - and concentrate weekly risk on taking entries
# - weekly risk limit still applies and imposed
swing_trading_mode = False

# set of overrides for swing trading mode
if swing_trading_mode:
    # cannot send order from risk engine
    # sizes need to be decided manually
    # stop loss and trailing stops too
    # symbols might not be in watchlist
    enable_keys_to_trade = False
    display_trade_size = False

    # don't block multiple trade entries
    # this flag is irrelevant but setting
    # here in case lead to bug in future
    disable_adding_trades = False

    # set trade risk & daily risk to weekly risk %
    # this way, only weekly risk limit is imposed
    trade_risk_percentage = weekly_risk_percentage
    daily_risk_percentage = weekly_risk_percentage
    distributed_daily_risk = False

    # this is needed or trade could be cut at a
    # fraction of the expanded weekly risk limit
    enable_tight_cut_loss = False
    cut_loss_multiplier = 1.0

    # no automated trailing stops, set them manually
    breakeven_stop = False
    profit_stop = False
    protective_stop = False

    # disable automated trading entries obviously
    enable_auto_trade_entry_testing = False
    enable_auto_trade_place_trades = False
    auto_trade_heuristics_switch = False
    auto_trade_snooze_enabled = False
    auto_trade_reverse_signals = [False] * len(watchlist_symbols)
    aggressive_expanding_universe = False
    breakout_loss_cooldown_enabled = False
    breakout_reverse_signals = [False] * len(watchlist_symbols)

# how often to check account status
# and floating p&l plus positions
polling_period_in_sec = 0.050

# data file to store capital peaks
risk_data_file = 'risk_engine.txt'

# data file to store market state
market_state_file = 'market_state.txt'

# log intraday equity for viewing
log_intraday_equity = False

# show equity curve on startup
display_equity_curve = False

# obviously need to log to display
if display_equity_curve:
    log_intraday_equity = True

# initialise remaining variables
daily_peak_balance = None
weekly_peak_balance = None
last_printout_time = 0
force_subloop_refresh = False
force_refresh_msg = ''
signal_to_execute = ''

def flatten_all_positions(symbol=None):
    # uncomment return for development during trading
    # so that engine will not wrongly close positions
    # print('[FLATTENING POSITIONS]')
    # return

    if symbol == None:
        # explicit call for metatrader5 package
        # because sending None return no result
        positions = mt5.positions_get()
    else:
        positions = mt5.positions_get(symbol=symbol)
    if positions is None or len(positions) == 0:
        return

    for pos in positions:
        if pos.type == mt5.POSITION_TYPE_BUY:
            trade_type = mt5.ORDER_TYPE_SELL
            price = mt5.symbol_info_tick(pos.symbol).bid
        else:
            trade_type = mt5.ORDER_TYPE_BUY
            price = mt5.symbol_info_tick(pos.symbol).ask

        close_payload = {
            'action': mt5.TRADE_ACTION_DEAL,
            'symbol': pos.symbol,
            'volume': pos.volume,
            'type': trade_type,
            'position': pos.ticket,
            'price': price,
            'deviation': 30,
            'magic': 999999,
            'type_time': mt5.ORDER_TIME_GTC,
            'type_filling': mt5.ORDER_FILLING_IOC,
        }
        result = mt5.order_send(close_payload)

def open_new_trade(symbol, direction, lot_size, comment='', sl_pips=None, tp_pips=None):
    symbol_info = mt5.symbol_info(symbol)
    if not symbol_info:
        return None

    # safeguard in case not in watchlist
    # and API call return execution error
    if not symbol_info.visible:
        mt5.symbol_select(symbol, True)

    # confirm there is price quotation
    tick = mt5.symbol_info_tick(symbol)
    if not tick:
        return None

    # prepare parameters for API request
    # assume major forex pairs with USD
    # pip calculation vs cent for others
    # can add on here for minors later
    if symbol in FOREX_PAIRS:
        pip = symbol_info.point * 10
    else:
        pip = symbol_info.point * 100
    decimal_digits = symbol_info.digits
    is_buy = direction.upper() == 'BUY'
    price = tick.ask if is_buy else tick.bid
    trade_type = mt5.ORDER_TYPE_BUY if is_buy else mt5.ORDER_TYPE_SELL
    sl = round(price + (-1 if is_buy else 1) * sl_pips * pip, decimal_digits) if sl_pips else 0.0
    tp = round(price + (1 if is_buy else -1) * tp_pips * pip, decimal_digits) if tp_pips else 0.0

    deal_request = {
        'action': mt5.TRADE_ACTION_DEAL,
        'symbol': symbol,
        'volume': float(lot_size),
        'type': trade_type,
        'price': price,
        'sl': sl,
        'tp': tp,
        'deviation': 10,
        'magic': 999999,
        'comment': comment,
        'type_time': mt5.ORDER_TIME_GTC,
        'type_filling': mt5.ORDER_FILLING_IOC,
    }
    result = mt5.order_send(deal_request)

def get_current_trend(symbol):
    tick = mt5.symbol_info_tick(symbol)
    ema_data = current_emas_for_symbols[symbol]

    if (tick.bid > ema_data['ema44'] > ema_data['ema78']) and (ema_data['slope78'] > 0):
        symbol_trend_bias = 'BULLISH'
    elif (tick.bid < ema_data['ema78'] < ema_data['ema44']) and (ema_data['slope78'] < 0):
        symbol_trend_bias = 'BEARISH'

    elif (tick.bid < ema_data['ema44'] < ema_data['ema78']) and (ema_data['slope78'] < 0):
        symbol_trend_bias = 'BEARISH'
    elif (tick.bid > ema_data['ema78'] > ema_data['ema44']) and (ema_data['slope78'] > 0):
        symbol_trend_bias = 'BULLISH'

    elif ema_data['ema78'] < tick.bid < ema_data['ema44']:
        symbol_trend_bias = 'CHOPPY'
    elif ema_data['ema78'] > tick.bid > ema_data['ema44']:
        symbol_trend_bias = 'CHOPPY'

    else:
        symbol_trend_bias = 'UNKNOWN'
    return symbol_trend_bias

def price_zone_change(symbol, boundary, direction, latest_candles):
    ema_data = current_emas_for_symbols[symbol]

    # use [4] instead of .close because of data structure differences
    # between mt5 package for macOS (3rd-party) and Windows (official)
    # on macOS it is referenced with .close while Windows is ['close']
    # if don't use [4] will need to waste compute to normalise data
    # the key fields are 0 time, 1 open, 2 high, 3 low, 4 close
    # additional fields are 5 tick volume, 6 spread
 
    if direction == 'ABOVE':
        if latest_candles[0][4] < previous_emas_for_symbols[symbol][boundary] \
        and latest_candles[1][4] > ema_data[boundary]:
            return True
        elif flexible_price_zone_change and boundary == 'ema3' \
        and latest_candles[1][1] < ema_data[boundary] \
        and latest_candles[1][4] > ema_data[boundary]:
            return True
        else:
            return False

    elif direction == 'BELOW':
        if latest_candles[0][4] > previous_emas_for_symbols[symbol][boundary] \
        and latest_candles[1][4] < ema_data[boundary]:
            return True
        elif flexible_price_zone_change and boundary == 'ema3' \
        and latest_candles[1][1] > ema_data[boundary] \
        and latest_candles[1][4] < ema_data[boundary]:
            return True
        else:
            return False

    else:
        return False

def ema_rejection_setup(symbol):
    # - sea land sky setup
    # - leaving sky zone
    # - leaving land zone
    # - entering sea zone
    # - direction of sea

    current_trend_bias = get_current_trend(symbol)

    global latest_candles

    if price_zone_change(symbol, 'ema13', 'ABOVE', latest_candles) \
    and (current_trend_bias == 'BULLISH'):
        ema_rejection_setup_signal = 'BUY'
    elif price_zone_change(symbol, 'ema44', 'ABOVE', latest_candles) \
    and (current_trend_bias == 'BULLISH'):
        ema_rejection_setup_signal = 'BUY'
    elif price_zone_change(symbol, 'ema78', 'ABOVE', latest_candles) \
    and (current_trend_bias == 'BULLISH'):
        ema_rejection_setup_signal = 'BUY'

    elif price_zone_change(symbol, 'ema13', 'BELOW', latest_candles) \
    and (current_trend_bias == 'BEARISH'):
        ema_rejection_setup_signal = 'SELL'
    elif price_zone_change(symbol, 'ema44', 'BELOW', latest_candles) \
    and (current_trend_bias == 'BEARISH'):
        ema_rejection_setup_signal = 'SELL'
    elif price_zone_change(symbol, 'ema78', 'BELOW', latest_candles) \
    and (current_trend_bias == 'BEARISH'):
        ema_rejection_setup_signal = 'SELL'
    else:
        return 'WAIT'

    # return back the BUY or SELL signal only if not in snooze period 
    if (time.monotonic() > symbol_snooze_time[selected_trade_symbol]):
        return ema_rejection_setup_signal
    else:
        return 'WAIT'

def check_diverging_emas(current_emas, previous_emas):
    if aggressive_expanding_universe:
        return (abs(current_emas['ema13'] - current_emas['ema44']) > \
                abs(previous_emas['ema13'] - previous_emas['ema44']))
    else:
        return (abs(current_emas['ema13'] - current_emas['ema44']) > \
                abs(previous_emas['ema13'] - previous_emas['ema44'])) and \
               (abs(current_emas['ema44'] - current_emas['ema78']) > \
                abs(previous_emas['ema44'] - previous_emas['ema78']))

def check_converging_emas(current_emas, previous_emas):
    if aggressive_expanding_universe:
        return (abs(current_emas['ema13'] - current_emas['ema44']) < \
                abs(previous_emas['ema13'] - previous_emas['ema44']))
    else:
        return (abs(current_emas['ema13'] - current_emas['ema44']) < \
                abs(previous_emas['ema13'] - previous_emas['ema44'])) and \
               (abs(current_emas['ema44'] - current_emas['ema78']) < \
                abs(previous_emas['ema44'] - previous_emas['ema78'])) 

def ema_breakout_setup(symbol):
    # - expanding universe setup
    # - overshooting boundary
    # - stars are lined up

    global have_breakout_loss_recently
    ema_data = current_emas_for_symbols[symbol]
    emas_are_diverging = check_diverging_emas(ema_data, previous_emas_for_symbols[symbol]) 

    global latest_candles

    close_above_78ema = (latest_candles[1][4] > ema_data['ema78'])
    close_below_78ema = (latest_candles[1][4] < ema_data['ema78'])

    if aggressive_expanding_universe:
        established_uptrend = ema_data['ema3'] > ema_data['ema13'] > ema_data['ema44']
        established_downtrend = ema_data['ema3'] < ema_data['ema13'] < ema_data['ema44']
    else:
        established_uptrend = ema_data['ema3'] > ema_data['ema13'] > \
                              ema_data['ema44'] > ema_data['ema78']
        established_downtrend = ema_data['ema3'] < ema_data['ema13'] < \
                                ema_data['ema44'] < ema_data['ema78']

    # have to do the breakout loss cool down logic here so that
    # the ema rejection setup will be checked in the main loop
    # even if the trade signal is ignored at ema breakout setup

    if price_zone_change(symbol, 'ema3', 'ABOVE', latest_candles) \
    and established_uptrend and emas_are_diverging and close_above_78ema:
        if breakout_loss_cooldown_enabled and \
        have_breakout_loss_recently[selected_trade_symbol]:
            have_breakout_loss_recently[selected_trade_symbol] = False
            return 'WAIT'
        else:
            return 'BUY'

    elif price_zone_change(symbol, 'ema3', 'BELOW', latest_candles) \
    and established_downtrend and emas_are_diverging and close_below_78ema:
        if breakout_loss_cooldown_enabled and \
        have_breakout_loss_recently[selected_trade_symbol]:
            have_breakout_loss_recently[selected_trade_symbol] = False
            return 'WAIT'
        else:
            return 'SELL'

    else:
        return 'WAIT'

def candle_touched_level(candle_open, candle_high, candle_low, candle_close, price_level):
    if candle_low <= price_level <= candle_high:
        return True
    else:
        return False

def momentum_count(symbol):
    # - missing gravity setup
    # - pass escape velocity
    # - entering into space

    global latest_candles

    # initialise to 0 on first run for the symbol
    global total_continuous_candles
    if symbol not in total_continuous_candles:
        total_continuous_candles[symbol] = 0

    # first handle the case of fresh count
    if total_continuous_candles[symbol] == 0:
        if latest_candles[1][4] > latest_candles[0][4]:
            total_continuous_candles[symbol] = 1
        elif latest_candles[1][4] < latest_candles[0][4]:
            total_continuous_candles[symbol] = -1

    # then handle the uptrending scenario
    elif total_continuous_candles[symbol] > 0:
        if latest_candles[1][4] >= latest_candles[0][4]:
            total_continuous_candles[symbol] += 1
        elif latest_candles[1][4] >= latest_candles[0][1]:
            total_continuous_candles[symbol] += 1
        else:
            if (latest_candles[0][4] - latest_candles[0][1]) >= 0:
                total_continuous_candles[symbol] = -1
            else:
                total_continuous_candles[symbol] = -2

    # then handle the downtrending scenario
    elif total_continuous_candles[symbol] < 0:
        if latest_candles[1][4] <= latest_candles[0][4]:
            total_continuous_candles[symbol] -= 1
        elif latest_candles[1][4] <= latest_candles[0][1]:
            total_continuous_candles[symbol] -= 1
        else:
            if (latest_candles[0][4] - latest_candles[0][1]) <= 0:
                total_continuous_candles[symbol] = 1
            else:
                total_continuous_candles[symbol] = 2

    # this is a second momentum variant for price
    # not touching ema for certain count of candles
    # initialise to 0 on first run for the symbol
    # but only if candle is touching the ema level
    global total_ema_continuous_candles
    if symbol not in total_ema_continuous_candles:
        if candle_touched_level(latest_candles[1][1], latest_candles[1][2], \
        latest_candles[1][3], latest_candles[1][4], current_emas_for_symbols[symbol]['ema13']):
            total_ema_continuous_candles[symbol] = 0
    
    elif candle_touched_level(latest_candles[1][1], latest_candles[1][2], \
    latest_candles[1][3], latest_candles[1][4], current_emas_for_symbols[symbol]['ema13']):
        # if candle touches ema reset candles count to 0
        total_ema_continuous_candles[symbol] = 0

    elif latest_candles[1][4] > current_emas_for_symbols[symbol]['ema13']:
        # using max for case of gap-up through ema without touching else +1
        total_ema_continuous_candles[symbol] = max(1, total_ema_continuous_candles[symbol] + 1)

    elif latest_candles[1][4] < current_emas_for_symbols[symbol]['ema13']:
        # using min for case of gap-down through ema without touching else -1
        total_ema_continuous_candles[symbol] = min(-1, total_ema_continuous_candles[symbol] - 1)

def momentum_setup(symbol):
    # - momentum_count() has counting logic
    # - momentum_setup() fires the trigger
    # - need counting even with position

    # momentum_setup_candles_threshold default 10
    # give signals on hitting 10 then reset count
    # for > 10 and < -10 let momentum_count() reset
    # happens if there is open position at 10th count
    # no heuristics to throttle this trade setup
    # because it is not that common on any day

    # a second variant setup is price not touching ema
    # for certain number of candles, default 6 candles
    # for eg if price doesn't touch 13ema for 6 x 5-min
    # then it can be inferred that the price is bullish
    # as it manages to stay above and not touch the ema
    # no heuristics at the moment but watch trade data

    momentum_setup_signal = 'WAIT'
    global total_continuous_candles, total_ema_continuous_candles
    if total_continuous_candles[symbol] == momentum_setup_candles_threshold:
        total_continuous_candles[symbol] = 0
        momentum_setup_signal = 'BUY'

    elif total_continuous_candles[symbol] == -momentum_setup_candles_threshold:
        total_continuous_candles[symbol] = 0
        momentum_setup_signal = 'SELL'

    # check the ema condition second because it seems more reliable than the
    # consecutive candles setup, checking second overrides in case of conflict
    if symbol in total_ema_continuous_candles and \
    total_ema_continuous_candles[symbol] == momentum_ema_candles_threshold:
        del total_ema_continuous_candles[symbol]
        momentum_setup_signal = 'BUY'

    elif symbol in total_ema_continuous_candles and \
    total_ema_continuous_candles[symbol] == -momentum_ema_candles_threshold:
        del total_ema_continuous_candles[symbol]
        momentum_setup_signal = 'SELL'

    # disable momentum setup because tricky to tell
    # if ranging or trending and when they will end
    # reverse can lose money not reverse can lose too
    return 'WAIT'

    # reverse momentum setup because many false positives
    # due to market's base state as ranging not trending
    # if momentum_setup_signal == 'BUY':
    #     return 'SELL'
    # elif momentum_setup_signal == 'SELL':
    #     return 'BUY'
    # else:
    #     return 'WAIT'

def update_bollinger_bands(symbol, period):
    global current_bollinger_for_symbols, previous_bollinger_for_symbols
    candles_in_scope = mt5.copy_rates_from_pos(symbol, \
                       trend_bias_timeframes[selected_trade_timeframe][1], 0, period + 1)
    if candles_in_scope is not None and len(candles_in_scope) == period + 1:
        if candles_in_scope[0][0] > candles_in_scope[-1][0]:
            candles_in_scope = candles_in_scope[::-1]

    closed_candles = np.array([c[4] for c in candles_in_scope[:-1]], dtype=np.float64)
    price_average = closed_candles.mean()
    price_deviation = 2 * closed_candles.std(ddof=0)

    if symbol in current_bollinger_for_symbols:
        previous_bollinger_for_symbols[symbol] = current_bollinger_for_symbols[symbol]
        current_bollinger_for_symbols[symbol] = {'lower': price_average - price_deviation, \
                                                 'average': price_average, \
                                                 'upper': price_average + price_deviation}
    else:
        current_bollinger_for_symbols[symbol] = {'lower': price_average - price_deviation, \
                                                 'average': price_average, \
                                                 'upper': price_average + price_deviation}
        previous_bollinger_for_symbols[symbol] = current_bollinger_for_symbols[symbol]

def sma_reversion_setup(symbol):
    # gravity snapback setup
    # exceeding universe limits

    # use heuristics to avoid potential consecutive losses
    # rationale here is if lose money on the counter trade,
    # don't go and commit more money into the second trade,
    # because the market might be making a trending move.
    global have_breakout_loss_recently
    global latest_candles

    if latest_candles[0][4] < previous_bollinger_for_symbols[symbol]['upper'] and \
    latest_candles[1][4] > current_bollinger_for_symbols[symbol]['upper']:
        if breakout_loss_cooldown_enabled and have_breakout_loss_recently[selected_trade_symbol]:
            have_breakout_loss_recently[selected_trade_symbol] = False
            return 'WAIT'
        else:
            return 'SELL'

    elif latest_candles[0][4] > previous_bollinger_for_symbols[symbol]['lower'] and \
    latest_candles[1][4] < current_bollinger_for_symbols[symbol]['lower']:
        if breakout_loss_cooldown_enabled and have_breakout_loss_recently[selected_trade_symbol]:
            have_breakout_loss_recently[selected_trade_symbol] = False
            return 'WAIT'
        else:
            return 'BUY'

    else:
        return 'WAIT'

def get_key_levels(df_clean):
    # MIT License, Copyright 2026 苏昭鸣
    # https://github.com/street13capital/st13/blob/main/LICENSE
    # modified Python st13 package v0.9.6 for Risk 13 calculation
    df_clean['Close'] = pd.to_numeric(df_clean['Close'], errors='coerce')
    df_clean = df_clean.dropna(subset=['Close'])

    # get standard deviation for the price movement
    asset_average_return = 0
    previous_period_value = None
    for index, row in df_clean.iterrows():
        if previous_period_value:
            asset_average_return += (row['Close'] - previous_period_value) / previous_period_value
        previous_period_value = row['Close']
    asset_average_return = asset_average_return / (len(df_clean) - 1)

    squared_return_variance = 0
    previous_period_value = None
    for index, row in df_clean.iterrows():
        if previous_period_value:
            squared_return_variance += (asset_average_return - ((row['Close'] - \
                previous_period_value) / previous_period_value)) ** 2
        previous_period_value = row['Close']
    asset_standard_deviation = (squared_return_variance / (len(df_clean) - 1)) ** 0.5

    # maximum number of trendlines to prioritise not cluttering chart
    lines_to_draw = 10
        
    # window to check for local minima and maxima, must be odd number
    reversal_window = 3

    # constant to multiply noise_threshold for grouping of lines
    lines_grouping_multiplier = 2.5

    # threshold to consider reversal point as part of the same line
    noise_threshold = asset_standard_deviation

    # lists to store the reversal points
    bottoming_points = []
    topping_points = []
    
    # list of predefined window size
    previous_points = []
    
    for index, row in df_clean.iterrows():
        # append new point to the consideration window
        previous_points.append([index, row['Close']])
    
        # maintain window size by removing oldest point
        if len(previous_points) > reversal_window:
            previous_points.pop(0)

        # only start checking when window is populated
        if len(previous_points) >= reversal_window:
            topping_point = True
            bottoming_point = True
            starting_position = ((reversal_window - 1) // 2)
            for n in range(reversal_window):
                if previous_points[n][1] > previous_points[starting_position][1]:
                    topping_point = False
                if previous_points[n][1] < previous_points[starting_position][1]:
                    bottoming_point = False
            if topping_point:
                topping_points.append([previous_points[starting_position][0], \
                    previous_points[starting_position][1]])
            if bottoming_point:
                bottoming_points.append([previous_points[starting_position][0], \
                    previous_points[starting_position][1]])

    reversal_points = topping_points + bottoming_points
    weighted_reversal_points = []
    
    for n in range(len(reversal_points)):
        reference_weight = 0
        reference_value = reversal_points[n][1]
        for m in range(len(reversal_points)):
            if (abs(reference_value - reversal_points[m][1])/reference_value) <= noise_threshold:
                reference_weight += 1
        weighted_reversal_points.append([reference_value, reference_weight])

    weighted_reversal_points.sort(key=lambda x: x[1], reverse=True)
    
    lines_already_drawn = 0
    lines_coefficients = []
    
    for n in range(len(weighted_reversal_points)):
        reversal_clusters = []

        reference_value = weighted_reversal_points[n][0]
        for m in range(len(weighted_reversal_points)):
            if (abs(reference_value - weighted_reversal_points[m][0])/reference_value) \
            <= lines_grouping_multiplier * noise_threshold:
                reversal_clusters.append(weighted_reversal_points[m][0])
        cluster_best_value = linear_regression_line(reversal_clusters)
        if len(lines_coefficients) == 0:
            lines_coefficients.append(cluster_best_value)
            lines_already_drawn += 1
        else:
            line_already_exists = False
            for o in range(len(lines_coefficients)):
                if (abs(cluster_best_value - lines_coefficients[o])/cluster_best_value) \
                <= lines_grouping_multiplier * noise_threshold:
                    line_already_exists = True
            if not line_already_exists:
                lines_coefficients.append(cluster_best_value)    
                lines_already_drawn += 1

        if lines_already_drawn == lines_to_draw:
            break

    latest_period_price = df_clean.iloc[-1]['Close']
    combined_coefficients = []
    n = 0
    for c in lines_coefficients:
        combined_coefficients.append([abs(latest_period_price - c), 'horizontal', n])
        n += 1
    n = 0    
    combined_coefficients.sort(key=lambda x: x[0], reverse=False)
    
    shortlisted_lines_coefficients = []
    for n in range(lines_to_draw):
        if (n + 1) > len(combined_coefficients):
            break
        if combined_coefficients[n][1] == 'horizontal':
            shortlisted_lines_coefficients.append(lines_coefficients[combined_coefficients[n][2]])

    # check if latest price is a break below or above key line
    lower_line = 0
    upper_line = 0
    trend_bias = ''
    key_line = 0

    # sort for below to work for both up/downtrend assets
    shortlisted_lines_coefficients.sort(reverse=True)

    latest_price = df_clean.iloc[-1]['Close']
    for line in shortlisted_lines_coefficients:
        if latest_price < line:
            upper_line = line
        else:
            break
    for line in reversed(shortlisted_lines_coefficients):
        if latest_price > line:
            lower_line = line
        else:
            break
    if upper_line == 0:
        trend_bias = 'BULLISH'
        key_line = lower_line
    elif lower_line == 0:
        trend_bias = 'BEARISH'
        key_line = upper_line
    else:
        for index, row in df_clean[::-1].iterrows():
            if row['Close'] > upper_line:
                trend_bias = 'BEARISH'
                key_line = upper_line
                break
            elif row['Close'] < lower_line:
                trend_bias = 'BULLISH'
                key_line = lower_line
                break

    # return trend_bias, latest_price, key_line, shortlisted_lines_coefficients
    return key_line

def linear_regression_line(clusters):
    # return best fit point from a list of points
    best_value = 0
    lowest_error = float('inf')
    for n in range(len(clusters)):
        error_value = 0
        reference_value = clusters[n]
        for m in range(len(clusters)):
            error_value += (reference_value - clusters[m]) ** 2
        if error_value < lowest_error:
            lowest_error = error_value
            best_value = reference_value
    return best_value

def key_levels_setup(symbol):
    # electron levels setup
    # changing energy band

    # derive key horizontal levels
    # eg base on 24h of 5-min close
    key_levels_window_in_scope = 288
    candles_in_scope = mt5.copy_rates_from_pos(symbol, \
        trend_bias_timeframes[selected_trade_timeframe][1], 0, key_levels_window_in_scope)
    closed_candles = pd.DataFrame([c[4] for c in candles_in_scope[:-1]])
    closed_candles.columns = ['Close']
    key_line = get_key_levels(closed_candles)

    # this setup has no edge but its output could be useful as filter
    # or some other filter could be added to it to produce an edge
    # just store the output which is the key level now and exit
    global key_levels_value_for_symbols
    key_levels_value_for_symbols[symbol] = key_line
    return 'WAIT'

    global latest_candles

    if latest_candles[0][4] < key_line and latest_candles[1][4] > key_line:
        key_levels_setup_signal = 'BUY'
    elif latest_candles[0][4] > key_line and latest_candles[1][4] < key_line:
        key_levels_setup_signal = 'SELL'
    else:
        return 'WAIT'

    # return back the BUY or SELL signal only if not in snooze period
    # concept is similar to ema_rejection_setup() moving across ranges
    if (time.monotonic() > symbol_snooze_time[selected_trade_symbol]):
        return key_levels_setup_signal
    else:
        return 'WAIT'

def major_rejection_check(symbol, symbol_index):
    # need to detect the failed breakdown first
    # for the major continuation setup signal

    # need to update back global variable
    global symbol_major_rejection_direction

    # check for breakdown and recovery of lower bollinger boundary and
    # 78ema simultaneously, factoring tilt to be in the same direction
    # check first candle open above and close below as strict condition
    # if that is too strict, can iterate as new trade setup data appears
    # that strict condition detects an attempt to breakdown then failed

    # do the uptrend direction check first
    if latest_candles[0][1] > previous_bollinger_for_symbols[symbol]['lower'] and \
    latest_candles[0][4] < previous_bollinger_for_symbols[symbol]['lower'] and \
    latest_candles[1][4] > current_bollinger_for_symbols[symbol]['lower']:
        if latest_candles[0][1] > previous_emas_for_symbols[symbol]['ema78'] and \
        latest_candles[0][4] < previous_emas_for_symbols[symbol]['ema78'] and \
        latest_candles[1][4] > current_emas_for_symbols[symbol]['ema78']:
            if previous_emas_for_symbols[symbol]['slope78'] > 0:
                symbol_major_rejection_direction[symbol_index] = -major_continuation_max_period - 1
    # then do the downtrend direction check
    elif latest_candles[0][1] < previous_bollinger_for_symbols[symbol]['upper'] and \
    latest_candles[0][4] > previous_bollinger_for_symbols[symbol]['upper'] and \
    latest_candles[1][4] < current_bollinger_for_symbols[symbol]['upper']:
        if latest_candles[0][1] < previous_emas_for_symbols[symbol]['ema78'] and \
        latest_candles[0][4] > previous_emas_for_symbols[symbol]['ema78'] and \
        latest_candles[1][4] < current_emas_for_symbols[symbol]['ema78']:
            if previous_emas_for_symbols[symbol]['slope78'] < 0:
                symbol_major_rejection_direction[symbol_index] = 1 + major_continuation_max_period

    # then do invalidation of the states
    if symbol_major_rejection_direction[symbol_index] < 0:
        if latest_candles[1][4] < current_bollinger_for_symbols[symbol]['lower'] or \
        latest_candles[1][4] < current_emas_for_symbols[symbol]['ema78']:
            symbol_major_rejection_direction[symbol_index] = 0
    elif symbol_major_rejection_direction[symbol_index] > 0:
        if latest_candles[1][4] > current_bollinger_for_symbols[symbol]['upper'] or \
        latest_candles[1][4] > current_emas_for_symbols[symbol]['ema78']:
            symbol_major_rejection_direction[symbol_index] = 0

    # lastly decrement state counter to invalidate the setup with time
    # the setup only has meaning if signal appears relatively quickly
    if symbol_major_rejection_direction[symbol_index] < 0:
        symbol_major_rejection_direction[symbol_index] += 1
    elif symbol_major_rejection_direction[symbol_index] > 0:
        symbol_major_rejection_direction[symbol_index] -= 1
    
def major_continuation_setup(symbol, symbol_index):
    # breakdown failed setup
    # jump into the sea but
    # bounce back strongly
  
    # what is common for both setups here is
    # both failed to break 44ema and 78ema
    # and recaptured back both in somewhat
    # different ways but intent is similar
 
    # work with the global variable state
    global symbol_major_rejection_direction

    # rejected going down check for up signal
    # rejected going up check for down signal
    # 2 trade samples observed recaptured both
    # 44ema 13ema at the same time, in this case
    # just test for 44ema and iterate from there
    # if too strict will miss the setup to iterate
    # the recapture happens after failing to break
    # 78ema and bollinger lower boundary as 1st step

    if symbol_major_rejection_direction[symbol_index] < 0:
        if latest_candles[1][4] > current_emas_for_symbols[symbol]['ema44']:
            return 'BUY'
    elif symbol_major_rejection_direction[symbol_index] > 0:
        if latest_candles[1][4] < current_emas_for_symbols[symbol]['ema44']:
            return 'SELL'

    # make another test on another trade precedent
    # different configuration but similar intent
    # both failed break of 2 significant levels
    # then recapture another signficant level
    # this one is immediate no window period
    # for this case it is failed break of 13ema and 44ema
    # followed by recapture of 78ema in a 2-candle sequence
    if latest_candles[0][1] > previous_emas_for_symbols[symbol]['ema13'] and \
    latest_candles[0][4] < previous_emas_for_symbols[symbol]['ema13'] and \
    latest_candles[0][1] > previous_emas_for_symbols[symbol]['ema44'] and \
    latest_candles[0][4] < previous_emas_for_symbols[symbol]['ema44'] and \
    latest_candles[1][4] > current_emas_for_symbols[symbol]['ema13'] and \
    latest_candles[1][4] > current_emas_for_symbols[symbol]['ema44'] and \
    latest_candles[1][1] < current_emas_for_symbols[symbol]['ema78'] and \
    latest_candles[1][4] > current_emas_for_symbols[symbol]['ema78']:
        return 'BUY'
    elif latest_candles[0][1] < previous_emas_for_symbols[symbol]['ema13'] and \
    latest_candles[0][4] > previous_emas_for_symbols[symbol]['ema13'] and \
    latest_candles[0][1] < previous_emas_for_symbols[symbol]['ema44'] and \
    latest_candles[0][4] > previous_emas_for_symbols[symbol]['ema44'] and \
    latest_candles[1][4] < current_emas_for_symbols[symbol]['ema13'] and \
    latest_candles[1][4] < current_emas_for_symbols[symbol]['ema44'] and \
    latest_candles[1][1] > current_emas_for_symbols[symbol]['ema78'] and \
    latest_candles[1][4] < current_emas_for_symbols[symbol]['ema78']:
        return 'SELL'

    # return WAIT if no match for both above setups criteria
    return 'WAIT'

def price_in_whipsaw_range(symbol):
    # detect if price is in potential whipsaw range
    # to avoid opening trades and be chopped around

    # first detect if price is closeby to key level
    # to avoid opening new position due to the higher
    # chance of whipsaw around it from bull-bear fights
    # if a level is important, many will fight over it
    # leading to whipsaws, fake moves and tricky market

    global key_levels_value_for_symbols, latest_candles, total_ema_continuous_candles

    key_levels_distance_stop_loss_multiplier = 0.382
    if abs(latest_candles[1][4] - key_levels_value_for_symbols[symbol]) < \
    (key_levels_distance_stop_loss_multiplier * default_stop_loss_pips):
        return True

    # second check for a situation where the 13 and 44 emas
    # are in between the 13ema bollinger bands and > 40%
    # of the bollinger range. precedent showing stable
    # drifting movement which whipsaws around 13 ema line
    # hard to trade choppy market unless do countertrend
    # 19 Dec 9pm to 12am SGT. see issue #1 screenshot
    price_drifting_emas_bollinger_threshold = 0.382

    # additional filter condition to this whipsaw filter
    # if the price movement is choppy then it would touch
    # 13ema quickly, not have 4 or more candles not touching
    # base on original precedent and false positive example
    # if 4 or more candles don't touch 13ema, then it won't
    # be considered ranging but more likely trending enough
    # can iterate and fine-tune later <= 3 seems apt now
    candles_not_touching_13ema = 3

    # add in another condition, if momentum candles > 5
    # then it isn't whipsawing but has some trending move
    # set to 5 for now (half of 10 threshold) and iterate
    candles_in_continuous_motion = 5

    # check the bull scenario defined by the order of emas
    if current_bollinger_for_symbols[symbol]['upper'] > \
    current_emas_for_symbols[symbol]['ema3'] > \
    current_emas_for_symbols[symbol]['ema13'] > \
    current_emas_for_symbols[symbol]['ema44'] > \
    current_bollinger_for_symbols[symbol]['lower']:
        if (current_emas_for_symbols[symbol]['ema13'] - \
        current_emas_for_symbols[symbol]['ema44']) > \
        price_drifting_emas_bollinger_threshold * \
        (current_bollinger_for_symbols[symbol]['upper'] - \
        current_bollinger_for_symbols[symbol]['lower']):
            if (symbol not in total_ema_continuous_candles or \
            abs(total_ema_continuous_candles[symbol]) <= candles_not_touching_13ema) and \
            abs(total_continuous_candles[symbol]) <= candles_in_continuous_motion:
                return True

    # check the bear scenario defined by the order of emas
    if current_bollinger_for_symbols[symbol]['upper'] > \
    current_emas_for_symbols[symbol]['ema44'] > \
    current_emas_for_symbols[symbol]['ema13'] > \
    current_emas_for_symbols[symbol]['ema3'] > \
    current_bollinger_for_symbols[symbol]['lower']:
        if (current_emas_for_symbols[symbol]['ema44'] - \
        current_emas_for_symbols[symbol]['ema13']) > \
        price_drifting_emas_bollinger_threshold * \
        (current_bollinger_for_symbols[symbol]['upper'] - \
        current_bollinger_for_symbols[symbol]['lower']):
            if (symbol not in total_ema_continuous_candles or \
            abs(total_ema_continuous_candles[symbol]) <= candles_not_touching_13ema) and \
            abs(total_continuous_candles[symbol]) <= candles_in_continuous_motion:
                return True

    # check bull scenario again for previous set of emas
    # account for noise so if either set fits return True
    if previous_bollinger_for_symbols[symbol]['upper'] > \
    previous_emas_for_symbols[symbol]['ema3'] > \
    previous_emas_for_symbols[symbol]['ema13'] > \
    previous_emas_for_symbols[symbol]['ema44'] > \
    previous_bollinger_for_symbols[symbol]['lower']:
        if (previous_emas_for_symbols[symbol]['ema13'] - \
        previous_emas_for_symbols[symbol]['ema44']) > \
        price_drifting_emas_bollinger_threshold * \
        (previous_bollinger_for_symbols[symbol]['upper'] - \
        previous_bollinger_for_symbols[symbol]['lower']):
            if (symbol not in total_ema_continuous_candles or \
            abs(total_ema_continuous_candles[symbol]) <= candles_not_touching_13ema) and \
            abs(total_continuous_candles[symbol]) <= candles_in_continuous_motion:
                return True

    # check bear scenario again for previous set of emas
    # account for noise so if either set fits return True
    if previous_bollinger_for_symbols[symbol]['upper'] > \
    previous_emas_for_symbols[symbol]['ema44'] > \
    previous_emas_for_symbols[symbol]['ema13'] > \
    previous_emas_for_symbols[symbol]['ema3'] > \
    previous_bollinger_for_symbols[symbol]['lower']:
        if (previous_emas_for_symbols[symbol]['ema44'] - \
        previous_emas_for_symbols[symbol]['ema13']) > \
        price_drifting_emas_bollinger_threshold * \
        (previous_bollinger_for_symbols[symbol]['upper'] - \
        previous_bollinger_for_symbols[symbol]['lower']):
            if (symbol not in total_ema_continuous_candles or \
            abs(total_ema_continuous_candles[symbol]) <= candles_not_touching_13ema) and \
            abs(total_continuous_candles[symbol]) <= candles_in_continuous_motion:
                return True

    # return False if none of the scenarios for
    # key levels and price drifting fits criteria
    return False

def series_of_3_tails(symbol, direction):
    # check if there is a series of 3 tails from
    # previous previous previous previous candle

    # define threshold to be considered a tail
    # here don't need as strict as body < 1/3
    # since checking 3 straight tails' intent
    # below means body < 50% of body + tail
    tail_threshold = 0.5 # ie at halfway point

    set_of_candles = mt5.copy_rates_from_pos(symbol, \
        trend_bias_timeframes[selected_trade_timeframe][1], 0, 5)
    if set_of_candles is not None and len(set_of_candles) == 5:
        if set_of_candles[0][0] > set_of_candles[-1][0]:
            set_of_candles = set_of_candles[::-1]

    # don't check for longer tail below in this situation because having
    # longer tail below is even better and less risky for the direction
    is_a_tail_candle = [False, False, False]
    for n in [0, 1, 2]:
        candle_open = set_of_candles[n][1]
        candle_high = set_of_candles[n][2]
        candle_low = set_of_candles[n][3]
        candle_close = set_of_candles[n][4]

        if direction == 'BUY':
            # green candle with tail on top
            if candle_high > candle_close >= candle_open:
                candle_open_high_range = candle_high - candle_open
                if ((candle_close - candle_open) / candle_open_high_range) < tail_threshold:
                    is_a_tail_candle[n] = True

            # red candle with tail on top
            elif candle_high > candle_open > candle_close:
                candle_close_high_range = candle_high - candle_close
                if ((candle_open - candle_close) / candle_close_high_range) < tail_threshold:
                    is_a_tail_candle[n] = True

        elif direction == 'SELL':
            # red candle with tail below
            if candle_low < candle_close <= candle_open:
                candle_open_low_range = candle_open - candle_low
                if ((candle_open - candle_close) / candle_open_low_range) < tail_threshold:
                    is_a_tail_candle[n] = True

            # green candle with tail below
            elif candle_low < candle_open < candle_close:
                candle_close_low_range = candle_close - candle_low
                if ((candle_close - candle_open) / candle_close_low_range) < tail_threshold:
                    is_a_tail_candle[n] = True

    # do one more round for first candle but in the reversed direction for another case
    # because topping tail + bottoming tail + bottoming tail + short signal candle is ok
    # as much as bottoming tail + bottoming tail + bottoming tail + short signal candle is ok
    # have seen a precedent which is a reasonable price behaviour favouring short follow through
    # key is after first candle, there are 2 reversal tails followed by signal to continue attack
    if not is_a_tail_candle[0]:
        candle_open = set_of_candles[0][1]
        candle_high = set_of_candles[0][2]
        candle_low = set_of_candles[0][3]
        candle_close = set_of_candles[0][4]

        # similarly don't check for longer tail below or above here
        # having the additional tail here doesn't change the intent
        if direction == 'SELL':
            # green candle with tail on top
            if candle_high > candle_close >= candle_open:
                candle_open_high_range = candle_high - candle_open
                if ((candle_close - candle_open) / candle_open_high_range) < tail_threshold:
                    is_a_tail_candle[0] = True

            # red candle with tail on top
            elif candle_high > candle_open > candle_close:
                candle_close_high_range = candle_high - candle_close
                if ((candle_open - candle_close) / candle_close_high_range) < tail_threshold:
                    is_a_tail_candle[0] = True

        elif direction == 'BUY':
            # red candle with tail below
            if candle_low < candle_close <= candle_open:
                candle_open_low_range = candle_open - candle_low
                if ((candle_open - candle_close) / candle_open_low_range) < tail_threshold:
                    is_a_tail_candle[0] = True

            # green candle with tail below
            elif candle_low < candle_open < candle_close:
                candle_close_low_range = candle_close - candle_low
                if ((candle_close - candle_open) / candle_close_low_range) < tail_threshold:
                    is_a_tail_candle[0] = True

    if is_a_tail_candle[0] and is_a_tail_candle[1] and is_a_tail_candle[2]:
        return True
    else:
        return False

def failed_failed_break(symbol, direction, failed_break_level):
    # check for failure of failed break in the last 3 candles sequence by
    # taking mid of tail in previous previous candle as failed break level

    set_of_candles = mt5.copy_rates_from_pos(symbol, \
        trend_bias_timeframes[selected_trade_timeframe][1], 0, 4)
    if set_of_candles is not None and len(set_of_candles) == 4:
        if set_of_candles[0][0] > set_of_candles[-1][0]:
            set_of_candles = set_of_candles[::-1]

    # check for sell direction then check for buy direction
    if direction == 'SELL':
        if set_of_candles[0][1] < failed_break_level and \
        set_of_candles[0][4] > failed_break_level and \
        set_of_candles[1][4] > failed_break_level and \
        set_of_candles[2][4] < failed_break_level:
            return True
    elif direction == 'BUY':
        if set_of_candles[0][1] > failed_break_level and \
        set_of_candles[0][4] < failed_break_level and \
        set_of_candles[1][4] < failed_break_level and \
        set_of_candles[2][4] > failed_break_level:
            return True
    else:
        return False

def previous_candles_are_risky(symbol, direction):
    # to detect rejections in the smaller timeframe
    # useful to avoid entering in larger timeframe
    # against developing potential trend reversal
    # also detect rejections in current timeframe
    # also detect a big move already made, which
    # increases chance of a counter-reaction move

    # catch-all if WAIT is given as direction
    # then assume to be risky since no signal
    if direction == 'WAIT':
        return True

    global latest_candles

    # before checking the candle tails, make the
    # easier test of whether a big move is made
    # if there is big move, both directions tricky
    # take candle high minus the low to get range
    previous_candle_range = latest_candles[1][2] - latest_candles[1][3]

    # also check for previous previous candle because
    # the after-effect risk of huge move is still there
    previous_previous_candle_range = latest_candles[0][2] - latest_candles[0][3] 

    huge_candle_range_multiplier = 2.0
    if volatile_markets:
        # if range is 2.0 times of the stop loss that would
        # have been quite a move even in volatile markets
        # base on volatile markets 1.8 x normal SL range
        if previous_candle_range > (huge_candle_range_multiplier * default_stop_loss_pips):
            return True
        elif previous_previous_candle_range > \
        (huge_candle_range_multiplier * default_stop_loss_pips):
            return True
    elif very_quiet_markets:
        # ignore quiet markets for now because volality
        # can very reasonably expand into normal range
        pass
    else:
        # might ignore normal markets because volality
        # can reasonably expand into volatile range
        # but have precedent of failed trade so
        # adding a reasonable filter for now
        # base on normal market SL range
        if previous_candle_range > (huge_candle_range_multiplier * default_stop_loss_pips):
            return True
        elif previous_previous_candle_range > \
        (huge_candle_range_multiplier * default_stop_loss_pips):
            return True

    # to override the global setting to prevent
    # skipping signal from sma_reversion_setup()
    global breakout_loss_cooldown_enabled

    # define threshold to be considered a tail
    # means body less than 33.3% of body + tail
    tail_threshold = 0.333 # ie at 1/3 point

    # now check the candle tails for rejection
    # first check previous previous closed candle
    # second check immediate previous closed candle
    # order is important because next section use
    # the immediate previous closed candle data
    immediate_previous_tail = False
    previous_previous_tail = False

    # needed for failed_failed_break() test
    previous_previous_tail_midlevel = 0

    for n in range(2):
        candle_open = latest_candles[n][1]
        candle_high = latest_candles[n][2]
        candle_low = latest_candles[n][3]
        candle_close = latest_candles[n][4]

        if direction == 'BUY':
            # green candle with tail on top and no longer tail below
            if candle_high > candle_close >= candle_open:
                candle_open_high_range = candle_high - candle_open
                if ((candle_close - candle_open) / candle_open_high_range) < tail_threshold \
                and (candle_high - candle_close) > (candle_open - candle_low):
                    if n == 1:
                        immediate_previous_tail = True
                    elif n == 0:
                        previous_previous_tail = True
                        previous_previous_tail_midlevel = candle_open + \
                            ((candle_high - candle_open) / 2)

            # red candle with tail on top and no longer tail below
            elif candle_high > candle_open > candle_close:
                candle_close_high_range = candle_high - candle_close
                if ((candle_open - candle_close) / candle_close_high_range) < tail_threshold \
                and (candle_high - candle_open) > (candle_close - candle_low):
                    if n == 1:
                        immediate_previous_tail = True
                    elif n == 0:
                        previous_previous_tail = True
                        previous_previous_tail_midlevel = candle_open + \
                            ((candle_high - candle_open) / 2)

        elif direction == 'SELL':
            # red candle with tail below and no longer tail above
            if candle_low < candle_close <= candle_open:
                candle_open_low_range = candle_open - candle_low
                if ((candle_open - candle_close) / candle_open_low_range) < tail_threshold \
                and (candle_close - candle_low) > (candle_high - candle_open):
                    if n == 1:
                        immediate_previous_tail = True
                    elif n == 0:
                        previous_previous_tail = True
                        previous_previous_tail_midlevel = candle_open - \
                            ((candle_open - candle_low) / 2)

            # green candle with tail below and no longer tail above
            elif candle_low < candle_open < candle_close:
                candle_close_low_range = candle_close - candle_low
                if ((candle_close - candle_open) / candle_close_low_range) < tail_threshold \
                and (candle_open - candle_low) > (candle_high - candle_close):
                    if n == 1:
                        immediate_previous_tail = True
                    elif n == 0:
                        previous_previous_tail = True
                        previous_previous_tail_midlevel = candle_open - \
                            ((candle_open - candle_low) / 2)

    # return risky candle if immediate previous candle
    # is a tail against the direction of trade signal
    # it implies recent rejection in smaller timeframe
    if immediate_previous_tail:
        return True

    # if previous previous candle is a tail check if
    # there is a series of 3 tails which suggests
    # intention to break --> 3 tails + signal
    if previous_previous_tail:
        if series_of_3_tails(symbol, direction):
            # not a risky setup with 3 tails
            # followed with a signal candle
            # go on to do subsequent checks
            pass
        else:
            # if there is not a series of 3 tails,
            # risky because of rejection intention
            # end check and return risky BUT AFTER
            # doing another sanity check that there
            # isn't an immediate previous tail that
            # negates that previous previous tail

            if direction == 'SELL':
                # green candle with tail on top and no longer tail below
                if candle_high > candle_close >= candle_open:
                    candle_open_high_range = candle_high - candle_open
                    if ((candle_close - candle_open) / candle_open_high_range) < tail_threshold \
                    and (candle_high - candle_close) > (candle_open - candle_low):
                        return False

                # red candle with tail on top and no longer tail below
                elif candle_high > candle_open > candle_close:
                    candle_close_high_range = candle_high - candle_close
                    if ((candle_open - candle_close) / candle_close_high_range) < tail_threshold \
                    and (candle_high - candle_open) > (candle_close - candle_low):
                        return False

            elif direction == 'BUY':
                # red candle with tail below and no longer tail above
                if candle_low < candle_close <= candle_open:
                    candle_open_low_range = candle_open - candle_low
                    if ((candle_open - candle_close) / candle_open_low_range) < tail_threshold \
                    and (candle_close - candle_low) > (candle_high - candle_open):
                        return False

                # green candle with tail below and no longer tail above
                elif candle_low < candle_open < candle_close:
                    candle_close_low_range = candle_close - candle_low
                    if ((candle_close - candle_open) / candle_close_low_range) < tail_threshold \
                    and (candle_open - candle_low) > (candle_high - candle_close):
                        return False

            # also, check if there is an attempt to
            # break mid of that tail, recapture it
            # and break of that in previous candle
            if failed_failed_break(symbol, direction, previous_previous_tail_midlevel):
                return False

            return True

    # third check at higher threshold combined with
    # breaking 2 standard deviation in previous close
    # means candle body less than 78.6% of body + tail
    tail_threshold = 0.786 # has a precedent at 0.74+

    # override breakout loss cooldown setting to prevent
    # skipping returning signal from sma_reversion_setup()
    breakout_loss_setting_now = breakout_loss_cooldown_enabled
    breakout_loss_cooldown_enabled = False

    # use flag to track result of the sma_reversion_setup()
    price_breakout_bollinger_range = False
    if sma_reversion_setup(symbol) not in ['WAIT', direction]:
        price_breakout_bollinger_range = True
    breakout_loss_cooldown_enabled = breakout_loss_setting_now

    # need to do it this way instead of exiting first because
    # there is now a next section to check for reversal candles
    # if exit first if no sma_reversion_setup() signal will
    # have a bug skipping the reversal candles check totally
    if price_breakout_bollinger_range:
        if direction == 'BUY':
            # green candle with tail on top and no longer tail below
            # adjusted to ignore the longer tail precedent of failure
            # here longer tail doesn't negate mean reversion possibility
            if candle_high > candle_close >= candle_open:
                candle_open_high_range = candle_high - candle_open
                if ((candle_close - candle_open) / candle_open_high_range) < tail_threshold:
                # and (candle_high - candle_close) > (candle_open - candle_low):
                    return True

            # red candle with tail on top and no longer tail below
            # adjusted to ignore the longer tail precedent of failure
            # here longer tail doesn't negate mean reversion possibility
            elif candle_high > candle_open > candle_close:
                candle_close_high_range = candle_high - candle_close
                if ((candle_open - candle_close) / candle_close_high_range) < tail_threshold:
                # and (candle_high - candle_open) > (candle_close - candle_low):
                    return True

        elif direction == 'SELL':
            # red candle with tail below and no longer tail above
            # adjusted to ignore the longer tail precedent of failure
            # here longer tail doesn't negate mean reversion possibility
            if candle_low < candle_close <= candle_open:
                candle_open_low_range = candle_open - candle_low
                if ((candle_open - candle_close) / candle_open_low_range) < tail_threshold:
                # and (candle_close - candle_low) > (candle_high - candle_open):
                    return True

            # green candle with tail below and no longer tail above
            # adjusted to ignore the longer tail precedent of failure
            # here longer tail doesn't negate mean reversion possibility
            elif candle_low < candle_open < candle_close:
                candle_close_low_range = candle_close - candle_low
                if ((candle_close - candle_open) / candle_close_low_range) < tail_threshold:
                # and (candle_open - candle_low) > (candle_high - candle_close):
                    return True

    # next section check for reversal candles pair in last 4 candles
    # similar lookback window as the 3 tails check

    # ratio to stop loss range to qualify as first reversal candle
    reversal_candle_range_threshold = 0.382

    # ratio of second reversal candle body range to first candle
    reversal_candle_body_threshold = 0.786

    # redefine threshold to be considered a tail
    # means body less than 33.3% of body + tail
    tail_threshold = 0.333 # ie at 1/3 point

    set_of_candles = mt5.copy_rates_from_pos(symbol, \
        trend_bias_timeframes[selected_trade_timeframe][1], 0, 5)
    if set_of_candles is not None and len(set_of_candles) == 5:
        if set_of_candles[0][0] > set_of_candles[-1][0]:
            set_of_candles = set_of_candles[::-1]

    # first perform check for 'BUY' direction    
    for n in [0, 1, 2]:
        first_candle_open = set_of_candles[n][1]
        first_candle_high = set_of_candles[n][2]
        first_candle_low = set_of_candles[n][3]
        first_candle_close = set_of_candles[n][4]
        second_candle_open = set_of_candles[n+1][1]
        second_candle_high = set_of_candles[n+1][2]
        second_candle_low = set_of_candles[n+1][3]
        second_candle_close = set_of_candles[n+1][4]
        first_candle_body_range = abs(first_candle_close - first_candle_open)
        second_candle_body_range = abs(second_candle_close - second_candle_open)
        first_candle_is_green = ((first_candle_close - first_candle_open) > 0)
        second_candle_is_red = ((second_candle_close - second_candle_open) < 0)
        
        # for now same handling for all types of market volatility (low, normal, high)
        # exception is when the retracement candle has a significant tail then ignore
        if first_candle_is_green and \
        first_candle_body_range > (reversal_candle_range_threshold * default_stop_loss_pips) and \
        second_candle_is_red and \
        second_candle_body_range > (reversal_candle_body_threshold * first_candle_body_range):
            second_candle_open_low_range = second_candle_open - second_candle_low
            if ((second_candle_open - second_candle_close) / \
            second_candle_open_low_range) < tail_threshold:
                continue
            else:
                return True

    # second perform check for 'SELL' direction
    for n in [0, 1, 2]:
        first_candle_open = set_of_candles[n][1]
        first_candle_high = set_of_candles[n][2]
        first_candle_low = set_of_candles[n][3]
        first_candle_close = set_of_candles[n][4]
        second_candle_open = set_of_candles[n+1][1]
        second_candle_high = set_of_candles[n+1][2]
        second_candle_low = set_of_candles[n+1][3]
        second_candle_close = set_of_candles[n+1][4]
        first_candle_body_range = abs(first_candle_close - first_candle_open)
        second_candle_body_range = abs(second_candle_close - second_candle_open)
        first_candle_is_red = ((first_candle_close - first_candle_open) < 0)
        second_candle_is_green = ((second_candle_close - second_candle_open) > 0)

        # for now same handling for all types of market volatility (low, normal, high)
        # exception is when the retracement candle has a significant tail then ignore
        if first_candle_is_red and \
        first_candle_body_range > (reversal_candle_range_threshold * default_stop_loss_pips) and \
        second_candle_is_green and \
        second_candle_body_range > (reversal_candle_body_threshold * first_candle_body_range):
            second_candle_high_open_range = second_candle_high - second_candle_open
            if ((second_candle_close - second_candle_open) / \
            second_candle_high_open_range) < tail_threshold:
                continue
            else:
                return True

    # after surviving through various sanity checks
    # return False for no risky candles detected
    return False 

def update_next_trade_size():
    global next_trade_size, trade_size_constant
    global account, capital_park_in_bank
    global default_trade_symbol

    next_trade_size = trade_size_constant * (account.equity + capital_park_in_bank)

    # USTEC minimum trade size is 0.1 so sending 0.X1 will be rejected
    if default_trade_symbol != 'USTEC':
        next_trade_size = float(Decimal(str(next_trade_size)).quantize(Decimal('0.01')))
    else:
        next_trade_size = float(Decimal(str(next_trade_size)).quantize(Decimal('0.1')))

def flip_light_trading_mode():
    # function to flip light trading on or off
    # and update the various affected parameters
    global light_trading_enabled, trade_size_constant, trade_risk_percentage

    if light_trading_enabled:
        # enabled --> disabled
        light_trading_enabled = False 
        trade_risk_percentage *= 2
        trade_size_constant *= 2
    else:
        # disabled --> enabled
        light_trading_enabled = True
        trade_risk_percentage /= 2
        trade_size_constant /= 2

    update_next_trade_size()

def valid_trading_window(symbol):
    # helper function to avoid placing trades
    # when exchanges and symbols are closed

    # all time in this function in UTC time
    current_time = datetime.now(timezone.utc)

    # first check for major holidays to avoid trading
    # low volume more whipsaw and random price action
    # for now in the list are the following holidays
    # some need to be updated yearly different dates
    # New Year's Day and Eve
    # Good Friday (for 2027)
    # Labour's Day
    # Independence Day
    # Thanksgiving (for 2027)
    # Christmas Day and Eve 
    major_holidays = [
                      [12,31],
                      [1,1],
                      [3,26],
                      [5,1],
                      [7,4],
                      [11,25],
                      [11,26],
                      [12,24],
                      [12,25],
                      [12,26],
                      [12,27],
                      [12,28],
                      [12,29],
                      [12,30]]

    if [current_time.month, current_time.day] in major_holidays:
        return False

    if symbol == 'BTCUSD':
        # avoid opening trades near 2200 UTC close
        if current_time.hour == 21 and \
        current_time.minute <= 15:
            return True
        elif current_time.hour == 21 and \
        current_time.minute > 15:
            return False

        # avoid opening during closure and at opening
        elif current_time.hour == 22 and \
        current_time.minute >= 10 and \
        current_time.weekday() != 4:
            return True
        elif current_time.hour == 22 and \
        current_time.minute < 10 and \
        current_time.weekday() != 4:
            return False

        # special window timing for Saturday opening
        elif current_time.hour == 22 and \
        current_time.minute >= 50 and \
        current_time.weekday() == 4:
            return True
        elif current_time.hour == 22 and \
        current_time.minute < 50 and \
        current_time.weekday() == 4:
            return False

        # rest of trading window is ok to open trade
        else:
            return True

    else:
        # for all others, avoid the 2000 to 2359 UTC reasonable window
        # check if this works for what is traded and daylight savings
        return (current_time.hour not in [20, 21, 22, 23])

def refresh_daily_peak_balance():
    global current_date, account, daily_peak_balance, weekly_peak_balance, capital_park_in_bank
    account = mt5.account_info()
    daily_peak_balance = account.balance + capital_park_in_bank
    # refresh weekly peak balance on new week
    if datetime.now(timezone.utc).weekday() == 0:
        weekly_peak_balance = daily_peak_balance
    with open(risk_data_file, 'w') as f:
        f.write(f'{current_date},{daily_peak_balance:.2f},'
            f'{weekly_peak_balance:.2f},{capital_park_in_bank:.2f}')

def read_remote_instruction(remote_url):
    global remote_enable_auto_trading, force_subloop_refresh, force_refresh_msg
    try:
        remote_instruction = ''
        # assume Python3 is being used because Python 2 is so obsolete now
        remote_instruction = urllib.request.urlopen(remote_url).read().decode()

        if 'RUN' in remote_instruction.upper():
            if not remote_enable_auto_trading:
                remote_enable_auto_trading = True
                force_subloop_refresh = True
                force_refresh_msg = '\n[AUTO-TRADING ENABLED]'

        elif 'PAUSE' in remote_instruction.upper():
            if remote_enable_auto_trading:
                remote_enable_auto_trading = False
                force_subloop_refresh = True
                force_refresh_msg = ''

    except:
        # don't block main process on any error
        # crashing the process could be worse off
        pass

if platform.system() == 'Darwin':
    # 1) connect to local MT5 instance running on macOS.
    # using python keyring to securely store credentials,
    # then continue with other initialisation prepwork.
    # terminal path override is needed to work vs the default using \\
    windows_terminal_path = 'C:/Program Files/MetaTrader 5/terminal64.exe'
    mt5.initialize(path=windows_terminal_path)
    mt5_login = int(keyring.get_password('MT5_Account', 'login'))
    mt5_password = keyring.get_password('MT5_Account', 'password')
    mt5_server = keyring.get_password('MT5_Account', 'server')
    mt5.login(mt5_login, mt5_password, mt5_server)
else:
    # Windows MT5 package is straightforward to initialize
    # OS check done during import no need to check again
    mt5.initialize()

# initial clear screen before printing figures
# and reduce terminal window size if enabled
os.system('cls' if os.name == 'nt' else 'clear')

if platform.system() == 'Darwin':
    # optimally reduce terminal size to show status
    if resize_terminal_window:
        terminal_rows = 5
        if display_max_balance:
            terminal_rows += 1
        if display_balance:
            terminal_rows += 1
        if display_equity:
            terminal_rows += 1
        if display_trend_bias:
            terminal_rows += 1
        if show_auto_trade_debug_info:
            terminal_rows += 11
        original_term_size = os.get_terminal_size()
        sys.stdout.write(f'\x1b[8;{terminal_rows};{27}t')
        sys.stdout.flush()

    # below to accept key inputs without enter
    # and to restore original setting on exit
    def restore_terminal():
        termios.tcsetattr(stdin_fd, termios.TCSADRAIN, old_terminal_settings)
    stdin_fd = sys.stdin.fileno()
    old_terminal_settings = termios.tcgetattr(stdin_fd)
    atexit.register(restore_terminal)
    tty.setcbreak(stdin_fd)

    # below start command to not let laptop sleep
    # but allow display dim while still running
    # for Windows VPS by default it doesn't sleep
    subprocess.Popen(
        ['caffeinate', '-i', '-w', str(os.getpid())],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )

# calculate trading hours in defined trading window
trading_start_hour = int(trading_start_utc_time[:2])
trading_start_minute = int(trading_start_utc_time[2:])
trading_end_hour = int(trading_end_utc_time[:2])
trading_end_minute = int(trading_end_utc_time[2:])
total_trading_hours = (60 * trading_end_hour + trading_end_minute - \
                       60 * trading_start_hour - trading_start_minute) / 60
trading_hours_per_session = total_trading_hours / total_trading_sessions

# 2) set peak balance from data file or reset balance
# reset if UTC time starts a new day, ie Singapore time 8am
# that is a good reset time at the start of Asia time zone
# then restore market state values from market state file
current_date = datetime.now(timezone.utc).strftime('%Y-%m-%d')
last_saved_date = None # handle main loop reference for fresh init
if os.path.exists(risk_data_file):
    with open(risk_data_file, 'r') as f:
        last_saved_date, last_saved_balance, saved_weekly_balance, \
            saved_capital_in_bank = f.read().strip().split(',')
        weekly_peak_balance = float(saved_weekly_balance)
        capital_park_in_bank = float(saved_capital_in_bank)
        if last_saved_date == current_date:
            # load daily peak balance from data file
            daily_peak_balance = float(last_saved_balance)
        else:
            # refresh daily peak balance on new day
            refresh_daily_peak_balance()
else:
    account = mt5.account_info()
    daily_peak_balance = account.balance + capital_park_in_bank
    weekly_peak_balance = daily_peak_balance
    with open(risk_data_file, 'w') as f:
        f.write(f'{current_date},{daily_peak_balance:.2f},'
            f'{weekly_peak_balance:.2f},{capital_park_in_bank:.2f}')

# store continous candlesticks count for momentum setup
# define these variables here because they are needed
total_continuous_candles = {}
total_ema_continuous_candles = {}

if os.path.exists(market_state_file): 
    with open(market_state_file, 'r') as f:
        auto_trade_reverse_signals_state, \
        symbol_consecutive_losses_state, \
        have_breakout_loss_recently_state, \
        breakout_reverse_signals_state, \
        symbol_snooze_time_state, \
        auto_trade_snooze_seed_delay_state, \
        total_continuous_candles_text_state, \
        total_ema_continuous_candles_text_state, \
        light_trading_enabled_state, \
        symbol_total_consecutive_losses_state, \
        symbol_in_explosive_snooze_time_state = f.read().strip().split(',')

        if auto_trade_reverse_signals_state == 'True':
            auto_trade_reverse_signals[selected_trade_symbol] = True
        elif auto_trade_reverse_signals_state == 'False':
            auto_trade_reverse_signals[selected_trade_symbol] = False
        symbol_consecutive_losses[selected_trade_symbol] = int(symbol_consecutive_losses_state)
        if have_breakout_loss_recently_state == 'True':
            have_breakout_loss_recently[selected_trade_symbol] = True
        elif have_breakout_loss_recently_state == 'False':
            have_breakout_loss_recently[selected_trade_symbol] = False
        if breakout_reverse_signals_state == 'True':
            breakout_reverse_signals[selected_trade_symbol] = True
        elif breakout_reverse_signals_state == 'False':
            breakout_reverse_signals[selected_trade_symbol] = False
        symbol_snooze_time[selected_trade_symbol] = float(symbol_snooze_time_state) 
        auto_trade_snooze_seed_delay[selected_trade_symbol] = \
            float(auto_trade_snooze_seed_delay_state)
        total_continuous_candles[default_trade_symbol] = int(total_continuous_candles_text_state)
        if total_ema_continuous_candles_text_state == 'NULL':
            pass
        else:
            total_ema_continuous_candles[default_trade_symbol] = \
                int(total_ema_continuous_candles_text_state)
        if light_trading_enabled_state == 'True':
            if not light_trading_enabled:
                light_trading_enabled = True
                trade_risk_percentage /= 2
                trade_size_constant /= 2
        elif light_trading_enabled_state == 'False':
            if light_trading_enabled:
                light_trading_enabled = False
                trade_risk_percentage *= 2
                trade_size_constant *= 2
        symbol_total_consecutive_losses[selected_trade_symbol] = \
            int(symbol_total_consecutive_losses_state)
        if symbol_total_consecutive_losses[selected_trade_symbol] >= \
        auto_conservative_threshold:
            trade_risk_percentage /= 2
            trade_size_constant /= 2
        symbol_in_explosive_snooze_time[selected_trade_symbol] = \
            float(symbol_in_explosive_snooze_time_state)

# start equity curve background process before entering loop
if display_equity_curve:
    subprocess.Popen(
        [sys.executable, 'equity_curve.py'],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True
    )

# initialise EMAs calculation engine before entering loop
ema_engine = {default_trade_symbol: FastEMAEngine(default_trade_symbol,
    trend_bias_timeframes[selected_trade_timeframe][1],
    tf_seconds=trend_bias_timeframes[selected_trade_timeframe][2])}
last_emas_checked_bucket = -1

# store previous EMAs to check if diverging or converging
current_emas_for_symbols = {}
previous_emas_for_symbols = {}

# store the previous and current bollinger band values
current_bollinger_for_symbols = {}
previous_bollinger_for_symbols = {}

# store the current key level for different symbols
key_levels_value_for_symbols = {}

# store the latest auto trade setup for various symbols
latest_trade_for_symbols = {}

# 3) risk engine loop based on polling_period_in_sec
try:
    while True:
        # get latest account figures at every cycle
        account = mt5.account_info()

        # 4) calculate EMAs for use in trend classification
        # this has to be done outside of 30-second loop
        # in order to calculate the values right after
        # timeframe candle closure for auto trade entry
        tick = mt5.symbol_info_tick(default_trade_symbol)
        current_emas_bucket = int(tick.time) // \
            trend_bias_timeframes[selected_trade_timeframe][2]
        if current_emas_bucket != last_emas_checked_bucket:
            if default_trade_symbol in previous_emas_for_symbols:
                previous_emas_for_symbols[default_trade_symbol] = \
                    current_emas_for_symbols[default_trade_symbol]
                current_emas_for_symbols[default_trade_symbol] = \
                    ema_engine[default_trade_symbol].update()
            else:
                current_emas_for_symbols[default_trade_symbol] = \
                    ema_engine[default_trade_symbol].update()
                previous_emas_for_symbols[default_trade_symbol] = \
                    current_emas_for_symbols[default_trade_symbol]
            last_emas_checked_bucket = current_emas_bucket
            # update bollinger bands at the same time here
            # this would be after close of timeframe candle
            update_bollinger_bands(default_trade_symbol, 13)

            # 5) check volatility to adjust trade size and stop loss accordingly
            if auto_adjust_volatility:
                # first get range from current bollinger values which are +- 2 standard deviation
                current_price_range = \
                    current_bollinger_for_symbols[default_trade_symbol]['upper'] - \
                    current_bollinger_for_symbols[default_trade_symbol]['lower']

                volatile_range_over_baseline_ratio = 4.0
                quiet_range_over_baseline_ratio = 1.0
                # then make parameter adjustments base on price range now
                if current_price_range > volatile_range_over_baseline_ratio * \
                timeframe_multiplier * watchlist_symbols_baseline[selected_trade_symbol][2]:
                    volatile_markets = True
                    very_quiet_markets = False
                    trade_range_multiplier = volatile_range_multiplier
                elif current_price_range < quiet_range_over_baseline_ratio * \
                timeframe_multiplier * watchlist_symbols_baseline[selected_trade_symbol][2]:
                    very_quiet_markets = True
                    volatile_markets = False
                    trade_range_multiplier = quiet_range_multiplier
                else:
                    volatile_markets = False
                    very_quiet_markets = False
                    trade_range_multiplier = normal_range_multiplier

                # special handling for explosive mode that is beyond volatile markets
                # for example for BTCUSD with a 125 points baseline on 5-min timeframe,
                # this would be over 2000 points bollinger boundaries on 5-min timeframe
                if auto_handling_explosive_mode and \
                not symbol_in_explosive_mode[selected_trade_symbol] and \
                current_price_range > ((volatile_range_over_baseline_ratio ** 2) * \
                timeframe_multiplier * watchlist_symbols_baseline[selected_trade_symbol][2]):
                    symbol_in_explosive_mode[selected_trade_symbol] = True
                    if current_emas_for_symbols[default_trade_symbol]['ema3'] > \
                    current_emas_for_symbols[default_trade_symbol]['ema13']:
                        symbol_in_explosive_direction[selected_trade_symbol] = 'UP'
                    else:
                        symbol_in_explosive_direction[selected_trade_symbol] = 'DOWN'

                elif auto_handling_explosive_mode and \
                symbol_in_explosive_mode[selected_trade_symbol]:
                    # handle termination of explosive mode where
                    # low/high of latest closed candle touched 13ema
                    latest_candles = mt5.copy_rates_from_pos(default_trade_symbol, \
                        trend_bias_timeframes[selected_trade_timeframe][1], 0, 3)
                    if latest_candles is not None and len(latest_candles) == 3:
                        if latest_candles[0][0] > latest_candles[-1][0]:
                            latest_candles = latest_candles[::-1]
                    if symbol_in_explosive_direction[selected_trade_symbol] == 'UP' and \
                    latest_candles[1][3] < current_emas_for_symbols[default_trade_symbol]['ema13']:
                        symbol_in_explosive_mode[selected_trade_symbol] = False
                        symbol_in_explosive_direction[selected_trade_symbol] = 'NULL'
                        symbol_in_explosive_snooze_time[selected_trade_symbol] = \
                            time.monotonic() + explosive_mode_snooze_delay
                    elif symbol_in_explosive_direction[selected_trade_symbol] == 'DOWN' and \
                    latest_candles[1][2] > current_emas_for_symbols[default_trade_symbol]['ema13']:
                        symbol_in_explosive_mode[selected_trade_symbol] = False
                        symbol_in_explosive_direction[selected_trade_symbol] = 'NULL' 
                        symbol_in_explosive_snooze_time[selected_trade_symbol] = \
                            time.monotonic() + explosive_mode_snooze_delay

                # update variables for trade size and stop loss points
                trade_size_constant = watchlist_symbols_baseline[selected_trade_symbol][1] \
                                    / trade_range_multiplier
                default_stop_loss_pips = watchlist_symbols_baseline[selected_trade_symbol][2] \
                                       * timeframe_multiplier * trade_range_multiplier
                if micro_trading_enabled:
                    trade_size_constant /= 10
                elif light_trading_enabled:
                    trade_size_constant /= 2
                if auto_conservative_trading_enabled:
                    if symbol_total_consecutive_losses[selected_trade_symbol] >= \
                    auto_conservative_threshold:
                        trade_size_constant /= 2

                # update next trade size base on new trade size constant
                update_next_trade_size()

        # 6) only print periodically to reduce cpu usage
        # if enabled, log intraday equity periodically
        current_time = time.monotonic()
        if ((current_time - last_printout_time) >= 30) or force_subloop_refresh:
            # update counter for next loop cycle
            last_printout_time = current_time
            # reset force refresh of this subloop
            force_subloop_refresh = False
            # print risk notice once per print cycle
            risk_exceeded_printed = False

            # 7) update daily peak balance and store it
            # then calculate daily and weekly risk floors
            # do this within 30-sec loop to save CPU and I/O

            # start off by doing a check on new trading day
            # to handle case of running engine overnight or
            # it can wrongly exceed session limit on new day
            current_date = datetime.now(timezone.utc).strftime('%Y-%m-%d')
            if last_saved_date != current_date:
                last_saved_date = current_date
                refresh_daily_peak_balance()

                # this seed delay needs to be reset as well or it'll
                # perpetually increase without any reset mechanism
                auto_trade_snooze_seed_delay = \
                    [4800 * timeframe_multiplier] * len(watchlist_symbols)

            if (account.balance + capital_park_in_bank) > daily_peak_balance:
                daily_peak_balance = account.balance + capital_park_in_bank
                if daily_peak_balance > weekly_peak_balance:
                    weekly_peak_balance = daily_peak_balance
                with open(risk_data_file, 'w') as f:
                    f.write(f'{current_date},{daily_peak_balance:.2f},'
                        f'{weekly_peak_balance:.2f},{capital_park_in_bank:.2f}')

            # risk floor calculation can skip main loop and do every 30 seconds
            # possible that within 30 seconds a big move happened and reversed
            # but that would be caught by the trade risk and different stops
            # without the new daily risk floor being used for this edge case
            if not distributed_daily_risk:
                daily_risk_floor = (1 - daily_risk_percentage) * daily_peak_balance
                weekly_risk_floor = (1 - weekly_risk_percentage) * weekly_peak_balance
            else:
                # first check which trading session is the time now
                # then calculate risk floors to allocate risk capital
                current_time = datetime.now(timezone.utc)
                elapsed_trading_hours = (60 * current_time.hour + current_time.minute - \
                                        60 * trading_start_hour - trading_start_minute) / 60
                if elapsed_trading_hours < 0:
                    elapsed_trading_hours = 0 # handle case where session starting earlier
                limit_percentage = (elapsed_trading_hours + trading_hours_per_session) \
                                   // trading_hours_per_session / total_trading_sessions
                limit_percentage = min(limit_percentage, 1.0) # handle session ending later
                daily_risk_floor = (1 - limit_percentage * daily_risk_percentage) \
                                   * daily_peak_balance
                weekly_risk_floor = (1 - weekly_risk_percentage) * weekly_peak_balance

            # calculate and display trade size for next trade
            # accounting for remaining daily risk for next trade
            # calculate even when not displaying to place trades
            available_risk_capital = (account.equity + capital_park_in_bank) - \
                                        max(daily_risk_floor, weekly_risk_floor)
            trade_risk_capital = trade_risk_percentage * daily_peak_balance
            next_trade_size = trade_size_constant * (account.equity + capital_park_in_bank)
            # at this 30-second interval, update trade size more precisely
            # by considering whether available risk capital is enough
            if available_risk_capital <= 0:
                next_trade_size = 0
            elif available_risk_capital < trade_risk_capital:
                next_trade_size = next_trade_size * available_risk_capital / trade_risk_capital
            if default_trade_symbol != 'USTEC':
                next_trade_size = float(Decimal(str(next_trade_size)).quantize(Decimal('0.01')))
            else:
                next_trade_size = float(Decimal(str(next_trade_size)).quantize(Decimal('0.1')))
            if display_trade_size:
                trade_size_text = '\nSize:    ' + f'{Decimal(f'{next_trade_size:.2g}'):f}'
            else:
                trade_size_text = ''

            if not swing_trading_mode:
                trade_symbol_text = default_trade_symbol
            else:
                trade_symbol_text = 'SWING'
                # calculate remaining risk budget factoring all stop losses
                # formula would be balance - stop losses - weekly_risk_floor
                # fair assumption is that all positions have stop losses set
                total_stop_losses = 0
                positions = mt5.positions_get()
                if positions is None or len(positions) == 0:
                    pass
                else:
                    for pos in positions:
                        # need to address this edge case of no stop loss
                        # value will be wrong but better than no value
                        if pos.sl == 0:
                            pass
                        else:
                            position_stop_loss = abs(pos.price_open - pos.sl) * pos.volume
                            # special handling for forex symbols because 1 lot = 100000
                            # check for major forex pairs with USD, can add minors later
                            if pos.symbol in FOREX_PAIRS:
                                position_stop_loss *= 100000
                            total_stop_losses += position_stop_loss
                risk_budget_left = account.balance + capital_park_in_bank \
                                   - total_stop_losses - weekly_risk_floor
                trade_size_text = '\nBudget:  ' + f'{risk_budget_left:.2f}'

            if display_trend_bias:
                current_trend_bias = get_current_trend(default_trade_symbol)
                trend_bias_text = '\nBias:    ' + current_trend_bias + '\n'
                if show_auto_trade_debug_info and enable_auto_trade_entry_testing:
                    if default_trade_symbol not in total_continuous_candles:
                        total_continuous_candles[default_trade_symbol] = 0
                    if default_trade_symbol not in total_ema_continuous_candles:
                        ema_continous_candles_count = 0
                    else:
                        ema_continous_candles_count = \
                        total_ema_continuous_candles[default_trade_symbol]
                    if default_trade_symbol not in latest_trade_for_symbols:
                        latest_trade_for_symbols[default_trade_symbol] = 'Automated Trading'
                    if signal_to_execute:
                        signal_to_execute_text = ' ' + signal_to_execute
                    else:
                        signal_to_execute_text = ''
                    if volatile_markets:
                        volatility_description_text = 'High' 
                    elif very_quiet_markets:
                        volatility_description_text = 'Quiet'
                    else:
                        volatility_description_text = 'Normal'
                    if default_trade_symbol in key_levels_value_for_symbols:
                        key_levels_text = str(key_levels_value_for_symbols[default_trade_symbol])
                    else:
                        key_levels_text = '-'
                    snooze_minutes_left = max(0, \
                        round((symbol_snooze_time[selected_trade_symbol] - time.monotonic()) / 60))
                    long_snooze_minutes_left = max(0, \
                        round((symbol_in_explosive_snooze_time[selected_trade_symbol] - \
                        time.monotonic()) / 60))
                    if symbol_total_consecutive_losses[selected_trade_symbol] >= \
                    auto_conservative_threshold:
                        light_trading_enabled_text = '(25%' 
                    else:
                        light_trading_enabled_text = '(' + str(light_trading_enabled)[0]
                    light_trading_enabled_text += ', ' + \
                        str(symbol_total_consecutive_losses[selected_trade_symbol]) + ')'
                    if remote_enable_auto_trading:
                        engine_remotely_disabled_text = ''
                    else:
                        engine_remotely_disabled_text = '\n[AUTO-TRADING DISABLED]\n'
                    trend_bias_text += '\n[' + \
                    latest_trade_for_symbols[default_trade_symbol].upper(). \
                    replace('_', ' ').replace(' SETUP', ''). \
                    replace('EMA ', '').replace('SMA ', '').replace('MAJOR ', '') + \
                    signal_to_execute_text + ']\n' + \
                    'Momentum count:  (' + str(total_continuous_candles[default_trade_symbol]) + \
                    ', ' + str(ema_continous_candles_count) + ')\n' + 'Breakout loss:   ' + \
                    str(int(have_breakout_loss_recently[selected_trade_symbol])) + '\n' + \
                    'Rejection loss:  ' + str(symbol_consecutive_losses[selected_trade_symbol]) + \
                    '\nReverse signal:  (' + \
                    str(breakout_reverse_signals[selected_trade_symbol])[0] + ', ' + \
                    str(auto_trade_reverse_signals[selected_trade_symbol])[0] + ')\n' + \
                    'Snooze minutes:  (' + str(snooze_minutes_left) + ', ' + \
                    str(long_snooze_minutes_left) + ')\n' + \
                    'Light trading:   ' + light_trading_enabled_text + '\n' + \
                    'Volatility:      ' + volatility_description_text + '\n' + \
                    'Key level:       ' + key_levels_text + '\n' + \
                    engine_remotely_disabled_text
                    # '3EMA:  ' + \
                    # f'{current_emas_for_symbols[default_trade_symbol]['ema3']:.2f}' + '\n' + \
                    # '13EMA: ' + \
                    # f'{current_emas_for_symbols[default_trade_symbol]['ema13']:.2f}' + '\n' + \
                    # '44EMA: ' + \
                    # f'{current_emas_for_symbols[default_trade_symbol]['ema44']:.2f}' + '\n' + \
                    # '78EMA: ' + \
                    # f'{current_emas_for_symbols[default_trade_symbol]['ema78']:.2f}' + '\n' + \
                    # f'{previous_emas_for_symbols[default_trade_symbol]['ema3']:.2f}' + '\n' + \
                    # f'{previous_emas_for_symbols[default_trade_symbol]['ema13']:.2f}' + '\n' + \
                    # f'{previous_emas_for_symbols[default_trade_symbol]['ema44']:.2f}' + '\n' + \
                    # f'{previous_emas_for_symbols[default_trade_symbol]['ema78']:.2f}' + '\n'
            else:
                trend_bias_text = '\n'
            if display_max_balance:
                max_balance_text = '\nMaximum: ' + f'{daily_peak_balance:.2f}'
            else:
                max_balance_text = ''
            if display_balance:
                balance_text = '\nCurrent: ' + f'{account.balance + capital_park_in_bank:.2f}'
            else:
                balance_text = ''
            if display_equity:
                equity_text = '\nEquity:  ' + f'{account.equity + capital_park_in_bank:.2f}' 
            else:
                equity_text = ''
            pnl_text = '\nP&L:     ' + f'{account.profit:.2f}'
            
            # use special code to clear screen not slower OS I/O
            print('\033[H\033[J[Risk 13 x ' + trade_symbol_text + ']', \
                max_balance_text, balance_text, equity_text, pnl_text, \
                trade_size_text, trend_bias_text, force_refresh_msg)
            force_refresh_msg = ''

            if log_intraday_equity:
                with open('equity_curve.txt', mode='a', newline='') as f:
                    writer = csv.writer(f)
                    writer.writerow([
                        datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M:%S'), 
                        round(account.equity + capital_park_in_bank, 2)
                    ])

        # 8) check if trades exceeded trades risk limit
        # then flatten all open positions to force close
        # this effectively acts as stop loss at trade limit
        for trade_symbol in watchlist_symbols:
            positions = mt5.positions_get(symbol=trade_symbol[0])
            if positions is None or len(positions) == 0:
                pass
            else:
                symbol_total_profit = 0
                for pos in positions:
                   symbol_total_profit += pos.profit
                if symbol_total_profit < (-trade_risk_percentage * \
                cut_loss_multiplier * daily_peak_balance):
                    flatten_all_positions(trade_symbol[0])
                    print('[TRADE RISK EXCEEDED]')

        # 9) check if equity exceeded daily risk limit
        # then flatten all open positions if there is any
        if weekly_risk_floor > daily_risk_floor:
            if (account.equity + capital_park_in_bank) < weekly_risk_floor:
                flatten_all_positions()
                if not risk_exceeded_printed:
                    risk_exceeded_printed = True
                    print('[WEEKLY RISK EXCEEDED]')
        elif (account.equity + capital_park_in_bank) < daily_risk_floor:
            flatten_all_positions()
            if not risk_exceeded_printed:
                risk_exceeded_printed = True
                if distributed_daily_risk:
                    print('[SESSION RISK EXCEEDED]')
                else:
                    print('[DAILY RISK EXCEEDED]')

        # 10) breakeven and protective stops to limit loss and protect profit
        trade_risk_amount = trade_risk_percentage * daily_peak_balance
        for index, trade_symbol in enumerate(watchlist_symbols): 
            positions = mt5.positions_get(symbol=trade_symbol[0])

            if positions is None or len(positions) == 0:
                trade_peak_profit[index] = 0
            elif remote_enable_auto_trading:
                symbol_total_profit = 0
                for pos in positions:
                   symbol_total_profit += pos.profit
                if symbol_total_profit > trade_peak_profit[index]:
                    trade_peak_profit[index] = symbol_total_profit
                positions_already_flattened = False

                # breakeven stop handling exit after going below threshold
                if breakeven_stop and \
                (symbol_total_profit <= breakeven_cutout * trade_risk_amount) and \
                (trade_peak_profit[index] >= (breakeven_setting * trade_risk_amount)):
                    flatten_all_positions(trade_symbol[0])
                    positions_already_flattened = True
                    print('[BREAKEVEN TRIGGERED]')

                # profit stop handling except when symbol in explosive mode
                # or when there is a multiple reward profit taking mode
                if profit_stop and not positions_already_flattened and \
                not symbol_in_explosive_mode[index] and \
                symbol_profit_taking_multiple[index] == 0:
                    for threshold in profit_setting:
                        if (trade_peak_profit[index] >= (threshold * trade_risk_amount)) \
                        and (symbol_total_profit \
                        <= (profit_stop_percentage * threshold * trade_risk_amount)):
                            flatten_all_positions(trade_symbol[0])
                            positions_already_flattened = True
                            print(f'[{threshold}R STOP TRIGGERED]')
                            break

                # protective stop handling except when symbol in explosive mode
                # or when there is a multiple reward profit taking mode
                if protective_stop and not positions_already_flattened and \
                not symbol_in_explosive_mode[index] and \
                symbol_profit_taking_multiple[index] == 0:
                    for threshold in protective_setting:
                        if (trade_peak_profit[index] >= (threshold[0] * trade_risk_amount)) \
                        and (symbol_total_profit \
                        <= (trade_peak_profit[index] - (threshold[1] * trade_risk_amount))):
                            flatten_all_positions(trade_symbol[0])
                            positions_already_flattened = True
                            print(f'[{threshold[0]}R STOP TRIGGERED]')
                            break

                # handling for specific reward multiple profit taking mode thus
                # above profit and protective stops have skip condition if != 0
                # except when in explosive mode that will override as the exit
                if (profit_stop or protective_stop) and not positions_already_flattened and \
                not symbol_in_explosive_mode[index] and symbol_profit_taking_multiple[index] != 0:
                    if symbol_total_profit >= \
                    symbol_profit_taking_multiple[index] * trade_risk_amount:
                        flatten_all_positions(trade_symbol[0])
                        positions_already_flattened = True
                        print(f'[{symbol_profit_taking_multiple[index]}R STOP TRIGGERED]')
                        # the profit taking mode will be reset at P&L accounting section

                # profit and protective stops explosive mode handling exit on losing 13ema
                # use tick data from the start of while loop to efficiently and quickly exit
                # low negligible risk of race condition of terminating condition before here
                if symbol_in_explosive_mode[index] and \
                (profit_stop or protective_stop) and not positions_already_flattened:
                    if symbol_in_explosive_direction[index] == 'UP' and \
                    tick.bid < current_emas_for_symbols[trade_symbol[0]]['ema13']:
                        flatten_all_positions(trade_symbol[0])
                        positions_already_flattened = True
                        print('[EXPLOSIVE STOP TRIGGERED]')
                    elif symbol_in_explosive_direction[index] == 'DOWN' and \
                    tick.ask > current_emas_for_symbols[trade_symbol[0]]['ema13']:
                        flatten_all_positions(trade_symbol[0])
                        positions_already_flattened = True
                        print('[EXPLOSIVE STOP TRIGGERED]')

        # 11) handle trade entry detection and followup actions
        if enable_auto_trade_entry_testing:
            tick = mt5.symbol_info_tick(default_trade_symbol)
            current_entry_bucket = int(tick.time) // \
                trend_bias_timeframes[selected_trade_timeframe][2]

            # skip first pass to generate previous period EMAs data
            if last_entry_checked_bucket == -1:
                last_entry_checked_bucket = current_entry_bucket

            # the added condition on second line to solve race condition
            # (need EMAs and Bollinger update first for signal and sizing)
            if current_entry_bucket != last_entry_checked_bucket and \
            current_entry_bucket <= last_emas_checked_bucket:
                last_entry_checked_bucket = current_entry_bucket

                # fetch latest candles = previous previous closed candle,
                # previous closed candle, and current unclosed candle
                # to be used in various functions in this section
                latest_candles = mt5.copy_rates_from_pos(default_trade_symbol, \
                    trend_bias_timeframes[selected_trade_timeframe][1], 0, 3)
                if latest_candles is not None and len(latest_candles) == 3:
                    if latest_candles[0][0] > latest_candles[-1][0]:
                        latest_candles = latest_candles[::-1]

                # counting for momentum candles before if block because
                # the counting should continue even with open position
                momentum_count(default_trade_symbol)

                # detection for rejection here for major continuation setup
                major_rejection_check(default_trade_symbol, selected_trade_symbol)

                positions = mt5.positions_get(symbol=default_trade_symbol)
                if (positions is None or len(positions) == 0) and remote_enable_auto_trading:

                    # if no position when state has position means position closed
                    # thus collect P&L data for auto-trading heuristics input
                    # as well as managing drawdown using betting strategy
                    # mt5-mac package has history function but doesn't work
                    if trade_position_open[selected_trade_symbol]:
                        trade_position_open[selected_trade_symbol] = False
                        # reset the reward multiple profit taking mode here because
                        # an exit could be by profit or cut loss or breakeven stop
                        # reaching here means that the position has already closed
                        symbol_profit_taking_multiple[selected_trade_symbol] = 0

                        account = mt5.account_info() # positions might cut from earlier call
                        account_balance_history[selected_trade_symbol].append(account.balance)
                        closed_trade_pnl = account_balance_history[selected_trade_symbol][-1] \
                            - account_balance_history[selected_trade_symbol][-2]

                        # switch to and stay on light trading on a loss and revert to
                        # normal sizing on a win because wins and losses tend to cluster
                        # depending on the prevailing market conditions and trading approach
                        # this would minimise losses on losing streaks while reverting to
                        # normal sizing on winning to get asymmetrical risk-adjusted return
                        if auto_dynamic_light_trading:
                            if closed_trade_pnl < 0:
                                if not light_trading_enabled:
                                    flip_light_trading_mode()
                            elif closed_trade_pnl > 0:
                                if revert_size_over_two_steps:
                                    if symbol_total_consecutive_losses[selected_trade_symbol] >= \
                                    auto_conservative_snooze_threshold:
                                        # let conservative trading revert 1/2 sizing first
                                        # and let light trading revert on a win later on
                                        pass
                                    else:
                                        if light_trading_enabled:
                                            flip_light_trading_mode()
                                else:
                                    if light_trading_enabled:
                                        flip_light_trading_mode()
                            else:
                                # breakeven retain status quo
                                pass

                        # further downsizing on losing streak when hit specific threshold
                        if auto_conservative_trading_enabled:
                            if closed_trade_pnl < 0:
                                symbol_total_consecutive_losses[selected_trade_symbol] += 1
                                # downsize trade position when hit losing streak threshold
                                if symbol_total_consecutive_losses[selected_trade_symbol] == \
                                auto_conservative_threshold:
                                    trade_risk_percentage /= 2
                                    trade_size_constant /= 2
                                    update_next_trade_size()
                                # further drawdown measure snoozing after specific losing streak
                                # this condition happen only once and then be reset to 0 or +1
                                if auto_conservative_snooze_enabled:
                                    # check no remainder for multiple for eg 6 losses twice
                                    # above has increment by 1 so it won't be 0 % threshold
                                    if (symbol_total_consecutive_losses[selected_trade_symbol] % \
                                    auto_conservative_snooze_threshold) == 0:
                                        symbol_in_explosive_snooze_time[selected_trade_symbol] = \
                                            time.monotonic() + explosive_mode_snooze_delay
                            elif closed_trade_pnl > 0:
                                # revert trade size when profitable trade break losing streak
                                if symbol_total_consecutive_losses[selected_trade_symbol] >= \
                                auto_conservative_threshold:
                                    trade_risk_percentage *= 2
                                    trade_size_constant *= 2
                                    update_next_trade_size()
                                symbol_total_consecutive_losses[selected_trade_symbol] = 0
                            else:
                                pass

                        # evaluate flipping and snoozing only for ema_rejection_setup()
                        # and possibly key_levels_setup() as both are based on same concept
                        # for other setups remove the account balance history added in
                        if latest_trade_for_symbols[default_trade_symbol] not in \
                        ['ema_rejection_setup']:
                            account_balance_history[selected_trade_symbol].pop()
                            # below block is specifically for ema_breakout_setup
                            # to skip a breakout trade after a losing breakout trade
                            # because the chance of a failure is higher than normal
                            # this reduces cost by averting a likely losing trade
                            # also apply this to sma_reversion_setup() to avoid
                            # reopening the same setup trades on a losing bias
                            # if reversion cannot work, breakout might not work?
                            # intention is to throttle potential losing streaks
                            # latest is snoozing only for sma_reversion_setup()
                            # to favour capturing more profits on a trending run
                            if latest_trade_for_symbols[default_trade_symbol] in \
                            ['ema_breakout_setup', 'sma_reversion_setup']:
                                breakout_trade_pnl = account.balance - \
                                    breakout_pre_trade_balance[selected_trade_symbol]
                                if breakout_loss_cooldown_enabled and (breakout_trade_pnl < 0):
                                    have_breakout_loss_recently[selected_trade_symbol] = True
                                    breakout_reverse_signals[selected_trade_symbol] = \
                                        not breakout_reverse_signals[selected_trade_symbol]

                        # below block is for ema_rejection_setup() and possibly key_levels_setup()
                        # to reverse trade signals accordingly in an attempt to align with market
                        # heuristics-based switching by checking if algo mismatches market state
                        # the account balance history and clean-up is handled out of below block
                        # in case there are future heuristic logic to be applied to the dataset
                        else:
                            # remove account balance history record for any other setups
                            # to not mess up losses tracking for ema_rejection_setup()
                            if latest_trade_for_symbols[default_trade_symbol] not in \
                            ['ema_rejection_setup']:
                                account_balance_history[selected_trade_symbol].pop()
                            # else apply switching of direction for ema_rejection_setup()
                            # heuristics logic to decide whether to flip trading strategy
                            elif auto_trade_heuristics_switch and closed_trade_pnl < 0:
                                consecutive_losses = 0
                                for n in range(auto_trade_heuristics_lookback):
                                    if len(account_balance_history[selected_trade_symbol])>(n+1):
                                        if (account_balance_history[selected_trade_symbol][-1-n] \
                                        - account_balance_history[selected_trade_symbol][-2-n])<0:
                                            consecutive_losses += 1
                                if consecutive_losses == auto_trade_heuristics_lookback:
                                    # reverse trade strategy and reset account balance history
                                    # need reset for symbol to restart counting consecutive losses
                                    auto_trade_reverse_signals[selected_trade_symbol] = \
                                        not auto_trade_reverse_signals[selected_trade_symbol]
                                    account_balance_history[selected_trade_symbol] = []
                            else:
                                account_balance_history[selected_trade_symbol] = []

                            # snoozing for ema_rejection_setup(), key_levels_setup() is disabled.
                            # there is no need to check from the list but future-proofing here
                            if auto_trade_snooze_enabled and \
                            latest_trade_for_symbols[default_trade_symbol] in \
                            ['ema_rejection_setup']:
                                if closed_trade_pnl < 0:
                                    symbol_consecutive_losses[selected_trade_symbol] += 1
                                else:
                                    symbol_consecutive_losses[selected_trade_symbol] = 0
                                if symbol_consecutive_losses[selected_trade_symbol] == \
                                auto_trade_snooze_threshold:
                                    symbol_snooze_time[selected_trade_symbol] = \
                                        time.monotonic() + \
                                        auto_trade_snooze_seed_delay[selected_trade_symbol]
                                    # double snooze time on each new set of 3 straight losses
                                    # this is fluid and could be adjusted to some other factor
                                    auto_trade_snooze_seed_delay[selected_trade_symbol] *= 2
                                    symbol_consecutive_losses[selected_trade_symbol] = 0

                        # remove the impact of position closure for symbol on other symbols
                        # also remove impact for current symbol unless it is setup to track
                        for symbol in range(len(watchlist_symbols)):
                            if symbol == selected_trade_symbol and \
                            latest_trade_for_symbols[default_trade_symbol] in \
                            ['ema_rejection_setup']:
                                pass # skip current selected symbol in-scope setup
                            else:
                                temp_balance_list = []
                                for n in range(auto_trade_heuristics_lookback + 1):
                                    if account_balance_history[symbol]:
                                        temp_balance_list.append(\
                                            account_balance_history[symbol].pop() \
                                                + closed_trade_pnl)
                                for n in range(auto_trade_heuristics_lookback + 1):
                                    if temp_balance_list:
                                        account_balance_history[symbol].append(\
                                            temp_balance_list.pop())

                    # now do trade signal checks, sanity checks, execution and logging
                    # signal_to_execute and entry_cut_loss_multiplier are defined
                    # independently for potential granular control of the setups
                    # if no need for customisation can define at the top in future

                    # run the key line detection here instead of at the end for first run
                    # otherwise it will not detect on initial candle from the missing data
                    if symbol not in key_levels_value_for_symbols:
                        key_levels_setup(default_trade_symbol)

                    # check if price is nearby key level where choppiness is more likely
                    # and use that as a filter against opening trades to avoid whipsaw
                    market_in_potential_whipsaw_range = \
                        price_in_whipsaw_range(default_trade_symbol)

                    # from some trade samples for 1-min timeframe
                    # winning trades do not need more than this SL
                    # try reducing to save cost on losing trades
                    # set back to 1.0 from 5-min trade data
                    empirical_cut_loss_multiplier = 1.0

                    # archive out the original first step on sma_reversion_setup()
                    # because this setup is countertrend and its expectancy is bad
                    # first, check mean reversion setup to avoid entering extremes
                    # trade_entry_signal = sma_reversion_setup(default_trade_symbol)
                    # if trade_entry_signal != 'WAIT':
                    #     latest_trade_for_symbols[default_trade_symbol] = 'sma_reversion_setup'
                    #     signal_to_execute = trade_entry_signal
                    #     entry_cut_loss_multiplier = empirical_cut_loss_multiplier

                    # first, check for the uncommon major_continuation_setup() with
                    # rejection of major levels followed by snapback to another level
                    trade_entry_signal = \
                        major_continuation_setup(default_trade_symbol, selected_trade_symbol)
                    # only do sanity check on risky candles but not whipsaw range
                    # this setup aims to clear the whipsaw range if it is present
                    if previous_candles_are_risky(default_trade_symbol, trade_entry_signal):
                        trade_entry_signal = 'WAIT'
                    if trade_entry_signal != 'WAIT':
                        latest_trade_for_symbols[default_trade_symbol] = 'major_continuation_setup'
                        signal_to_execute = trade_entry_signal
                        # don't reduce cutloss for +5R target
                        entry_cut_loss_multiplier = 1.0
                    else:
                        # second, check for momentum using momentum_setup() for signal
                        # this setup detects a strong directional trend to trade it
                        # but it is still too choppy and not having good expectancy
                        # so skip this setup while continue to track its metrics
                        trade_entry_signal = momentum_setup(default_trade_symbol)
                        # if market_in_potential_whipsaw_range or \
                        # previous_candles_are_risky(default_trade_symbol, trade_entry_signal):
                        #     trade_entry_signal = 'WAIT'
                        if trade_entry_signal != 'WAIT':
                            latest_trade_for_symbols[default_trade_symbol] = 'momentum_setup'
                            signal_to_execute = trade_entry_signal
                            entry_cut_loss_multiplier = empirical_cut_loss_multiplier
                        else:
                            # third, check the smaller period ema_breakout_setup() for signal
                            # this setup detects trend continuation post ema_rejection_setup()
                            trade_entry_signal = ema_breakout_setup(default_trade_symbol)
                            # lookahead reversing signal when algo mismatches market
                            # before running through trade filter for risky entry
                            if breakout_reverse_signals[selected_trade_symbol]:
                                if trade_entry_signal == 'BUY':
                                    adjusted_trade_entry_signal = 'SELL'
                                elif trade_entry_signal == 'SELL':
                                    adjusted_trade_entry_signal = 'BUY'
                                elif trade_entry_signal == 'WAIT':
                                    adjusted_trade_entry_signal = 'WAIT'
                            else:
                                adjusted_trade_entry_signal = trade_entry_signal
                            if market_in_potential_whipsaw_range or \
                            previous_candles_are_risky(default_trade_symbol, \
                            adjusted_trade_entry_signal):
                                trade_entry_signal = 'WAIT'
                            if trade_entry_signal != 'WAIT':
                                latest_trade_for_symbols[default_trade_symbol] = \
                                    'ema_breakout_setup'
                                signal_to_execute = adjusted_trade_entry_signal
                                entry_cut_loss_multiplier = empirical_cut_loss_multiplier
                            else:
                                # fourth, check bigger period ema_rejection_setup() for signal
                                # this setup detects the start of a new trend or continuation
                                trade_entry_signal = ema_rejection_setup(default_trade_symbol)
                                # lookahead reversing signal when algo mismatches market
                                # before running through trade filter for risky entry
                                if auto_trade_reverse_signals[selected_trade_symbol]:
                                    if trade_entry_signal == 'BUY':
                                        adjusted_trade_entry_signal = 'SELL'
                                    elif trade_entry_signal == 'SELL':
                                        adjusted_trade_entry_signal = 'BUY'
                                    elif trade_entry_signal == 'WAIT':
                                        adjusted_trade_entry_signal = 'WAIT'
                                else:
                                    adjusted_trade_entry_signal = trade_entry_signal
                                if market_in_potential_whipsaw_range or \
                                previous_candles_are_risky(default_trade_symbol, \
                                adjusted_trade_entry_signal):
                                    trade_entry_signal = 'WAIT'
                                if trade_entry_signal != 'WAIT':
                                    latest_trade_for_symbols[default_trade_symbol] = \
                                        'ema_rejection_setup'
                                    signal_to_execute = adjusted_trade_entry_signal
                                    entry_cut_loss_multiplier = \
                                        empirical_cut_loss_multiplier
                                elif False:
                                    # disabled. this setup does not seem to have an edge,
                                    # need additional filters and conditions before enabling
                                    # fifth, check horizontal key levels with key_levels_setup()
                                    # that setup detects price moving between key price levels
                                    trade_entry_signal = \
                                        key_levels_setup(default_trade_symbol)
                                    if trade_entry_signal != 'WAIT':
                                        latest_trade_for_symbols[default_trade_symbol] = \
                                            'key_levels_setup'
                                        signal_to_execute = trade_entry_signal
                                        entry_cut_loss_multiplier = \
                                            empirical_cut_loss_multiplier

                    if trade_entry_signal != 'WAIT':
                        # check if valid trading window for symbol and if still
                        # in post explosive mode or deep drawdown snooze period
                        if enable_auto_trade_place_trades and \
                        valid_trading_window(default_trade_symbol) and \
                        time.monotonic() > symbol_in_explosive_snooze_time[selected_trade_symbol]:
                            # sanity check on distributed daily risk limit
                            # or weekly risk limit whichever is higher
                            if weekly_risk_floor > daily_risk_floor:
                                current_risk_floor = weekly_risk_floor
                            else:
                                current_risk_floor = daily_risk_floor

                            # basic check on account balance if 2x of stop loss (to inc margin)
                            # don't factor cut_loss_multiplier to get more conservative value
                            # use min amount fallback in account to prevent denial of service
                            # also use equity value to factor in other symbols losing positions
                            account = mt5.account_info() # positions might cut from earlier call
                            if ((account.equity + capital_park_in_bank) > current_risk_floor) and \
                            (account.equity > (2 * trade_risk_percentage * daily_peak_balance)) \
                            and (account.equity > account_autotrade_minimum_balance):
                                lot_size = next_trade_size
                                open_new_trade(default_trade_symbol, signal_to_execute, \
                                    lot_size, sl_pips=default_stop_loss_pips * \
                                    cut_loss_multiplier * entry_cut_loss_multiplier)
                                print('[' + signal_to_execute + ' ORDER SENT]')
                                # make initial baseline reference for account balance
                                # if there isn't any reference from an earlier trade
                                # for ema_rejection_setup() and key_levels_setup()
                                if len(account_balance_history[selected_trade_symbol]) == 0:
                                    account_balance_history[selected_trade_symbol].\
                                        append(account.balance)
                                # make initial baseline reference for cooldown setup(s)
                                if latest_trade_for_symbols[default_trade_symbol] in \
                                ['ema_breakout_setup', 'sma_reversion_setup']:
                                    breakout_pre_trade_balance[selected_trade_symbol] = \
                                        account.balance
                                # initiate special exit mode for major continuation setup
                                if latest_trade_for_symbols[default_trade_symbol] == \
                                'major_continuation_setup':
                                    symbol_profit_taking_multiple[selected_trade_symbol] = \
                                        major_continuation_r_multiple
                                trade_position_open[selected_trade_symbol] = True

                        if log_auto_trade_signals:
                            with open('entry_signals.txt', mode='a', newline='') as f:
                                writer = csv.writer(f)
                                writer.writerow([(datetime.now(timezone.utc) + \
                                timedelta(hours=2)).strftime('%Y-%m-%d %H:%M:%S'),
                                trade_entry_signal,signal_to_execute,
                                latest_trade_for_symbols[default_trade_symbol]])

                # this setup has no edge but maybe its output
                # can be used as filter for other in-use setups
                # do call here after above trade signal and entry
                # to not add delay to above critical processes
                # lagging 1 cycle is ok for key line value
                key_levels_setup(default_trade_symbol)

                # at every timeframe period check for remote instruction
                # can be any public website URL, in this case GitHub gist
                # this allows risk engine to run and be controlled remotely
                # for example to pause and continue for a special reason
                if enable_remote_instruction:
                    Thread(target=read_remote_instruction, args=[remote_instruction_url]).start()

        # 12) handle pre-defined keys to place or close trades
        # will wait up to polling_period_in_sec delay but
        # immediately execute on keypress detected
        if enable_keys_to_trade:
            if platform.system() == 'Darwin':
                key_ready, _, _ = select.select([sys.stdin], [], [], polling_period_in_sec)
            elif platform.system() == 'Windows':
                key_ready = msvcrt.kbhit()
            else:
                key_ready = False

            if key_ready:
                if platform.system() == 'Darwin':
                    key_pressed = sys.stdin.read(1)
                    if key_pressed == '\x1b':
                        # clears extra character for special key like arrows
                        while select.select([sys.stdin], [], [], 0.01)[0]:
                            sys.stdin.read(1)
                        key_pressed = 'q'
                    else:
                        key_pressed = key_pressed.lower()
                elif platform.system() == 'Windows':
                    key_pressed = msvcrt.getch()
                    # clears extra character for special key like arrows
                    if key_pressed in (b'\x00', b'\xe0'):
                        msvcrt.getch()
                        key_pressed = 'q'
                    else:
                        key_pressed = key_pressed.decode().lower()

                lot_size = next_trade_size 

                if key_pressed == 'x':
                    flatten_all_positions()
                    print('[CLOSE ORDER SENT]')

                elif key_pressed == 'n':
                    flatten_all_positions(default_trade_symbol)
                    print('[CLOSE ORDER SENT]')

                elif key_pressed == 'j':
                    positions = mt5.positions_get(symbol=default_trade_symbol)
                    if positions is None or len(positions) == 0:
                        print('[NOTHING TO FLIP]')
                    elif block_countertrend_trades:
                        tick = mt5.symbol_info_tick(default_trade_symbol)
                        current_emas_for_symbols[default_trade_symbol] = \
                            ema_engine[default_trade_symbol].fast_live_only(tick.bid)
                        current_trend_bias = get_current_trend(default_trade_symbol)
                        if positions[0].type == mt5.POSITION_TYPE_BUY:
                            trade_direction = 'SELL'
                        else:
                            trade_direction = 'BUY'
                        if (trade_direction == 'BUY' and current_trend_bias == 'BULLISH') or \
                            (trade_direction == 'SELL' and current_trend_bias == 'BEARISH'):
                            flatten_all_positions(default_trade_symbol)
                            # reset or new position can close right away
                            trade_peak_profit[selected_trade_symbol] = 0
                            open_new_trade(default_trade_symbol, trade_direction, lot_size, \
                                sl_pips=default_stop_loss_pips * cut_loss_multiplier)
                            print('[FLIP ORDER SENT]') 
                        else:
                            print('[FLIP AGAINST BIAS]')
                    else:
                        flatten_all_positions(default_trade_symbol)
                        # reset or new position can close right away
                        trade_peak_profit[selected_trade_symbol] = 0
                        if positions[0].type == mt5.POSITION_TYPE_BUY:
                            trade_direction = 'SELL'
                        else:
                            trade_direction = 'BUY'
                        open_new_trade(default_trade_symbol, trade_direction, lot_size, \
                            sl_pips=default_stop_loss_pips * cut_loss_multiplier)
                        print('[FLIP ORDER SENT]')

                elif key_pressed == 'h':
                    positions = mt5.positions_get(symbol=default_trade_symbol)
                    if positions is None or len(positions) == 0:
                        pass
                    else:
                        least_profitable_profit = None
                        least_profitable_position = None
                        for pos in positions:
                            if least_profitable_position is None:
                                least_profitable_profit = pos.profit
                                least_profitable_position = pos
                            elif pos.profit < least_profitable_profit:
                                least_profitable_profit = pos.profit
                                least_profitable_position = pos
                        if least_profitable_position.type == mt5.POSITION_TYPE_BUY:
                            trade_type = mt5.ORDER_TYPE_SELL
                            price = mt5.symbol_info_tick(least_profitable_position.symbol).bid
                        else:
                            trade_type = mt5.ORDER_TYPE_BUY
                            price = mt5.symbol_info_tick(least_profitable_position.symbol).ask
                        close_payload = {
                            'action': mt5.TRADE_ACTION_DEAL,
                            'symbol': least_profitable_position.symbol,
                            'volume': least_profitable_position.volume,
                            'type': trade_type,
                            'position': least_profitable_position.ticket,
                            'price': price,
                            'deviation': 30,
                            'magic': 999999,
                            'type_time': mt5.ORDER_TIME_GTC,
                            'type_filling': mt5.ORDER_FILLING_IOC,
                        }
                        result = mt5.order_send(close_payload)
                    print('[UNWIND ORDER SENT]')

                elif key_pressed == 'b':
                    positions = mt5.positions_get(symbol=default_trade_symbol)
                    if disable_adding_trades and not (positions is None or len(positions) == 0):
                        print('[NO ADDING TRADES]')
                    elif block_countertrend_trades:
                        tick = mt5.symbol_info_tick(default_trade_symbol)
                        current_emas_for_symbols[default_trade_symbol] = \
                            ema_engine[default_trade_symbol].fast_live_only(tick.bid)
                        if get_current_trend(default_trade_symbol) == 'BULLISH':
                            open_new_trade(default_trade_symbol, 'BUY', lot_size, \
                                sl_pips=default_stop_loss_pips * cut_loss_multiplier)
                            print('[BUY ORDER SENT]')
                        else:
                            print('[BIAS NOT BULLISH]')
                    else:
                        open_new_trade(default_trade_symbol, 'BUY', lot_size, \
                            sl_pips=default_stop_loss_pips * cut_loss_multiplier)
                        print('[BUY ORDER SENT]')

                elif key_pressed == 'm':
                    positions = mt5.positions_get(symbol=default_trade_symbol)
                    if disable_adding_trades and not (positions is None or len(positions) == 0):
                        print('[NO ADDING TRADES]')
                    elif block_countertrend_trades:
                        tick = mt5.symbol_info_tick(default_trade_symbol)
                        current_emas_for_symbols[default_trade_symbol] = \
                            ema_engine[default_trade_symbol].fast_live_only(tick.bid)
                        if get_current_trend(default_trade_symbol) == 'BEARISH':
                            open_new_trade(default_trade_symbol, 'SELL', lot_size, \
                                sl_pips=default_stop_loss_pips * cut_loss_multiplier)
                            print('[SELL ORDER SENT]')
                        else:
                            print('[BIAS NOT BEARISH]')
                    else:   
                        open_new_trade(default_trade_symbol, 'SELL', lot_size, \
                            sl_pips=default_stop_loss_pips * cut_loss_multiplier)
                        print('[SELL ORDER SENT]')

                elif key_pressed.isdigit():
                    if len(watchlist_symbols) > int(key_pressed):
                        selected_trade_symbol = int(key_pressed)
                        default_trade_symbol = watchlist_symbols[selected_trade_symbol][0]
                        trade_size_constant = watchlist_symbols[selected_trade_symbol][1]
                        default_stop_loss_pips = watchlist_symbols[selected_trade_symbol][2]
                        if micro_trading_enabled:
                            trade_size_constant /= 10
                        elif light_trading_enabled:
                            trade_size_constant /= 2
                        # only need force refresh at this branch because trade size calculation
                        # is done in the subloop and needs to recalculate base on new symbol
                        force_refresh_msg = '\n[' + default_trade_symbol + ' SELECTED]'
                        force_subloop_refresh = True
                        if default_trade_symbol not in ema_engine:
                            ema_engine[default_trade_symbol] = \
                                FastEMAEngine(default_trade_symbol, \
                                trend_bias_timeframes[selected_trade_timeframe][1], \
                                tf_seconds=trend_bias_timeframes[selected_trade_timeframe][2])
                        last_emas_checked_bucket = -1
                    else:
                        print('[SYMBOL UNDEFINED]')

                elif key_pressed == ',':
                    cut_loss_multiplier = 0.25
                    print('[25% CUTLOSS SET]')
                elif key_pressed == '.':
                    cut_loss_multiplier = 0.50
                    print('[50% CUTLOSS SET]')
                elif key_pressed == '/':
                    cut_loss_multiplier = 1.00
                    print('[100% CUTLOSS SET]')

                elif key_pressed == 'k':
                    if protective_stop or profit_stop:
                        protective_stop = False
                        profit_stop = False
                        print('[TRAILING STOPS OFF]')
                    else:
                        protective_stop = True
                        profit_stop = True
                        print('[TRAILING STOPS ON]')

            # need to explicitly delay for Windows because input system
            # does not pause to read input up until certain duration
            if platform.system() == 'Windows':
                time.sleep(polling_period_in_sec)

        else: 
            # delay anyway avoid useless computation cycles
            time.sleep(polling_period_in_sec)

except KeyboardInterrupt:
    # graceful exit for Control+C to kill risk engine process
    pass

finally:
    # 13) terminate engine process by sending shutdown to MT5
    # clear screen and resize back terminal window if needed
    sys.stdout.write("\033[H\033[2J\033[3J")
    sys.stdout.flush()
    if resize_terminal_window and \
    platform.system() == 'Darwin':
        sys.stdout.write(f'\x1b[8;{original_term_size.lines};{original_term_size.columns}t')
        sys.stdout.flush()        
    mt5.shutdown()

    # store market state for continuity on restarting engine
    # for eg when upgrading to a new version of risk engine
    # otherwise will either lose state or need to manually
    # edit risk engine script with the various variables
    if default_trade_symbol in total_continuous_candles:
        total_continuous_candles_text = str(total_continuous_candles[default_trade_symbol])
    else:
        # store this as 0 if uninitialised
        total_continuous_candles_text = '0'
    if default_trade_symbol in total_ema_continuous_candles:
        total_ema_continuous_candles_text = str(total_ema_continuous_candles[default_trade_symbol])
    else:
        # need to store as NULL because this state need
        # to differentiate between uninitialised and 0
        total_ema_continuous_candles_text = 'NULL'

    with open(market_state_file, 'w') as f:
        f.write(str(auto_trade_reverse_signals[selected_trade_symbol]) + ',' + \
                str(symbol_consecutive_losses[selected_trade_symbol]) + ',' + \
                str(have_breakout_loss_recently[selected_trade_symbol]) + ',' + \
                str(breakout_reverse_signals[selected_trade_symbol]) + ',' + \
                str(symbol_snooze_time[selected_trade_symbol]) + ',' + \
                str(auto_trade_snooze_seed_delay[selected_trade_symbol]) + ',' + \
                total_continuous_candles_text + ',' + \
                total_ema_continuous_candles_text + ',' + \
                str(light_trading_enabled) + ',' + \
                str(symbol_total_consecutive_losses[selected_trade_symbol]) + ',' + \
                str(symbol_in_explosive_snooze_time[selected_trade_symbol]))
 
