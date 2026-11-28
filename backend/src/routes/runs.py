from fastapi import APIRouter

from src.controllers.dependencies import Actor, Admin, Db, Writer
from src.controllers.report import report_csv, report_detail
from src.schemas.reviews import ReviewCreate, ReviewInfo, SignoffCreate, SignoffInfo
from src.schemas.runs import RunCreate, RunExclude, RunInfo
from src.services import reviews, runs, signoffs
from src.services.runs import run_info

router = APIRouter(prefix='/runs')


@router.get('', response_model=list[RunInfo])
def list_all(session: Db, actor: Actor):
    return runs.list_runs(session, actor)


@router.post('', response_model=RunInfo, status_code=201)
def create(payload: RunCreate, session: Db, actor: Writer):
    return runs.create_run(session, payload, actor)


@router.get('/{run_id}')
def detail(run_id: int, session: Db, actor: Actor):
    return report_detail(session, run_id, actor)


@router.post('/{run_id}/review', response_model=ReviewInfo, status_code=201)
def review(run_id: int, payload: ReviewCreate, session: Db, actor: Admin):
    return reviews.submit(session, run_id, payload, actor)


@router.post('/{run_id}/exclude', response_model=RunInfo, status_code=201)
def exclude(run_id: int, payload: RunExclude, session: Db, actor: Writer):
    run = signoffs.exclude_run(session, run_id, payload, actor)
    return run_info(run, None)


@router.post('/{run_id}/signoff', response_model=SignoffInfo, status_code=201)
def sign_off(run_id: int, payload: SignoffCreate, session: Db, actor: Admin):
    return signoffs.sign_off(session, run_id, payload, actor)


@router.get('/{run_id}/settlement')
def settlement(run_id: int, session: Db, actor: Actor):
    return signoffs.settlement(session, run_id, actor)


@router.get('/{run_id}/export/{key}')
def export(run_id: int, key: str, session: Db, actor: Actor):
    return report_csv(session, run_id, key, actor)
