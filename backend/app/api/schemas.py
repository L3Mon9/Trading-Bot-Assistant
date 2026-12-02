from typing import Literal
from pydantic import BaseModel, Field, model_validator

Symbol = Literal['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'BNBUSDT', 'XRPUSDT']
Interval = Literal['1m', '5m', '15m', '30m', '1h', '4h', '1d']


class Selection(BaseModel):
    symbol: Symbol = 'BTCUSDT'
    interval: Interval = '1m'


class DateRange(Selection):
    start: int | None = Field(None, ge=0)
    end: int | None = Field(None, ge=0)

    @model_validator(mode='after')
    def dates(self):
        if self.start is not None and self.end is not None and self.start >= self.end:
            raise ValueError('Start must precede end')
        if self.start is not None and self.end is not None and self.end - self.start > 366 * 86400:
            raise ValueError('Select at most 366 days per request')
        return self


class TrainingRequest(DateRange):
    horizon: int = Field(5, ge=1, le=20)
    threshold: float = Field(.004, gt=0, le=.2)
    spread: float = Field(.0002, ge=0, le=.05)


class BacktestRequest(DateRange):
    strategy: Literal['hybrid', 'buy_hold', 'ema', 'rsi', 'ml', 'technical'] = 'ema'
    initial_capital: float = Field(1000, ge=100, le=1e8)
    fee: float = Field(.001, ge=0, le=.02)
    slippage: float = Field(.0005, ge=0, le=.05)
    spread: float = Field(.0002, ge=0, le=.05)
    delay: int = Field(1, ge=1, le=20)


class StartRequest(BaseModel):
    interval: Interval = '1m'
