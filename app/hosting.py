"""PROD hosting bills. Revisions are immutable; amounts are integer cents."""
import csv
import hashlib
import io
import json
import re
from datetime import datetime
from decimal import Decimal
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


class Upload(BaseModel):
    name: str = Field(max_length=64)
    content: str = Field(max_length=1_000_000)


class Batch(BaseModel):
    files: list[Upload] = Field(min_length=1, max_length=6)
    confirm: str | None = None


class Note(BaseModel):
    code: str
    month: str
    service: str = Field(max_length=250)
    text: str = Field(min_length=1, max_length=800)


def rights(session, uid):
    row = session.get(Access, uid)
    return dict(view=bool(row and row.view), upload=bool(row and row.upload))


def check(session, user, action):
    if not rights(session, user.id)[action]:
        raise HTTPException(403, 'Hosting charges permission required')


def cents(value):
    value = value.strip()
    if value in ('', '-'):
        return None
    if not re.fullmatch(r'-?(?:[0-9]{1,9}|[0-9]{1,3}(?:,[0-9]{3}){1,2})(?:\.[0-9]{1,2})?', value):
        raise ValueError('Expected a monetary amount with up to two decimal places')
    return int(Decimal(value.replace(',', '')) * 100)


def parse(file):
    code = next((c for c in CODES if file.name.lower() == f'costs_{c}.csv'.lower()), None)
    if not code:
        raise ValueError('Expected costs_<environment>.csv')
    if len(file.content.encode('utf-8')) > 1_000_000 or '\x00' in file.content:
        raise ValueError('Use UTF-8 CSV files up to 1 MB')
    rows = [r for r in csv.reader(io.StringIO(file.content.lstrip('\ufeff')), strict=True)
            if any(x.strip() for x in r)]
    if len(rows) < 3 or not 3 <= len(rows[0]) <= 118 or len(rows) > 1002:
        raise ValueError('Expected 1–116 months and 1–1000 service lines')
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
        if date.day != 1 or key in months or not '2026-05' <= key <= '2035-12':
            raise ValueError('Use unique month starts from May 2026 to Dec 2035')
        months.append(key)
    bills = {m: {'services': {}} for m in months}
    seen = set()
    for line, row in enumerate(rows[1:], 2):
        if len(row) != len(header):
            raise ValueError(f'Wrong column count at row {line}')
        name = row[0].strip().removesuffix('($)').strip()
        if not name or len(name) > 250 or name.casefold() in seen:
            raise ValueError(f'Invalid or duplicate service at row {line}')
        seen.add(name.casefold())
        is_total = name.casefold() == 'total costs'
        if is_total != (line == len(rows)):
            raise ValueError('Expected a single final Total costs($) row')
        for month, cell in zip(months, row[2:]):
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
    return [dict(id=u.id, name=u.name, email=u.email, view=bool(a and a.view),
                 upload=bool(a and a.upload)) for u, a in session.execute(accounts)]


@router.post('/access/{uid}', dependencies=write)
def grant(uid: int, body: Permissions, user=Depends(current_user), session: Session = Depends(db)):
    if user.role != 'admin':
        raise HTTPException(403, 'Administrator access required')
    target = session.get(User, uid)
    if not target or target.role == 'deleted':
        raise HTTPException(404, 'User not found')
    session.merge(Access(user_id=uid, **body.model_dump()))
    session.add(AccessEvent(admin_id=user.id, user_id=uid, **body.model_dump()))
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
    for (code, month), row in latest(session).items():
        records[code][month] = json.loads(row.payload)
    notes = session.execute(select(Remark, User.name).join(User, User.id == Remark.author)
                            .order_by(Remark.id))
    return dict(records=records, notes=[note_json(row, name) for row, name in notes])


@router.post('/remarks', dependencies=write)
def remark(body: Note, user=Depends(current_user), session: Session = Depends(db)):
    check(session, user, 'view')
    bill = session.scalar(select(Bill).where(Bill.code == body.code, Bill.month == body.month)
                          .order_by(Bill.revision.desc()).limit(1))
    if (not bill or body.code != bill.code or not body.text.strip()
            or body.service not in json.loads(bill.payload)['services']):
        raise HTTPException(422, 'Choose a billed service and enter a remark')
    row = Remark(author=user.id, **body.model_dump())
    session.add(row)
    session.commit()
    return note_json(row, user.name)


@router.post('/upload', dependencies=write)
def upload(body: Batch, user=Depends(current_user), session: Session = Depends(db)):
    check(session, user, 'upload')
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
            revision = old.revision if old else 0
            summary.append(dict(code=code, month=month, state=state, revision=revision,
                                total=values['total'], difference=sum(values['services'].values()) - values['total']))
            if state != 'Unchanged':
                changes.append(Bill(code=code, month=month, revision=revision+1, payload=payload))
    digest = hashlib.sha256(json.dumps([user.id, summary, [f.model_dump() for f in body.files]],
                                       sort_keys=True).encode()).hexdigest()
    if body.confirm is None:
        return dict(preview=summary, token=digest)
    if body.confirm != digest:
        raise HTTPException(409, 'Bills changed. Preview again before confirming.')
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
