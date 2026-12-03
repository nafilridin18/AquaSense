
import numpy as np, pandas as pd

LAGS = [1, 2, 3, 6, 12, 24]

def make_features(s):
    """s: ঘণ্টাভিত্তিক নিয়মিত গ্রিডের pandas Series (DatetimeIndex, মান ০-১০০%, ফাঁকে NaN)।
    ফেরত: প্রতি ঘণ্টার ফিচার DataFrame। প্রশিক্ষণের ফিচারের সাথে হুবহু মেলে।"""
    f = pd.DataFrame({"m": s.astype("float64")})
    for l in LAGS:
        f[f"lag_{l}"] = s.shift(l)
    for l in LAGS:
        f[f"diff_{l}"] = f["m"] - f[f"lag_{l}"]
    for w in (6, 24):
        r = s.rolling(w, min_periods=w)
        f[f"rmean_{w}"] = r.mean()
        f[f"rstd_{w}"] = r.std()
    f["rmin_24"] = s.rolling(24, min_periods=24).min()
    f["rmax_24"] = s.rolling(24, min_periods=24).max()
    hr = f.index.hour
    f["hour_sin"] = np.sin(2 * np.pi * hr / 24)
    f["hour_cos"] = np.cos(2 * np.pi * hr / 24)
    return f
