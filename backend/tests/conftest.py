import numpy as np
import pandas as pd
import pytest


def synthetic_candles(n=1200, seed=42):
    """Explicitly synthetic deterministic fixture, never served as market data."""
    rng = np.random.default_rng(seed)
    c = 100 * np.exp(np.cumsum(rng.normal(.0001, .008, n)))
    o = np.r_[c[0], c[:-1]]
    return pd.DataFrame({'time': np.arange(n) * 60 + 1700000040, 'open': o, 'high': np.maximum(o, c) * 1.003, 'low': np.minimum(o, c) * .997, 'close': c, 'volume': rng.uniform(50, 200, n)})


@pytest.fixture
def candles():
    return synthetic_candles()
