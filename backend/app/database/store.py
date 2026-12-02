import json
from datetime import datetime, timezone
from sqlalchemy import create_engine, Column, Integer, String, Float, Text, UniqueConstraint, select
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.dialects.sqlite import insert
from app.core.config import ROOT

Base = declarative_base()


class Candle(Base):
    __tablename__ = 'market_candles'
    id = Column(Integer, primary_key=True)
    symbol = Column(String, nullable=False, index=True)
    interval = Column(String, nullable=False)
    time = Column(Integer, nullable=False)
    source = Column(String, nullable=False, default='Binance public OHLCV')
    open = Column(Float); high = Column(Float); low = Column(Float); close = Column(Float); volume = Column(Float)
    __table_args__ = (UniqueConstraint('symbol', 'interval', 'time'),)


class RecordMixin:
    id = Column(Integer, primary_key=True)
    created_at = Column(String, default=lambda: datetime.now(timezone.utc).isoformat())
    key = Column(String, unique=True, nullable=False)
    payload = Column(Text, nullable=False)


class Signal(RecordMixin, Base):
    __tablename__ = 'trading_signals'
class Trade(RecordMixin, Base):
    __tablename__ = 'trades'
class Position(RecordMixin, Base):
    __tablename__ = 'positions'
class Snapshot(RecordMixin, Base):
    __tablename__ = 'portfolio_snapshots'
class ModelRecord(RecordMixin, Base):
    __tablename__ = 'model_metadata'
class BacktestRecord(RecordMixin, Base):
    __tablename__ = 'backtest_results'
class RiskRecord(RecordMixin, Base):
    __tablename__ = 'risk_settings'
class AppLog(RecordMixin, Base):
    __tablename__ = 'application_logs'
class StateRecord(RecordMixin, Base):
    __tablename__ = 'application_state'


class Store:
    def __init__(self, url):
        for name in ['datasets', 'models', 'logs']:
            (ROOT / name).mkdir(exist_ok=True)
        self.engine = create_engine(url, connect_args={'check_same_thread': False})
        if url.endswith(':memory:'):
            from sqlalchemy.pool import StaticPool
            self.engine = create_engine(url, connect_args={'check_same_thread': False}, poolclass=StaticPool)
        Base.metadata.create_all(self.engine)
        self.session = sessionmaker(self.engine)

    def put(self, table, key, payload):
        self.put_many([(table, key, payload)])

    def put_many(self, records):
        # All account/position/order changes commit atomically.
        with self.session.begin() as s:
            for table, key, payload in records:
                row = s.scalar(select(table).where(table.key == key))
                value = json.dumps(payload, allow_nan=False)
                if row:
                    row.payload = value
                else:
                    s.add(table(key=key, payload=value))

    def get(self, table, key, default=None):
        with self.session() as s:
            row = s.scalar(select(table).where(table.key == key))
            return json.loads(row.payload) if row else default

    def all(self, table, limit=500):
        with self.session() as s:
            return [json.loads(r.payload) for r in s.scalars(select(table).order_by(table.id.desc()).limit(limit))]

    def candles(self, symbol, interval, limit=1000, start=None, end=None):
        with self.session() as s:
            q = select(Candle).where(Candle.symbol == symbol, Candle.interval == interval)
            if start is not None:
                q = q.where(Candle.time >= start)
            if end is not None:
                q = q.where(Candle.time <= end)
            rows = list(s.scalars(q.order_by(Candle.time.desc()).limit(limit)))
            return [{k: getattr(r, k) for k in ['time', 'open', 'high', 'low', 'close', 'volume', 'source']} for r in reversed(rows)]

    def save_candles(self, symbol, interval, rows, source='Binance public OHLCV'):
        with self.session.begin() as s:
            for r in rows:
                values = {k: r[k] for k in ['time', 'open', 'high', 'low', 'close', 'volume']}
                values['source'] = r.get('source', source)
                stmt = insert(Candle).values(symbol=symbol, interval=interval, **values)
                s.execute(stmt.on_conflict_do_update(index_elements=['symbol', 'interval', 'time'], set_=values))
