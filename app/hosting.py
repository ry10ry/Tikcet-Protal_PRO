"""PROD hosting bills. Revisions are immutable; amounts are integer cents."""
import csv
import hashlib
import io
import json
import re
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StrictBool
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text, func, select
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.main import Base, User, current_user, db, now, write_guard

CODES = ('PRD_EZ', 'PRD_IZ', 'UAT_EZ', 'UAT_IZ', 'SIT_EZ', 'SIT_IZ')
LONG = Text().with_variant(MEDIUMTEXT(), 'mysql')


class Access(Base):
    __tablename__ = 'hosting_access'
    user_id = Column(Integer, ForeignKey('users.id'), primary_key=True)
    view = Column(Boolean, nullable=False)
    upload = Column(Boolean, nullable=False)


class AccessEvent(Base):
    __tablename__ = 'hosting_access_events'
    id = Column(Integer, primary_key=True)
    admin_id = Column(Integer, nullable=False)
    user_id = Column(Integer, nullable=False)
    view = Column(Boolean, nullable=False)
    upload = Column(Boolean, nullable=False)
    created = Column(DateTime, default=now)


class DeleteGrant(Base):
    __tablename__ = 'hosting_delete_grants'
    user_id = Column(Integer, ForeignKey('users.id'), primary_key=True)
    admin_id = Column(Integer, nullable=False)
    enabled = Column(Boolean, nullable=False)
    updated = Column(DateTime, default=now, onupdate=now)


class BillingAction(Base):
    __tablename__ = 'hosting_billing_actions'
    id = Column(Integer, primary_key=True)
    code = Column(String(10), nullable=False)
    month = Column(String(7), nullable=False)
    revision = Column(Integer, nullable=False)
    actor = Column(Integer, nullable=False)
    action = Column(String(10), nullable=False)
    reason = Column(String(400), nullable=False)
    created = Column(DateTime, default=now)


class Source(Base):
    __tablename__ = 'hosting_sources'
    id = Column(Integer, primary_key=True)
    filename = Column(String(64), nullable=False)
    content = Column(LONG, nullable=False)
    uploader = Column(Integer, ForeignKey('users.id'), nullable=False)
    created = Column(DateTime, default=now)


class Bill(Base):
    __tablename__ = 'hosting_bills'
    code = Column(String(10), primary_key=True)
    month = Column(String(7), primary_key=True)
    revision = Column(Integer, primary_key=True)
    source = Column(Integer, ForeignKey('hosting_sources.id'), nullable=False)
    payload = Column(LONG, nullable=False)


class Remark(Base):
    __tablename__ = 'hosting_remarks'
    id = Column(Integer, primary_key=True)
    code = Column(String(10), nullable=False)
    month = Column(String(7), nullable=False)
    service = Column(String(250), nullable=False)
    author = Column(Integer, ForeignKey('users.id'), nullable=False)
    text = Column(Text, nullable=False)
    created = Column(DateTime, default=now)


class Permissions(BaseModel):
    view: StrictBool
    upload: StrictBool
    delete: StrictBool = False


class BillSelection(BaseModel):
    code: str = Field(max_length=10)
    month: str = Field(pattern=r'^[0-9]{4}-[0-9]{2}$')
    revision: int = Field(gt=0)
    reason: str = Field(min_length=1, max_length=400)
    confirm: StrictBool


class Upload(BaseModel):
    name: str = Field(max_length=64)
    content: str = Field(max_length=1_000_000)


class Batch(BaseModel):
    files: list[Upload] = Field(min_length=1, max_length=6)
    confirm: str | None = None
    confirm_replacements: StrictBool = False


class Note(BaseModel):
    code: str
    month: str
    service: str = Field(max_length=250)
    text: str = Field(min_length=1, max_length=800)


def rights(session, uid):
    row = session.get(Access, uid)
    grant = session.get(DeleteGrant, uid)
    return dict(view=bool(row and row.view), upload=bool(row and row.upload),
                delete=bool(row and row.view and grant and grant.enabled))


def check(session, user, action):
    if not rights(session, user.id)[action]:
        raise HTTPException(403, 'Hosting charges permission required')


