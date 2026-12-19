"""Real research-only Studio API and provider validation. Run in research backend."""
import json
import os
import time
from pathlib import Path
from uuid import uuid4
from urllib.parse import urlsplit
import httpx
from sqlalchemy import select

assert urlsplit(os.environ['AGENTTREE_STUDIO_DATABASE_URL']).path=='/agenttree_research'
from backend.db.session import SessionLocal
from backend.models.provider import ProviderConnection, ProviderModel

ROOT=Path('/research-storage/validation');ROOT.mkdir(exist_ok=True)
CHAT='/api/workspace/chats'


def save(name,value):
    (ROOT/(name+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2,default=str)+'\n')


def main():
    with SessionLocal() as db:
        provider=db.scalar(select(ProviderConnection).where(ProviderConnection.name=='Research local Ollama'))
        model=db.scalar(select(ProviderModel).where(ProviderModel.provider_connection_id==provider.id,ProviderModel.model_id==os.environ['RESEARCH_OLLAMA_MODEL']))
        model_id, model_name, provider_id=model.id,model.model_id,provider.id
    results={}
    with httpx.Client(base_url='http://127.0.0.1:8000',timeout=20,trust_env=False) as client:
        def get(path):return client.get(path).raise_for_status().json()
        def post(path,data):return client.post(path,json=data).raise_for_status().json()
        def save_step(name,data):results[name]=data;save('acceptance',results);print(name, data.get('pass'),flush=True)
        post('/api/auth/login',{'username':os.environ['AGENTTREE_STUDIO_ADMIN_USERNAME'],'password':os.environ['AGENTTREE_STUDIO_ADMIN_PASSWORD']})
        health=get('/api/system-health');save_step('health',{'pass':health['status']=='ok','health':health})
        readiness=get('/api/architect/experience/readiness');control=client.put('/api/runtime-settings/learning',json={})
        denied=client.post('/api/architect/jobs',params={'submission':str(uuid4())},json={'requirements':'Test disabled learning deliberately.','architect_model_id':model_id,'learning':{'retain':True}})
        save_step('learning_profile',{'pass':not readiness['memory_enabled'] and not readiness['research_enabled'] and control.status_code==409 and denied.status_code==422,'readiness':readiness,'enable_http':control.status_code,'architect_learning_http':denied.status_code})
        def turn(room,prompt,mode='fast',limit=240):
            began=time.monotonic();req={'request_id':str(uuid4()),'text':prompt,'execution_mode':mode};post(CHAT+'/'+room+'/messages',req)
            while time.monotonic()-began<limit:
                state=get(CHAT+'/'+room)
                replies=[m for m in state['messages'] if m['role']=='assistant']
                if replies and replies[-1]['status'] in ('completed','failed','cancelled'):break
                time.sleep(2)
            return {'seconds':time.monotonic()-began,'room':state,'answer':replies[-1] if replies else None}
        direct=post(CHAT,{'assistant_model_id':model_id});r1=turn(direct['id'],'Calculate 12 + 19. Answer with just the number.');r2=turn(direct['id'],'Add 4 to your previous answer. Answer with just the number.')
        save_step('direct',{'pass':r1['answer']['text'].strip()=='31' and r2['answer']['text'].strip()=='35','first':r1,'second':r2})
        # Architect baseline uses a precise three-role requirement and the current staged architecture.
        brief='Create exactly three agents: one Root delivery lead, one Manager checking the invoice, one Specialist computing the invoice. The manager must be a child of Root and the Specialist must be a child of that Manager. No tools or external facts. Task: analyze an invoice with A 2 units at 7 baht, B 3 units at 9 baht; independently check and return the subtotals and grand total.'
        job_payload={'requirements':brief,'architect_model_id':model_id,'max_agents':3,'budget':'balanced','configuration':{'model_mode':'automatic','count_mode':'manual','strategy':'balanced'}}
        try:
            began=time.monotonic();job=client.post('/api/architect/jobs',params={'submission':str(uuid4())},json=job_payload).raise_for_status().json();job_id=job.get('id') or job.get('job_id');path='/api/architect/jobs/'+job_id
            while time.monotonic()-began<300:
                job=get(path)
                if job['state'] in ('completed','succeeded','failed','blocked','cancelled','stopped','ready'):break
                time.sleep(3)
            stages=get(path+'/stages');save_step('architect_generation',{'pass':job['state'] in ('completed','succeeded','ready'),'job':job,'stages':stages,'seconds':time.monotonic()-began,'request':job_payload})
            proposal=client.get(path+'/proposal')
            if proposal.status_code==200:
                signed=proposal.json();created=post('/api/architect/drafts',{**signed,'approved_tools':[],'name':'Research architect invoice team'});validation=post(f"/api/architect/drafts/{created['id']}/approve",{'expected_version_id':created['current_version_id'],'expected_updated_at':created['updated_at'],'reviewed':True});save_step('architect_saved',{'pass':validation['valid'],'proposal':signed,'tree':created,'validation':validation})
            else:save_step('architect_saved',{'pass':False,'http':proposal.status_code})
        except Exception as exc:save_step('architect_exception',{'pass':False,'type':type(exc).__name__,'message':str(exc).split('\n')[0][:500]})
        ids=[str(uuid4()) for _ in range(3)]
        common={'provider_connection_id':provider_id,'model_id':model_name,'settings':{'fallback_policy':'off'}}
        agents=[{**common,'id':ids[0],'agent_type':'root','name':'Delivery lead','description':'Delegate invoice analysis to the manager and synthesize reviewed JSON.','capabilities':['coordination']},{**common,'id':ids[1],'agent_type':'manager','parent_agent_id':ids[0],'name':'Independent reviewer','description':'Assign calculations to the specialist, independently verify subtotals and sum, and return approved deliverable.','capabilities':['analysis']},{**common,'id':ids[2],'agent_type':'specialist','parent_agent_id':ids[1],'name':'Invoice analyst','description':'Calculate invoice subtotals precisely, preserve identifiers and deliver all required fields.','capabilities':['analysis']}]
        team=post('/api/trees',{'name':'Research manual invoice team','agents':agents,'tool_assignments':[]});validation=post('/api/trees/'+team['id']+'/validate?mark_ready=true',{});save_step('manual_team',{'pass':validation['valid'],'team_id':team['id'],'version':team['current_version_id'],'agents':agents,'validation':validation})
        prompt='Your hierarchical team must independently verify the input invoice, assigning the analysis to the Manager and Specialist. A has 2 units at 7 baht, B has 3 units at 9 baht. Calculate A subtotal, B subtotal and grand total. No external tools. Return a JSON object with a_subtotal, b_subtotal, grand_total.'
        for mode in ('fast','deep'):
            room=post(CHAT,{'tree_id':team['id']}); outcome=turn(room['id'],prompt,mode)
            answer=outcome['answer'];run_id=answer.get('run_id') if answer else None
            trace=None
            if run_id:
                detail=client.get('/api/runs/'+run_id)
                if detail.status_code==200:trace=detail.json()
                else:
                    detail=client.get('/api/studio/runs/'+run_id)
                    if detail.status_code==200:trace=detail.json()
            text=(answer or {}).get('text',''); expected={'a_subtotal':14,'b_subtotal':27,'grand_total':41}
            correct=False
            for i,c in enumerate(text):
                if c=='{':
                    try: item,_=json.JSONDecoder().raw_decode(text[i:]);correct=correct or item==expected
                    except ValueError:pass
            save_step('manual_'+mode,{'pass':correct and answer['status']=='completed','run_id':run_id,'correct':correct,'expected':expected,'outcome':outcome,'trace':trace})
            if mode=='fast':
                follow=turn(room['id'],'Using the verified grand total, add 5. Answer with just the number.');save_step('manual_followup',{'pass':(follow['answer'] or {}).get('text','').strip()=='46','followup':follow})
        save_step('room_reopened',{'pass':get(CHAT+'/'+direct['id'])['messages']==r2['room']['messages'],'room_id':direct['id']})


if __name__=='__main__':main()
