"""剔除留样点重算形成的新稿，以及签收结算。

业务口径：
- 剔除误标留样点后按剩余采样重算，生成同一稿链的新一版；新稿必须复核通过才可签收。
- 剔除与签收并发时按入账先后裁决：剔除先入账则旧稿停止签收；签收先入账则旧稿仍可下载。
- 已签窗再次签收时按“新值 − 此前已签数值之和”补差；整窗无点可算则冲回此前已签数额；
  同一签收重试按幂等键去重，不重复计入。
"""

import threading

from fastapi import HTTPException
from sqlalchemy import or_, select

from src.constants.workflow import Decision, RunStatus
from src.domain.inputs import normalize_rows, validate_excluded_samples
from src.models.dataset import Dataset
from src.models.review import Review
from src.models.run import Run
from src.models.signoff import SettlementEntry, Signoff
from src.services.execution import calculate
from src.utils.time import utc_stamp

# 剔除与签收都改变同一稿链的“入账”状态，必须串行裁决先后。
_CHAIN_LOCK = threading.Lock()

ATTRIBUTION_TABLE = 'holdout_attribution'
MIC_COLUMNS = ('mic_pipe', 'mic_bellows', 'mic_action', 'mic_room')


def _chain_root(run: Run) -> int:
    return run.root_id if run.root_id is not None else run.id


def _latest(session, root_id: int) -> Run | None:
    return session.scalar(
        select(Run)
        .where(or_(Run.id == root_id, Run.root_id == root_id))
        .order_by(Run.revision.desc(), Run.id.desc())
    )


def _is_approved(session, run_id: int) -> bool:
    review = session.get(Review, run_id)
    return review is not None and review.decision == Decision.APPROVED


def _dataset_rows(session, dataset_id: int) -> list[dict]:
    dataset = session.get(Dataset, dataset_id)
    if dataset is None:
        raise LookupError('找不到来源台账')
    return dataset.rows


def exclude_run(session, run_id: int, payload, actor):
    """从指定稿剔除留样点后重算，返回复核前的新稿。"""
    with _CHAIN_LOCK:
        source = session.get(Run, run_id)
        if source is None:
            raise LookupError('找不到运行')
        if source.status != RunStatus.COMPLETED or source.result is None:
            raise HTTPException(409, '仅成功完成的运行可以剔除留样点后重算')
        if source.superseded_at is not None:
            raise HTTPException(409, '旧稿已停止使用，请从最新稿继续剔除')

        root_id = _chain_root(source)
        latest = _latest(session, root_id)
        if latest is not None and latest.id != source.id:
            raise HTTPException(409, '该稿已有更新的版本，请从最新稿继续剔除')

        rows = _dataset_rows(session, source.dataset_id)
        records = normalize_rows(rows)
        excluded = validate_excluded_samples(
            records, sorted(set(source.excluded_samples or []) | set(payload.samples))
        )

        settings = dict(source.settings or {})
        result, error = calculate(rows, settings, excluded)
        if error is not None:
            # 重算失败不改变稿链，也不停用旧稿。
            raise HTTPException(422, error)

        draft = Run(
            label=payload.label or source.label,
            dataset_id=source.dataset_id,
            created_by=actor.id,
            created_at=utc_stamp(),
            settings=settings,
            result=result,
            error=None,
            status=RunStatus.COMPLETED,
            parent_id=source.id,
            root_id=root_id,
            revision=(source.revision or 0) + 1,
            excluded_samples=excluded,
        )
        session.add(draft)
        session.flush()

        # 剔除入账即停止旧稿签收；旧稿已复核通过的下载不受影响。
        source.superseded_at = utc_stamp()
        source.superseded_by = draft.id
        session.commit()
        return draft


def _attribution_values(run: Run) -> dict[tuple, float | None]:
    values: dict[tuple, float | None] = {}
    for table in (run.result or {}).get('tables', []):
        if table['key'] != ATTRIBUTION_TABLE:
            continue
        for row in table['rows']:
            for channel in MIC_COLUMNS:
                values[(row['first_sample'], row['component'], channel)] = row.get(channel)
    return values


def _window_bounds(run: Run) -> dict[int, int]:
    bounds: dict[int, int] = {}
    for table in (run.result or {}).get('tables', []):
        if table['key'] == ATTRIBUTION_TABLE:
            for row in table['rows']:
                bounds[row['first_sample']] = row['last_sample']
    return bounds