def decimal_amount(value):
    value = value.strip()
    if value in ('', '-'):
        return None
    if not re.fullmatch(r'-?(?:[0-9]{1,9}|[0-9]{1,3}(?:,[0-9]{3}){1,2})(?:\.[0-9]{1,18})?(?:[Ee][+-]?[0-9]{1,3})?', value):
        raise ValueError('Expected a decimal or scientific-notation amount')
    amount = Decimal(value.replace(',', ''))
    if abs(amount) > Decimal('999999999.99'):
        raise ValueError('Amount exceeds supported range')
    return amount


def cents(value):
    amount = decimal_amount(value)
    if amount is None:
        return None
    return int((amount * 100).to_integral_value(rounding=ROUND_HALF_UP))


def parse(file):
    code = next((c for c in CODES if file.name.lower() == f'costs_{c}.csv'.lower()), None)
    if not code:
        raise ValueError('Expected costs_<environment>.csv')
    if len(file.content.encode('utf-8')) > 1_000_000 or '\x00' in file.content:
        raise ValueError('Use UTF-8 CSV files up to 1 MB')
    rows = [r for r in csv.reader(io.StringIO(file.content.lstrip('\ufeff')), strict=True)
            if any(x.strip() for x in r)]
    if len(rows) < 3 or len(rows[0]) < 3:
        raise ValueError('Expected headers, services and a total')
    for line, row in enumerate(rows, 1):
        if len(row) != len(rows[0]):
            raise ValueError(f'Wrong column count at row {line}')
    # MOM exports can have services down the first column or across the top.
    if rows[1][0].strip().casefold() == 'service total':
        rows = list(zip(*rows, strict=True))
    if len(rows[0]) > 122 or len(rows) > 1002:
        raise ValueError('Expected at most 120 month columns and 1000 services')
    header = rows[0]
    if [x.strip().lower() for x in header[:2]] != ['service', 'service total']:
        raise ValueError('Expected Service and Service total headers')
    months = []
    for value in header[2:]:
        try:
            date = datetime.strptime(value.strip(), '%d/%m/%Y')
        except ValueError:
            raise ValueError('Use month start dates in D/M/YYYY format') from None
        key = date.strftime('%Y-%m')
        if date.day != 1:
            raise ValueError(f'{value}: expected the first day of the month (D/M/YYYY)')
        if key in months:
            raise ValueError(f'Duplicate month: {key}')
        months.append(key)
    bills = {}
    for column, month in enumerate(months, 2):
        if month < '2026-05':
            # Compare before rounding so even a sub-cent charge cannot be discarded.
            if (decimal_amount(rows[-1][column]) == 0
                    and all(row[column].strip() in ('', '-') for row in rows[1:-1])):
                continue
            raise ValueError(f'{month}: data before May 2026 cannot be imported')
        if month > '2035-12':
            raise ValueError(f'{month}: billing ends in December 2035')
        bills[month] = {'services': {}}
    if not bills:
        raise ValueError('No billing months from May 2026 through December 2035')
    seen = set()
    for line, row in enumerate(rows[1:], 2):
        name = row[0].strip().removesuffix('($)').strip()
        if not name or len(name) > 250 or name.casefold() in seen:
            raise ValueError(f'Invalid or duplicate service at row {line}')
        seen.add(name.casefold())
        is_total = name.casefold() == 'total costs'
        if is_total != (line == len(rows)):
            raise ValueError('Expected a single final Total costs($) row')
        for month, cell in zip(months, row[2:]):
            if month not in bills:
                continue
            amount = cents(cell)
            if is_total:
                if amount is None:
                    raise ValueError(f'Missing total for {month}')
                bills[month]['total'] = amount
            elif amount is not None:
                bills[month]['services'][name] = amount
    if any(not b['services'] and b['total'] for b in bills.values()):
        raise ValueError('Missing service breakdown')
    return code, bills


def latest(session):
    revisions = select(Bill.code, Bill.month, func.max(Bill.revision).label('rev')).group_by(
        Bill.code, Bill.month).subquery()
    r = revisions.c
    return {(b.code, b.month): b for b in session.scalars(select(Bill).join(
        revisions, (Bill.code == r.code) & (Bill.month == r.month) & (Bill.revision == r.rev)))}


