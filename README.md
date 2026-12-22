## Risk 13 Intraday Risk Engine

This repo is an intraday risk engine to assist me with risk management for quantitative and discretionary manual trading.

The Python package [mt5-mac](https://pypi.org/project/mt5-mac) is used to communicate with MetaTrader 5 running on my MacBook through Wine wrapper. I've also updated the risk engine to work on Windows because I want to run it 24/7 on the cloud on Windows VPS. You can see source code for the risk engine at [risk_engine.py](https://github.com/street13capital/mt5_mac/blob/main/risk_engine.py) with its various parameters.

**VERY IMPORTANT** - experimental auto trading is by default [enabled under testing](https://github.com/street13capital/risk13/issues/1). **NOT for production use at all.** Set enable_auto_trade_entry_testing and enable_auto_trade_place_trades to False before trying the risk engine, or it'll open real BTCUSD trades with the capital in your MT5 brokerage account.

### Features of the risk engine

|Risk Management|Description|
|:--------------|:----------|
|automated cut loss |cut open positions if unrealised loss exceeds trade risk limit|
|distributed daily risk|setting to spread risk over different trading sessions in the day|
|trailing daily risk|close positions if exceed daily risk limit marked to peak balance|
|trailing weekly risk|close positions if exceed weekly risk limit marked to peak balance|
|trend guardrail|block opening trades against trend bias on chosen timeframe|
|disable adding|default setting to limit risk by not allowing adding to position|
|tighter cut loss|optional setting to cut at 38.2% of trade risk instead of full risk|
|dynamic sizing|setting to auto 1/2 size on a loss and 1/4 size on 5 straight losses|
|volatility sizing|setting to auto-size trade and stop loss base on market volatility|
|range multiplier|setting to adjust trade size and stop loss for unusual volatility|
|next trade size|show next trade size accounting for remaining daily risk limit|
|swing budget|show risk budget in swing trading mode, factoring stop losses|


|Trade Management|Description|
|:---------------|:----------|
|breakeven stop|get out of trades if they hit +0.382R and breakeven test failed|
|profit target stops|option to lock profits if price reverses below +0.618R, +0.786R|
|protective stops|tighten stop progressively at +0.618R, +1.0R, +2.0R, +4.0R|
|multiple positions|stops and risk limits work for multiple concurrent symbols|
|experimental entry|enabled trading auto-entry under testing not for real use|

|Order Management|Description|
|:---------------|:----------|
|watchlist support|define trade symbols with their lot size and stop loss points|
|default symbols|parameters defined for BTCUSD, EURUSD, XAUUSD, USTEC|
|intraday bias|show bias bullish, bearish, choppy for 1/5/30-min timeframes|
|order shortcuts|send buy, close, sell auto-sized orders with 'b', 'n', 'm' keys|
|cut % shortcut|set cut loss to 25%, 50%, 100% of trade risk with ',./' keys|
|flip shortcut|reverse trade direction using the default risk sizing with 'j' key|
|on/off stops|on/off profit and protective stops with 'k' key (breakeven intact)|
|unwind shortcut|unwind least profitable position top of trade stack with 'h' key|
|flatten shortcut|emergency flattening of all positions with 'x' key (be careful)|

|Other Features|Description|
|:-------------|:----------|
|outside capital|allow risk calculations where not all capital is in MT5 account|
|equity curve|option to log intraday equity for live viewing or EOD review|
|hide balance|option to hide max balance, balance and equity for focus|
|swing trading|swing trading mode where only weekly risk limit is imposed|
|micro trading|option to trade at 1/10 size for testing and development|
|light trading|option to trade at 1/2 size for testing and development|
|anti-sleep|prevent laptop sleeping while running, display will go off|
|easy update|run with -update argument to download the latest version|

### Sample output of risk engine

```
[Risk 13 x EURUSD]
Maximum: 12346.56
Current: 11776.42
Equity:  11686.11
P&L:     -90.31
Size:    3.0
Bias:    BULLISH
```

### Sample intraday equity curve

![equity_curve.png](https://raw.githubusercontent.com/street13capital/risk13/master/archive/equity_curve.png)

### Sample of mt5-mac package

For the mt5-mac package, some minor modifications have to be made to work on my laptop and the mt5_mac folder has the modified package. You can find out more about mt5-mac package here [pypi.org/project/mt5-mac](https://pypi.org/project/mt5-mac). The package links to dead URLs on GitHub and the author's email is invalid too, not sure why.

Below is a minimal demo script to initialise, get account info, and end execution.

```py
import mt5_mac as mt5

# this windows_terminal_path assignment is needed to make it work
windows_terminal_path = "C:/Program Files/MetaTrader 5/terminal64.exe"

mt5.initialize(path=windows_terminal_path)
mt5.login(1234567, "password", "server")

print(mt5.account_info())
# do whatever work needed to be done here
# API at https://pypi.org/project/mt5-mac/

mt5.shutdown()
```