def _signed_totals(session, root_id: int) -> dict[tuple, float]:
    totals: dict[tuple, float] = {}
    for entry in session.scalars(
        select(SettlementEntry).where(SettlementEntry.root_id == root_id)
    ):
        key = (entry.first_sample, entry.component, entry.channel)
        totals[key] = totals.get(key, 0.0) + entry.adjustment
    return totals


def signoff_info(signoff: Signoff, entries: list[SettlementEntry]) -> dict:
    return {
        'id': signoff.id,
        'run_id': signoff.run_id,
        'root_id': signoff.root_id,
        'idempotency_key': signoff.idempotency_key,
        'note': signoff.note,
        'created_at': signoff.created_at,
        'entries': [
            {
                'first_sample': entry.first_sample,
                'last_sample': entry.last_sample,
                'component': entry.component,
                'channel': entry.channel,
                'value': entry.value,
                'signed_before': entry.prior_total,
                'adjustment': entry.adjustment,
                'reversed': entry.value is None,
            }
            for entry in entries
        ],
    }


def sign_off(session, run_id: int, payload, actor):
    with _CHAIN_LOCK:
        run = session.get(Run, run_id)
        if run is None:
            raise LookupError('找不到运行')
        root_id = _chain_root(run)

        existing = session.scalar(
            select(Signoff).where(
                Signoff.root_id == root_id,
                Signoff.idempotency_key == payload.idempotency_key,
            )
        )
        if existing is not None:
            entries = list(session.scalars(
                select(SettlementEntry).where(SettlementEntry.signoff_id == existing.id)
            ))
            return signoff_info(existing, entries)

        if run.status != RunStatus.COMPLETED or run.result is None:
            raise HTTPException(409, '仅成功完成的运行可以签收')
        if not _is_approved(session, run.id):
            raise HTTPException(409, '新稿须复核通过后才可签收')
        if run.superseded_at is not None:
            raise HTTPException(409, '旧稿已停止签收，请签收复核通过的新稿')
        latest = _latest(session, root_id)
        if latest is not None and latest.id != run.id:
            raise HTTPException(409, '旧稿已停止签收，请签收复核通过的新稿')

        values = _attribution_values(run)
        if not values:
            raise HTTPException(409, '该运行没有留样窗误差降幅可签收')

        prior = _signed_totals(session, root_id)
        bounds = _window_bounds(run)
        signoff = Signoff(
            run_id=run.id, root_id=root_id, reviewer_id=actor.id,
            idempotency_key=payload.idempotency_key, note=payload.note, created_at=utc_stamp(),
        )
        session.add(signoff)
        session.flush()

        entries: list[SettlementEntry] = []
        for key in sorted(values):
            first_sample, component, channel = key
            signed_before = prior.get(key, 0.0)
            value = values[key]
            # 无点可算（value 为 None）时冲回此前已签数额；否则按新值补差。
            adjustment = (value - signed_before) if value is not None else -signed_before
            entries.append(SettlementEntry(
                signoff_id=signoff.id, run_id=run.id, root_id=root_id,
                first_sample=first_sample,
                last_sample=bounds.get(first_sample, first_sample),
                component=component, channel=channel,
                value=value, prior_total=signed_before, adjustment=adjustment,
            ))
        session.add_all(entries)
        session.commit()
        return signoff_info(signoff, entries)


def settlement(session, run_id: int, actor):
    run = session.get(Run, run_id)
    if run is None:
        raise LookupError('找不到运行')
    root_id = _chain_root(run)
    signoffs = list(session.scalars(
        select(Signoff).where(Signoff.root_id == root_id).order_by(Signoff.id)
    ))
    entries = list(session.scalars(
        select(SettlementEntry).where(SettlementEntry.root_id == root_id).order_by(SettlementEntry.id)
    ))
    totals: dict[tuple, float] = {}
    for entry in entries:
        totals[(entry.first_sample, entry.last_sample)] = (
            totals.get((entry.first_sample, entry.last_sample), 0.0) + entry.adjustment
        )
    return {
        'root_id': root_id,
        'signoffs': [
            {'id': item.id, 'run_id': item.run_id, 'idempotency_key': item.idempotency_key,
             'note': item.note, 'created_at': item.created_at}
            for item in signoffs
        ],
        'window_totals': [
            {'first_sample': first, 'last_sample': last, 'signed_total': total}
            for (first, last), total in sorted(totals.items())
        ],
        'entries': [
            {'first_sample': entry.first_sample, 'last_sample': entry.last_sample,
             'component': entry.component, 'channel': entry.channel, 'value': entry.value,
             'signed_before': entry.prior_total, 'adjustment': entry.adjustment,
             'run_id': entry.run_id}
            for entry in entries
        ],
    }