def no_cache(response: Response):
    response.headers['Cache-Control'] = 'private, no-store'


router = APIRouter(prefix='/api/hosting', dependencies=[Depends(no_cache)])
write = [Depends(write_guard)]


@router.get('/access')
def access(user=Depends(current_user), session: Session = Depends(db)):
    if user.role != 'admin':
        raise HTTPException(403, 'Administrator access required')
    accounts = select(User, Access).outerjoin(Access).where(User.role != 'deleted').order_by(User.name)
    enabled = set(session.scalars(select(DeleteGrant.user_id).where(DeleteGrant.enabled)))
    return [dict(delete=u.id in enabled, id=u.id, name=u.name, email=u.email, view=bool(a and a.view),
                 upload=bool(a and a.upload)) for u, a in session.execute(accounts)]


@router.post('/access/{uid}', dependencies=write)
def grant(uid: int, body: Permissions, user=Depends(current_user), session: Session = Depends(db)):
    if user.role != 'admin':
        raise HTTPException(403, 'Administrator access required')
    target = session.get(User, uid)
    if not target or target.role == 'deleted':
        raise HTTPException(404, 'User not found')
    if body.delete and not body.view:
        raise HTTPException(422, 'Delete requires View charges')
    session.merge(DeleteGrant(user_id=uid, admin_id=user.id, enabled=body.delete))
    session.merge(Access(user_id=uid, view=body.view, upload=body.upload))
    session.add(AccessEvent(admin_id=user.id, user_id=uid, view=body.view, upload=body.upload))
    session.commit()
    return body


@router.get('/page')
def page(user=Depends(current_user), session: Session = Depends(db)):
    if not any(rights(session, user.id).values()):
        raise HTTPException(403, 'Hosting charges permission required')
    return FileResponse(Path(__file__).parent / 'templates' / 'hosting.html',
                        headers={'Cache-Control': 'private, no-store'})


def note_json(row, name):
    return dict(code=row.code, month=row.month, service=row.service, author=name,
                date=row.created.isoformat() + 'Z', text=row.text)


@router.get('/data')
def dashboard(user=Depends(current_user), session: Session = Depends(db)):
    check(session, user, 'view')
    records = {c: {} for c in CODES}
    deleted = []
    manage = rights(session, user.id)['delete']
    for (code, month), row in latest(session).items():
        bill = json.loads(row.payload)
        if bill.get('deleted'):
            if manage:
                deleted.append(dict(code=code, month=month, revision=row.revision, total=bill['total']))
            continue
        records[code][month] = dict(bill, revision=row.revision)
    notes = session.execute(select(Remark, User.name).join(User, User.id == Remark.author)
                            .order_by(Remark.id))
    return dict(records=records, deleted=deleted, notes=[
        note_json(row, name) for row, name in notes if row.month in records[row.code]])


@router.get('/audit')
def audit(user=Depends(current_user), session: Session = Depends(db)):
    check(session, user, 'delete')
    query = select(BillingAction, User.name).outerjoin(User, User.id == BillingAction.actor)
    return [dict(code=a.code, month=a.month, action=a.action, reason=a.reason,
                 actor=a.actor, name=name, date=a.created.isoformat() + 'Z', revision=a.revision)
            for a, name in session.execute(query.order_by(BillingAction.id.desc()))]


@router.post('/bills/{action}', dependencies=write)
def change_bill(action: str, body: BillSelection, user=Depends(current_user), session: Session = Depends(db)):
    check(session, user, 'delete')
    if (action not in ('delete', 'restore') or body.code not in CODES
            or not body.confirm or not body.reason.strip()):
        raise HTTPException(422, 'Confirm the action and enter a reason.')
    old = session.scalar(select(Bill).where(Bill.code == body.code, Bill.month == body.month)
                         .order_by(Bill.revision.desc()).limit(1))
    if not old or old.revision != body.revision:
        raise HTTPException(409, 'Bill changed. Refresh before continuing.')
    payload = json.loads(old.payload)
    if bool(payload.pop('deleted', False)) != (action == 'restore'):
        raise HTTPException(409, 'Bill status changed. Refresh before continuing.')
    if action == 'delete':
        payload['deleted'] = True
    # The same revision key as uploads prevents a concurrent overwrite.
    key = dict(code=old.code, month=old.month, revision=old.revision + 1)
    session.add(Bill(**key, source=old.source, payload=json.dumps(payload, sort_keys=True, ensure_ascii=False)))
    session.add(BillingAction(**key, actor=user.id, action=action, reason=body.reason.strip()))
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, 'Bill changed. Refresh before continuing.') from exc
    return key


