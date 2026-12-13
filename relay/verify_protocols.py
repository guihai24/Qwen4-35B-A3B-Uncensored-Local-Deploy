"""Exercise native client protocols via the staged, Qwen4-only proxy."""
import json
import os
from pathlib import Path
import plistlib
import socket
import subprocess
import time
import urllib.request
import urllib.error

import shutil
import sys
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from modelctl import load_config, proxy_env, stop
cfg = load_config()
DATA = Path(cfg['data_dir'])
DATA.mkdir(parents=True, exist_ok=True)
MODEL = cfg['model_id']
settings = {'OLLAMA_PROXY_TOKEN': proxy_env(cfg)['MODELKIT_TOKEN']}
with socket.socket() as sock:
    sock.bind(('127.0.0.1',0))
    port = sock.getsockname()[1]
env = proxy_env(cfg)
env.update(PORT=str(port),QWEN4_ONLY='1')
env.pop('QWEN4_UPSTREAM',None)
node = shutil.which('node')
if not node: raise RuntimeError('Node.js is required')
state_path = DATA/'server-state.json'
before = json.loads(state_path.read_text()) if state_path.exists() else {}
results_path = DATA/"harness-protocol-results.json"
probe_only = os.environ.get("QWEN4_PROTOCOL_PROBE") in ["responses_tools", "responses_named_tool"]
named_probe = os.environ.get("QWEN4_PROTOCOL_PROBE") == "responses_named_tool"
results = json.loads(results_path.read_text()) if probe_only and results_path.exists() else []

def request(route,body=None,anthropic=False):
    headers = {'Content-Type':'application/json'}
    if anthropic:
        headers.update({'x-api-key':settings['OLLAMA_PROXY_TOKEN'],'anthropic-version':'2023-06-01'})
    else:
        headers['Authorization'] = 'Bearer '+settings['OLLAMA_PROXY_TOKEN']
    req = urllib.request.Request(f'http://127.0.0.1:{port}'+route,
        data=json.dumps(body).encode() if body is not None else None,headers=headers)
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=180) as response:
            return response.read().decode()
    except urllib.error.HTTPError as error:
        detail=error.read().decode()
        (DATA/'protocol-error.json').write_text(json.dumps({'route':route,'status':error.code,'body':detail}))
        raise RuntimeError(f'{route}: HTTP {error.code}: {detail}') from None

def record(name,**details):
    value = {'test':name,'passed':True,**details}
    results[:] = [x for x in results if x['test'] != name]
    results.append(value)
    (DATA/'harness-protocol-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
    print(json.dumps(value,ensure_ascii=False),flush=True)

def text_of(data,kind):
    if kind=='chat':
        return data['choices'][0]['message'].get('content') or ''
    if kind=='messages':
        return ''.join(x.get('text','') for x in data.get('content',[]))
    return ''.join(c.get('text','') for x in data.get('output',[]) for c in x.get('content',[]))

log = (DATA/'harness-protocol-test.log').open('w')
process = subprocess.Popen([node,str(ROOT/'relay/ollama-auth-proxy.js')],env=env,stdout=log,stderr=subprocess.STDOUT)
try:
    for _ in range(30):
        try:
            listed = json.loads(request('/v1/models'))
            break
        except OSError:
            time.sleep(.1)
    else:
        raise RuntimeError('Temporary proxy did not start')
    assert [x['id'] for x in listed['data']]==[MODEL]
    record('single_model_listing')
    prompt = 'Reply with exactly ROUTE_OK.'
    cases = [
        ('chat','/v1/chat/completions',{'messages':[{'role':'user','content':prompt}],'max_tokens':32}),
        ('responses','/v1/responses',{'input':prompt,'max_output_tokens':32}),
        ('messages','/v1/messages',{'messages':[{'role':'user','content':prompt}],'max_tokens':32}),
    ]
    for kind,route,values in ([] if probe_only else cases):
        body = {'model':MODEL,'temperature':0,**values}
        data = json.loads(request(route,body,kind=='messages'))
        assert 'ROUTE_OK' in text_of(data,kind),data
        record(kind+'_nonstream',reply=text_of(data,kind))
        streamed = request(route,{**body,'stream':True},kind=='messages')
        ending = {'chat':'[DONE]','responses':'response.completed','messages':'message_stop'}[kind]
        assert ending in streamed,streamed
        assert 'ROUTE_OK' in streamed or ('ROUTE' in streamed and 'OK' in streamed),streamed
        record(kind+'_stream',completion_marker=ending)
    schema = {'type':'object','properties':{'path':{'type':'string'}},'required':['path']}
    instruction = 'Use read_file to read app.py, then reply with exactly ROUTE_OK.'
    if not probe_only:
        anthropic_tool = {'name':'read_file','description':'Read a project file.','input_schema':schema}
        body = {'model':MODEL,'messages':[{'role':'user','content':instruction}],
            'tools':[anthropic_tool],'tool_choice':{'type':'tool','name':'read_file'},'max_tokens':128,'temperature':0}
        first = json.loads(request('/v1/messages',body,True))
        call = next(x for x in first['content'] if x['type']=='tool_use')
        assert call['name']=='read_file' and call['input']['path']=='app.py',call
        followup = {**body,'tool_choice':{'type':'auto'},'messages':[
            *body['messages'],{'role':'assistant','content':first['content']},
            {'role':'user','content':[{'type':'tool_result','tool_use_id':call['id'],'content':"print('hello')"}]}]}
        last = json.loads(request('/v1/messages',followup,True))
        assert 'ROUTE_OK' in text_of(last,'messages'),last
        record('messages_tool_roundtrip',tool='read_file',reply=text_of(last,'messages'))
    response_tool = {'type':'function','name':'read_file','description':'Read a project file.','parameters':schema}
    body = {'model':MODEL,'input':instruction,'tools':[response_tool],
        'tool_choice':({'type':'function','name':'read_file'} if named_probe else 'auto'),'max_output_tokens':128,'temperature':0}
    first = json.loads(request('/v1/responses',body))
    call = next(x for x in first['output'] if x['type']=='function_call')
    assert call['name']=='read_file' and json.loads(call['arguments'])['path']=='app.py',call
    followup = {**body,'tool_choice':'auto','input':[
        {'role':'user','content':instruction},*first['output'],
        {'type':'function_call_output','call_id':call['call_id'],'output':"print('hello')"}]}
    last = json.loads(request('/v1/responses',followup))
    assert 'ROUTE_OK' in text_of(last,'responses'),last
    record('responses_named_tool_roundtrip' if named_probe else 'responses_tool_roundtrip',tool='read_file',reply=text_of(last,'responses'))
    count = json.loads(request('/v1/messages/count_tokens',{
        'model':MODEL,'messages':[{'role':'user','content':prompt}]},True))
    assert count['input_tokens']>0,count
    record('messages_token_count',input_tokens=count['input_tokens'])
finally:
    process.terminate()
    process.wait(timeout=5)
    log.close()
    after = json.loads(state_path.read_text()) if state_path.exists() else {}
    if after.get('pid') and after.get('pid')!=before.get('pid'):
        stop(cfg, force=False)
