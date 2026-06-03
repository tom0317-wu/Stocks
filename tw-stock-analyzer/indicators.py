# -*- coding: utf-8 -*-
"""技術指標計算（純 Python，無第三方套件）。

輸入皆為「由舊到新」排序的數值序列（收盤價 closes、最高 highs、最低 lows）。
回傳的指標序列長度與輸入相同，無法計算的位置以 None 補。
"""


def sma(values, period):
    """簡單移動平均。回傳與 values 等長的序列，前段不足者為 None。"""
    out = [None] * len(values)
    if period <= 0:
        return out
    s = 0.0
    for i, v in enumerate(values):
        s += v
        if i >= period:
            s -= values[i - period]
        if i >= period - 1:
            out[i] = round(s / period, 2)
    return out


def ema_series(values, period):
    """指數移動平均，回傳與 values 等長序列（從第一筆開始即有值）。"""
    out = [None] * len(values)
    if not values:
        return out
    k = 2.0 / (period + 1)
    prev = values[0]
    out[0] = prev
    for i in range(1, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def kd(closes, highs, lows, period=9, k_smooth=3, d_smooth=3):
    """KD 隨機指標。回傳 (k_list, d_list)，與輸入等長，前段為 None。

    採台股常見演算法：RSV 後以 1/3 平滑（k_smooth=d_smooth=3 等同權重 1/3）。
    """
    n = len(closes)
    k_list = [None] * n
    d_list = [None] * n
    prev_k = 50.0
    prev_d = 50.0
    for i in range(n):
        if i < period - 1:
            continue
        window_high = max(highs[i - period + 1:i + 1])
        window_low = min(lows[i - period + 1:i + 1])
        if window_high == window_low:
            rsv = 50.0
        else:
            rsv = (closes[i] - window_low) / (window_high - window_low) * 100.0
        prev_k = prev_k * (1 - 1.0 / k_smooth) + rsv * (1.0 / k_smooth)
        prev_d = prev_d * (1 - 1.0 / d_smooth) + prev_k * (1.0 / d_smooth)
        k_list[i] = round(prev_k, 2)
        d_list[i] = round(prev_d, 2)
    return k_list, d_list


def macd(closes, fast=12, slow=26, signal=9):
    """MACD。回傳 (dif, dem, osc)，皆與輸入等長。

    dif = EMA(fast) - EMA(slow)；dem(訊號線) = EMA(signal) of dif；osc = dif - dem。
    """
    n = len(closes)
    ema_fast = ema_series(closes, fast)
    ema_slow = ema_series(closes, slow)
    dif = [None] * n
    for i in range(n):
        if ema_fast[i] is not None and ema_slow[i] is not None:
            dif[i] = ema_fast[i] - ema_slow[i]
    # 對 dif 取 EMA 當訊號線（忽略前面 None）
    dem = [None] * n
    prev = None
    k = 2.0 / (signal + 1)
    for i in range(n):
        if dif[i] is None:
            continue
        if prev is None:
            prev = dif[i]
        else:
            prev = dif[i] * k + prev * (1 - k)
        dem[i] = prev
    osc = [None] * n
    for i in range(n):
        if dif[i] is not None and dem[i] is not None:
            osc[i] = round(dif[i] - dem[i], 3)
    dif = [round(x, 3) if x is not None else None for x in dif]
    dem = [round(x, 3) if x is not None else None for x in dem]
    return dif, dem, osc


def rsi(closes, period=14):
    """RSI 相對強弱指標（Wilder 平滑）。回傳與輸入等長，前段為 None。"""
    n = len(closes)
    out = [None] * n
    if n <= period:
        return out
    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        change = closes[i] - closes[i - 1]
        if change >= 0:
            gains += change
        else:
            losses -= change
    avg_gain = gains / period
    avg_loss = losses / period
    out[period] = _rsi_value(avg_gain, avg_loss)
    for i in range(period + 1, n):
        change = closes[i] - closes[i - 1]
        gain = change if change > 0 else 0.0
        loss = -change if change < 0 else 0.0
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        out[i] = _rsi_value(avg_gain, avg_loss)
    return out


def _rsi_value(avg_gain, avg_loss):
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100.0 - (100.0 / (1.0 + rs)), 2)
