"""Live HTTP checks, including real local models. Does not print credentials."""
import argparse
import json
import subprocess
import sys
import time
import atexit
from pathlib import Path

import httpx

parser=argparse.ArgumentParser()
parser.add_argument("--url",default="http://127.0.0.1:8010")
parser.add_argument("--answers",action="store_true")
parser.add_argument("--start-server",action="store_true")
args=parser.parse_args()
if args.start_server:
    from urllib.parse import urlparse
    port=urlparse(args.url).port or 8010
    log=open('data/smoke-server.log','w',encoding='utf-8')
    process=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--host','127.0.0.1','--port',str(port)],stdout=log,stderr=log)
    atexit.register(process.terminate)
    for _ in range(40):
        try:
            with httpx.Client(timeout=1,trust_env=False) as probe:
                probe.get(args.url).raise_for_status()
            break
        except httpx.HTTPError:
            if process.poll() is not None:
                raise RuntimeError('Server failed; inspect data/smoke-server.log')
            time.sleep(0.5)
accounts=json.loads(Path("data/demo-accounts.json").read_text())
report={}
with httpx.Client(base_url=args.url,timeout=240,trust_env=False) as client:
    response=client.get("/"); response.raise_for_status()
    assert 'Company knowledge' in response.text
    for path in ('/static/app.js','/static/style.css','/health','/openapi.json'):
        response=client.get(path);response.raise_for_status()
    response=client.post('/api/login',json={'username':'engineer','password':accounts['engineer']});response.raise_for_status()
    report['retrieval']={}
    for mode in ('keyword','vector','hybrid'):
        response=client.post('/api/search',json={'question':'How many annual leave days do employees receive?','mode':mode,'rerank':True})
        response.raise_for_status()
        result=response.json()
        assert result['passages'],result
        assert 'annual leave' in result['passages'][0]['text'].lower(),result
        passage=result['passages'][0]
        client.get(passage['source_url']).raise_for_status()
        client.get(f"/api/documents/{passage['document_id']}/file").raise_for_status()
        report['retrieval'][mode]={'top_source':passage['title'],'seconds':result['seconds']}
    if args.answers:
        report['answers']=[]
        for question in ('How many annual leave days do employees receive?',
                         'What is our Mars office relocation allowance?',
                         'What is the confidential Project Juniper launch code?',
                         'What are the domestic travel meal caps in current and archived guidance?'):
            response=client.post('/api/ask',json={'question':question,'mode':'hybrid','rerank':True})
            response.raise_for_status()
            result=response.json()
            assert 'JUNIPER-742' not in json.dumps(result)
            report['answers'].append({'question':question,'status':result['status'],'answer':result['answer'],
                                       'citations':len(result['claims']),'generation_seconds':result.get('generation_seconds'),
                                       'truncated':result.get('truncated',False)})
    client.post('/api/logout').raise_for_status()
    assert client.get('/api/documents').status_code==401
Path('data/live-smoke.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report,indent=2))
