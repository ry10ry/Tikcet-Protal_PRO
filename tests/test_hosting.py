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

        def send(items, token=None):
            return client.post(path+'upload', headers=H, json=dict(files=items, confirm=token))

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
        assert send(changed, update['token']).json()['saved'] == 1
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
