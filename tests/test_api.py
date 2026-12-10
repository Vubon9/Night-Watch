from fastapi.testclient import TestClient
from app.main import app, _nights

client=TestClient(app)

def test_health():
    assert client.get('/health').json()=={'status':'ok'}

def test_session_and_credit():
    sid='TEST-SESSION'
    _nights.pop(sid,None)
    start={'session_id':sid,'seq':1,'type':'SESSION_START','ts':'2026-12-10T18:00:00+06:00','received_at':'2026-12-10T18:00:00+06:00','config':{'night_start':'2026-12-10T18:00:00+06:00','night_end':'2026-12-10T22:00:00+06:00','hold_capacity_per_hour':2,'gap_timeout_ms':1500,'accounts':[{'account_id':'A-1','customer_id':'C-1','balance':1000}],'rules':{'version':'v1','default':{'decision':'APPROVE','reason':'NONE'},'rules':[]}}}
    assert client.post('/decide',json=start).json()['decision']=='ACK'
    credit={'session_id':sid,'seq':2,'type':'SALARY_CREDIT','ts':'2026-12-10T18:01:00+06:00','received_at':'2026-12-10T18:01:00+06:00','customer':{'id':'C-1'},'account_id':'A-1','amount':500,'source':'Employer'}
    out=client.post('/decide',json=credit).json()
    assert out['decision']=='APPROVE' and out['balance_after']==1500
