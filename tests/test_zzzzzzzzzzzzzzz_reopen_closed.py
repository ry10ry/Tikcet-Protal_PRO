from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from test_services import H, P, app, login
import app.main as main
import app.waha as waha


def test_reopen_automatic_closure(monkeypatch):
    monkeypatch.setenv('WAHA_ENABLED', 'false')
    with TestClient(app) as admin, TestClient(app) as owner:
        login(admin, 'admin@example.com')
        email = 'reopen@example.com'
        admin.post('/api/users', headers=H, json=dict(
            name='Reporter', email=email, password=P, role='requester')).raise_for_status()
        login(owner, email)
        cfg = admin.get('/api/settings').json()
        ticket = owner.post('/api/tickets', headers=H, json=dict(
            title='Persistent fault', category=cfg['categories'][0],
            domain=cfg['domains'][0], description='Still not working')).raise_for_status().json()
        path = '/api/tickets/' + str(ticket['id'])

        def act(client, action, text='', **extra):
            return client.post(path + '/actions', headers=H, json=dict(action=action, text=text, **extra))

        def close_automatically():
            with Session(main.engine) as session:
                row = session.get(main.Ticket, ticket['id'])
                row.resolved_at = main.now() - timedelta(days=4)
                session.commit()
                main.auto_close(session)
                assert row.status == 'Closed'

        assigned = act(admin, 'assign').raise_for_status().json()
        act(admin, 'resolve', 'First fix', attachments=[
            dict(filename='proof.txt', data='YWJj')]).raise_for_status()
        assert act(owner, 'reopen', 'Too early').status_code == 409
        close_automatically()
        assert not admin.get(path).json()['can_reopen']
        assert act(admin, 'reopen', 'Not the reporter').status_code == 403
        assert act(owner, 'reopen', '  ').status_code == 422
        monkeypatch.setenv('WAHA_ENABLED', 'true')
        monkeypatch.setenv('WAHA_URL', 'http://mock.test')
        monkeypatch.setenv('WAHA_API_KEY', 'mock')
        monkeypatch.setenv('WAHA_GROUP_CHAT_ID', 'test@g.us')
        sent = []
        monkeypatch.setattr(waha, 'send_text', lambda *args: sent.append(args[-1]))
        assert act(owner, 'reopen', 'Bad file', attachments=[
            dict(filename='bad.txt', data='?')]).status_code == 422
        assert owner.get(path).json()['can_reopen']
        reason = 'Fault persists'
        reopened = act(owner, 'reopen', reason).raise_for_status().json()
        assert reopened['id'] == ticket['id'] and reopened['status'] == 'In Progress'
        assert reopened['assignee_id'] == assigned['assignee_id']
        assert reopened['closed_at'] is reopened['resolved_at'] is reopened['resolution'] is None
        detail = owner.get(path).json()
        assert detail['attachments'][0]['filename'] == 'proof.txt'
        assert any('First fix' in e['text'] for e in detail['entries'])
        assert detail['entries'][-1]['text'] == reason
        assert act(owner, 'reopen', reason).status_code == 409
        act(admin, 'resolve', 'Second fix').raise_for_status()
        close_automatically()
        fixed = main.now().replace(microsecond=0)
        monkeypatch.setattr(main, 'now', lambda: fixed)
        for age, allowed in [(timedelta(days=60, seconds=1), False), (timedelta(days=60), True)]:
            with Session(main.engine) as session:
                session.get(main.Ticket, ticket['id']).closed_at = fixed - age
                session.commit()
            assert owner.get(path).json()['can_reopen'] is allowed
            assert act(owner, 'reopen', 'Again').status_code == (200 if allowed else 409)
        act(admin, 'resolve', 'Third fix').raise_for_status()
        act(owner, 'close', 'Verified').raise_for_status()
        assert not owner.get(path).json()['can_reopen']
        assert act(owner, 'reopen', reason).status_code == 409
        with Session(main.engine) as session:
            rows = session.scalars(select(waha.WhatsAppAssignmentOutbox).where(
                waha.WhatsAppAssignmentOutbox.ticket_id == ticket['id'])).all()
            assert len(rows) == 2
            for row in rows:
                row.next_attempt_at = fixed - timedelta(seconds=5)
            session.commit()
        waha.process_outbox(main.engine)
        waha.process_outbox(main.engine)
        messages = [msg for msg in sent if ticket['reference'] in msg]
        assert len(messages) == 2
        assert 'Fault Ticket Reopened' in messages[0] and reason in messages[0]
        assert 'Reporter' in messages[0] and assigned['assignee'] in messages[0]
