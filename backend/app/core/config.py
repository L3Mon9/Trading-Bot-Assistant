from pathlib import Path
from pydantic import BaseModel, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]
SYMBOLS = ['BTCUSDT', 'ETHUSDT', 'SOLUSDT', 'BNBUSDT', 'XRPUSDT']
INTERVALS = {'1m': 60, '5m': 300, '15m': 900, '30m': 1800, '1h': 3600, '4h': 14400, '1d': 86400}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / 'backend' / '.env', extra='ignore')
    database_url: str = f"sqlite:///{(ROOT / 'datasets' / 'trading.db').as_posix()}"
    binance_rest_url: str = 'https://data-api.binance.vision'
    binance_ws_url: str = 'wss://data-stream.binance.vision/stream'
    offline: bool = False
    api_token: str = ''
    cors_origins: list[str] = ['http://localhost:5173', 'http://127.0.0.1:5173']


class RiskSettings(BaseModel):
    initial_capital: float = Field(1000, ge=100, le=1e8)
    risk_per_trade: float = Field(.005, gt=0, le=.02)
    max_daily_loss: float = Field(.02, gt=0, le=.1)
    max_drawdown: float = Field(.1, gt=0, le=.3)
    max_positions: int = Field(2, ge=1, le=5)
    max_exposure: float = Field(.5, gt=0, le=1)
    reward_risk: float = Field(2, ge=1, le=10)
    atr_multiple: float = Field(2, ge=.5, le=10)
    trailing_atr: float = Field(2, ge=.5, le=10)
    max_spread: float = Field(.002, gt=0, le=.02)
    fee: float = Field(.001, ge=0, le=.02)
    slippage: float = Field(.0005, ge=0, le=.02)
    cooldown_seconds: int = Field(300, ge=0, le=86400)
    max_consecutive_losses: int = Field(3, ge=1, le=20)
    minimum_notional: float = Field(10, ge=1)


class StrategySettings(BaseModel):
    ml: float = Field(.30, ge=0, le=1)
    technical: float = Field(.25, ge=0, le=1)
    structure: float = Field(.20, ge=0, le=1)
    volume: float = Field(.10, ge=0, le=1)
    multi_timeframe: float = Field(.15, ge=0, le=1)
    min_probability: float = Field(.5, ge=.34, le=1)
    min_score: float = Field(.25, gt=0, le=.9)
    max_atr_ratio: float = Field(.05, gt=0, le=.3)
    min_volume_ratio: float = Field(.5, ge=0, le=5)

    @model_validator(mode='after')
    def weights(self):
        if abs(self.ml + self.technical + self.structure + self.volume + self.multi_timeframe - 1) > 1e-6:
            raise ValueError('Component weights must sum to 1')
        return self


settings = Settings()