@router.post('/remarks', dependencies=write)
def remark(body: Note, user=Depends(current_user), session: Session = Depends(db)):
    check(session, user, 'view')
    bill = session.scalar(select(Bill).where(Bill.code == body.code, Bill.month == body.month)
                          .order_by(Bill.revision.desc()).limit(1))
    if (not bill or body.code != bill.code or json.loads(bill.payload).get('deleted') or not body.text.strip()
            or body.service not in json.loads(bill.payload)['services']):
        raise HTTPException(422, 'Choose a billed service and enter a remark')
    row = Remark(author=user.id, **body.model_dump())
    session.add(row)
    session.commit()
    return note_json(row, user.name)


def historical_changes(previous, incoming):
    before, after = previous['services'], incoming['services']
    lines = []
    for name in sorted(before.keys() | after.keys()):
        old, new = before.get(name), after.get(name)
        if old != new:
            lines.append(dict(service=name, previous=old, incoming=new,
                              delta=(new or 0) - (old or 0)))
    lines.sort(key=lambda line: -abs(line['delta']))
    return dict(previous=previous['total'], delta=incoming['total'] - previous['total'],
                services=lines)


@router.post('/upload', dependencies=write)
def upload(body: Batch, user=Depends(current_user), session: Session = Depends(db)):
    check(session, user, 'upload')
    can_view = rights(session, user.id)['view']
    current = latest(session)
    summary, changes, files = [], [], {}
    for file in body.files:
        try:
            code, bills = parse(file)
        except (ValueError, csv.Error) as exc:
            raise HTTPException(422, f'{file.name}: {exc}') from exc
        if code in files:
            raise HTTPException(422, 'Only one file per environment per batch')
        files[code] = file
        for month, values in bills.items():
            old = current.get((code, month))
            payload = json.dumps(values, sort_keys=True, ensure_ascii=False)
            state = 'New' if not old else 'Unchanged' if old.payload == payload else 'Replace'
            if old and json.loads(old.payload).get('deleted'):
                state = 'Skipped (deleted)'
            revision = old.revision if old else 0
            summary.append(dict(code=code, month=month, state=state, revision=revision,
                                total=values['total'], difference=sum(values['services'].values()) - values['total']))
            if state == 'Replace' and can_view and body.confirm is None:
                summary[-1]['history'] = historical_changes(json.loads(old.payload), values)
            if state in ('New', 'Replace'):
                changes.append(Bill(code=code, month=month, revision=revision+1, payload=payload))
    # Bind confirmation to the same files, access and stored revisions as the preview.
    versions = [(item['code'], item['month'], item['revision']) for item in summary]
    digest = hashlib.sha256(json.dumps([user.id, can_view, versions, [f.model_dump() for f in body.files]],
                                       sort_keys=True).encode()).hexdigest()
    if body.confirm is None:
        return dict(preview=summary, token=digest)
    if body.confirm != digest:
        raise HTTPException(409, 'Bills changed. Preview again before confirming.')
    if any(row.revision > 1 for row in changes) and not body.confirm_replacements:
        raise HTTPException(409, 'Review and confirm historical changes before updating.')
    try:
        sources = {}
        for row in changes:
            if row.code not in sources:
                file = files[row.code]
                source = Source(filename=file.name, content=file.content, uploader=user.id)
                session.add(source)
                session.flush()
                sources[row.code] = source.id
            row.source = sources[row.code]
            session.add(row)
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(409, 'Concurrent update. Preview again.') from exc
    return dict(saved=len(changes))
