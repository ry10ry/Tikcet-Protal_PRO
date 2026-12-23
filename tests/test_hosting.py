from fastapi.testclient import TestClient
from test_services import H, P, app, login
from app.hosting import CODES, parse, Upload

CSV = ('\ufeffService,Service total,1/5/2026,1/6/2026\n'
       '"Test, service($)",, - ,"1,200.01"\nTax($),,0,2\nTotal costs($),,0,1202.01\n')


def test_hosting_access_and_monthly_revisions():
    with TestClient(app) as admin, TestClient(app) as client:
        path = '/api/hosting/'
        assert client.get(path+'data').status_code == 401
        login(admin, 'admin@example.com')
        email = 'hosting@example.com'
        uid = admin.post('/api/users', headers=H, json=dict(
            name='Billing', email=email, password=P, role='requester')).raise_for_status().json()['id']
        login(client, email)
        grant = path+'access/'+str(uid)
        view = dict(view=True, upload=False)
        upload = dict(view=False, upload=True)
        assert client.post(grant, headers=H, json=view).status_code == 403
        assert client.get(path+'access').status_code == 403
        for c in (admin, client):
            assert c.get(path+'page').status_code == 403
            assert c.get(path+'data').status_code == 403
        files = [dict(name=f'costs_{code}.csv', content=CSV) for code in CODES]

        def send(items, token=None, approved=False):
            return client.post(path+'upload', headers=H, json=dict(files=items, confirm=token, confirm_replacements=approved))

        assert send(files).status_code == 403
        admin.post(grant, headers=H, json=upload).raise_for_status()
        assert client.get(path+'data').status_code == 403
        assert client.post(path+'upload', json=dict(files=files)).status_code == 403
        assert send(files[:1]*2).status_code == 422
        for invalid in ['1/4/2026', '1/1/2036', '1/6/2026', '2/5/2026']:
            assert send([dict(files[0], content=CSV.replace('1/5/2026', invalid))]).status_code == 422
        assert send([files[0], dict(files[1], name='wrong.csv')]).status_code == 422
        preview = send(files).raise_for_status().json()
        assert len(preview['preview']) == 12
        assert send(files, preview['token']).json()['saved'] == 12
        assert send(files, preview['token']).status_code == 409
        assert send(files, send(files).json()['token']).json()['saved'] == 0
        changed = [dict(files[0], content=CSV.replace('1202.01', '1202.02'))]
        update = send(changed).json()
        assert [r['state'] for r in update['preview']] == ['Unchanged', 'Replace']
        assert 'history' not in update['preview'][1]  # Upload alone cannot read prior charges.
        assert send(changed, update['token']).status_code == 409
        admin.post(grant, headers=H, json=dict(view=True, upload=True)).raise_for_status()
        assert send(changed, update['token'], True).status_code == 409
        update = send(changed).json()
        assert update['preview'][1]['history'] == dict(previous=120201, delta=1, services=[])
        assert send(changed, update['token'], True).json()['saved'] == 1
        admin.post(grant, headers=H, json=view).raise_for_status()
        assert send(files).status_code == 403
        assert client.get(path+'page').status_code == 200
        result = client.get(path+'data').json()['records']
        assert result['PRD_EZ']['2026-06']['total'] == 120202
        assert result['SIT_IZ']['2026-06']['total'] == 120201
        assert result['PRD_EZ']['2026-05']['services'] == {'Tax': 0}
        note = dict(code='PRD_EZ', month='2026-06', service='Test, service', text='Review')
        assert client.post(path+'remarks', json=note, headers=H).json()['author'] == 'Billing'
        assert client.get(path+'data').json()['notes'][-1]['text'] == 'Review'
        admin.post(grant, headers=H, json=dict(view=False, upload=False)).raise_for_status()
        assert client.get(path+'data').status_code == 403
        assert client.post(path+'remarks', json=note, headers=H).status_code == 403


def test_calendar_and_amounts():
    _, bills = parse(Upload(name='costs_SIT_IZ.csv', content=CSV.replace('1/6/2026','1/12/2035')))
    assert bills['2035-12']['services']['Test, service'] == 120001


def test_both_layouts_and_empty_leading_month():
    horizontal = ('Service,Service total,1/4/2026,1/5/2026,1/1/2027\n'
                  'A($),,,,-2.345\nB($),,,0,2.71E-07\nTotal costs($),,0,0,-2.344999729\n')
    vertical = ('\ufeffService,A($),B($),Total costs($)\nService total,,,\n'
                '1/4/2026,,,0\n1/5/2026,,0,0\n1/1/2027,-2.345,2.71E-07,-2.344999729\n')
    for text in (horizontal, vertical):
        _, bills = parse(Upload(name='costs_UAT_IZ.csv', content=text))
        assert bills == {'2026-05': {'services': {'B': 0}, 'total': 0},
                         '2027-01': {'services': {'A': -235, 'B': 0}, 'total': -234}}


def test_invalid_transposed_and_nonempty_earlier_month():
    import pytest
    for row in ('1/4/2026,,1e-8', '1/4/2026,2e-8,0', '1/4/2026,0,0', '1/5/2026,0,0',
                '1/6/2026,1', '1/6/2026,1E+40,0', '1/6/2026,NaN,0'):
        text = f'Service,A($),Total costs($)\nService total,,\n{row}\n1/5/2026,1,1\n'
        with pytest.raises(ValueError):
            parse(Upload(name='costs_SIT_EZ.csv', content=text))


