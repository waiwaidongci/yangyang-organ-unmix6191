from sqlalchemy import Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.config.database import Base


class Signoff(Base):
    """一次签收。幂等键在整条稿链内唯一，重试不重复入账。"""

    __tablename__ = 'signoffs'
    __table_args__ = (UniqueConstraint('root_id', 'idempotency_key', name='uq_signoff_root_key'),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey('analysis_runs.id'), index=True)
    root_id: Mapped[int] = mapped_column(Integer, index=True)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey('accounts.id'))
    idempotency_key: Mapped[str] = mapped_column(String(120))
    note: Mapped[str] = mapped_column(Text)
    created_at: Mapped[str] = mapped_column(String(32))


class SettlementEntry(Base):
    """签收结算明细：每个留样窗、成分、麦通道一条补差记录。"""

    __tablename__ = 'settlement_entries'

    id: Mapped[int] = mapped_column(primary_key=True)
    signoff_id: Mapped[int] = mapped_column(ForeignKey('signoffs.id'), index=True)
    run_id: Mapped[int] = mapped_column(Integer, index=True)
    root_id: Mapped[int] = mapped_column(Integer, index=True)
    first_sample: Mapped[int] = mapped_column(Integer)
    last_sample: Mapped[int] = mapped_column(Integer)
    component: Mapped[str] = mapped_column(String(16))
    channel: Mapped[str] = mapped_column(String(32))
    # 新稿数值；整窗无点可算时为空，此时按冲回处理。
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    prior_total: Mapped[float] = mapped_column(Float)
    adjustment: Mapped[float] = mapped_column(Float)
