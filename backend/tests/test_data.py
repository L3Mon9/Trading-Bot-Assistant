import pytest
from app.data.market import validate_candles
from app.database.store import Store


def test_validation_and_idempotent_storage():
    rows = [dict(time=i * 60, open=10, high=12, low=9, close=11, volume=100) for i in range(4)]
    assert len(validate_candles(rows, '1m', 1000)) == 4
    for invalid in [rows + rows[:1], [rows[0], rows[2]], [dict(rows[0], high=8)]]:
        with pytest.raises(ValueError):
            validate_candles(invalid, '1m', 1000)
    with pytest.raises(ValueError, match='Incomplete'):
        validate_candles(rows, '1m', 190)
    store = Store('sqlite:///:memory:')
    store.save_candles('BTCUSDT', '1m', rows)
    store.save_candles('BTCUSDT', '1m', rows)
    assert len(store.candles('BTCUSDT', '1m')) == 4