def test_review_mixed_batch_before_writing():
    with TestClient(app) as admin:
        login(admin, 'admin@example.com')
        uid = admin.get('/api/me').json()['id']
        grant = f'/api/hosting/access/{uid}'
        admin.post(grant, headers=H, json=dict(view=True, upload=True)).raise_for_status()

        def submit(text, token=None, approved=False):
            files = [dict(name='costs_PRD_IZ.csv', content=text)]
            return admin.post('/api/hosting/upload', headers=H,
                              json=dict(files=files, confirm=token, confirm_replacements=approved))

        def current():
            return admin.get('/api/hosting/data').json()['records']['PRD_IZ']

        before = 'Service,Service total,1/1/2030\nA,,10\nB,,5\nTax,,0\nTotal costs($),,15\n'
        after = ('Service,Service total,1/1/2030,1/2/2030\nA,,13,7\nC,,2,\n'
                 'Total costs($),,15,7\n')
        submit(before, submit(before).json()['token']).raise_for_status()
        preview = submit(after).json()
        first, second = preview['preview']
        assert second['state'] == 'New' and 'history' not in second
        assert first['history'] == dict(previous=1500, delta=0, services=[
            dict(service='B', previous=500, incoming=None, delta=-500),
            dict(service='A', previous=1000, incoming=1300, delta=300),
            dict(service='C', previous=None, incoming=200, delta=200),
            dict(service='Tax', previous=0, incoming=None, delta=0),
        ])
        assert submit(after, preview['token']).status_code == 409
        assert current()['2030-01']['services']['A'] == 1000 and '2030-02' not in current()
        assert submit(after, preview['token'], True).json()['saved'] == 2
        assert current()['2030-01']['services'] == {'A': 1300, 'C': 200}
        assert current()['2030-02']['total'] == 700
        assert submit(after, preview['token'], True).status_code == 409
        admin.post(grant, headers=H, json=dict(view=False, upload=False)).raise_for_status()


def test_delete_restore_with_cumulative_upload():
    with TestClient(app) as admin:
        login(admin, 'admin@example.com')
        path = '/api/hosting/'
        uid = admin.get('/api/me').json()['id']
        grant = path + 'access/' + str(uid)
        rights = dict(view=True, upload=True)
        admin.post(grant, headers=H, json=rights).raise_for_status()
        files = [dict(name='costs_UAT_IZ.csv', content=CSV.replace('2026', '2034'))]

        def post(route, **body):
            return admin.post(path + route, headers=H, json=body)

        def data():
            return admin.get(path + 'data').raise_for_status().json()

        token = post('upload', files=files).json()['token']
        post('upload', files=files, confirm=token).raise_for_status()
        bill = dict(code='UAT_IZ', month='2034-06', revision=1, reason='Mistake', confirm=True)
        note = dict(code='UAT_IZ', month='2034-06', service='Tax', text='Check')
        post('remarks', **note).raise_for_status()
        before = data()
        stale = post('upload', files=files).json()['token']
        assert post('bills/delete', **bill).status_code == 403
        assert admin.get(path + 'audit').status_code == 403
        admin.post(grant, headers=H, json=dict(**rights, delete=True)).raise_for_status()
        assert post('bills/delete', **dict(bill, confirm=False)).status_code == 422
        assert post('bills/delete', **dict(bill, reason='  ')).status_code == 422
        post('bills/delete', **bill).raise_for_status()
        assert post('bills/delete', **bill).status_code == 409
        assert post('remarks', **note).status_code == 422
        assert post('upload', files=files, confirm=stale).status_code == 409
        files[0]['content'] = files[0]['content'].replace('1/5/2034', '1/7/2034')
        preview = post('upload', files=files).json()
        assert {r['state'] for r in preview['preview']} == {'New', 'Skipped (deleted)'}
        assert post('upload', files=files, confirm=preview['token']).json()['saved'] == 1
        after = data()
        assert after['deleted'][0]['revision'] == 2
        assert after['notes'] == before['notes'][:-1]
        assert '2034-06' not in after['records']['UAT_IZ']
        assert after['records']['UAT_IZ']['2034-05'] == before['records']['UAT_IZ']['2034-05']
        assert after['records']['PRD_EZ'] == before['records']['PRD_EZ']
        bill.update(revision=2, reason='Verified')
        admin.post(grant, headers=H, json=rights).raise_for_status()
        assert not data()['deleted']
        assert post('bills/restore', **bill).status_code == 403
        admin.post(grant, headers=H, json=dict(view=True, upload=False, delete=True)).raise_for_status()
        post('bills/restore', **bill).raise_for_status()
        restored = data()
        assert restored['notes'] == before['notes']
        assert restored['records']['UAT_IZ']['2034-06'] == dict(
            before['records']['UAT_IZ']['2034-06'], revision=3)
        log = admin.get(path + 'audit').json()
        assert [(a['actor'], a['action'], a['reason']) for a in log[:2]] == [
            (uid, 'restore', 'Verified'), (uid, 'delete', 'Mistake')]
        admin.post(grant, headers=H, json=rights).raise_for_status()
