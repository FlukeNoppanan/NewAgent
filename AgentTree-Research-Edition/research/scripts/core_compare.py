"""Core-only static sequential versus AgentTree hierarchy, with real local Ollama.
Uses the copied SDK public run entry; no Studio, learning, tools, or web research.
"""
import argparse
from dataclasses import asdict,replace
from datetime import datetime,timezone
import json,os,time
from pathlib import Path
import httpx
from ollama import Client
import agenttree
from agenttree import AgentTree, AgentTreeConfig, RootAgent, ManagerAgent, SpecialistAgent, Task
from agenttree.core import ProviderTaskTriage, ProviderTaskDecomposer, ProviderManagerReviewer, ProviderFinalReviewer
from agenttree.core.root import ProviderRootSynthesizer
from agenttree.core.manager_output import ProviderManagerSynthesizer
from agenttree.providers import OllamaProvider,ProviderConfig,ProviderRequest

ROOT=Path(__file__).resolve().parents[1]


class BoundedProvider(OllamaProvider):
    def __init__(self, model, origin, seconds, token_limit, call_limit):
        super().__init__(ProviderConfig(provider_name='research-local',model=model,temperature=.3,max_tokens=1024),client=Client(host=origin,timeout=seconds))
        self.deadline=time.monotonic()+seconds;self.token_limit=token_limit;self.call_limit=call_limit;self.calls=[]
    def generate(self,request):
        spent=sum(r.get('output_tokens',0) for r in self.calls)
        remaining=self.token_limit-spent
        if remaining<=0 or len(self.calls)>=self.call_limit or time.monotonic()>=self.deadline:
            raise RuntimeError('Research comparison budget exhausted')
        request=replace(request,max_tokens=min(1024,request.max_tokens or 1024,remaining),temperature=.3)
        started=time.monotonic();entry={'prompt':request.prompt,'system':request.system_prompt,'requested_max_tokens':request.max_tokens}
        self.calls.append(entry)
        try:
            result=super().generate(request);usage=result.usage
            entry.update(output=result.content,input_tokens=usage.input_tokens if usage else None,output_tokens=usage.output_tokens if usage and usage.output_tokens is not None else request.max_tokens,usage_reported=bool(usage and usage.output_tokens is not None),seconds=time.monotonic()-started)
            return result
        except Exception as exc:
            entry.update(error=type(exc).__name__,seconds=time.monotonic()-started);raise


def exact(output,expected):
    if not isinstance(output,str):return None,0
    parsed=None
    for i,char in enumerate(output):
        if char!='{':continue
        try:item,_=json.JSONDecoder().raw_decode(output[i:])
        except ValueError:continue
        if isinstance(item,dict) and set(item)==set(expected):parsed=item
    return parsed,int(parsed==expected)


def static(provider,case):
    # Same three named roles and information. Fixed Specialist -> Manager -> Root.
    output=''
    for role,description in [('Specialist','Compute all requested fields using the input facts.'),('Manager','Review Specialist work independently, correct it when necessary.'),('Root','Synthesize the checked intermediate result and return only the requested JSON.')]:
        response=provider.generate(ProviderRequest(prompt=case['prompt']+'\nPrior role output: '+output,system_prompt=role+': '+description))
        output=response.content
    return output,[],'completed'


def proposed(provider,case):
    root=RootAgent(id='root',name='Root',description='Synthesize the checked intermediate result and return requested JSON.',capabilities=('coordination',))
    manager=ManagerAgent(id='manager',name='Manager',description='Review Specialist work independently, correct it when necessary.',capabilities=('analysis',))
    worker=SpecialistAgent(id='specialist',name='Specialist',description='Compute all requested fields using input facts.',capabilities=('analysis',))
    tree=AgentTree(root_agent=root,triage=ProviderTaskTriage(provider),decomposer=ProviderTaskDecomposer(provider),manager_reviewer=ProviderManagerReviewer(provider),final_reviewer=ProviderFinalReviewer(provider),root_synthesizer=ProviderRootSynthesizer(provider),manager_synthesizer=ProviderManagerSynthesizer(provider),config=AgentTreeConfig(max_manager_revisions=2,max_final_revisions=1,provider_streaming=False))
    tree.register_manager(manager);tree.register_specialist(manager,worker);tree.register_provider(provider)
    for agent in (root,manager,worker):tree.bind_provider(agent,provider)
    result=tree.run(Task(objective=case['prompt'],metadata={'require_team_execution':True}))
    return result.final_output,[event.to_dict() for event in result.trace.events],result.status.value


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--cases',type=Path,default=ROOT/'cases/smoke.json');parser.add_argument('--limit',type=int,default=5);parser.add_argument('--repeats',type=int,default=1);parser.add_argument('--model',default=os.environ.get('RESEARCH_OLLAMA_MODEL','qwen3-fast-instruct:latest'));parser.add_argument('--origin',default=os.environ.get('RESEARCH_OLLAMA_ORIGIN','http://127.0.0.1:11434'));parser.add_argument('--seconds',type=int,default=240);parser.add_argument('--completion-tokens',type=int,default=4096);parser.add_argument('--calls',type=int,default=24);parser.add_argument('--out',type=Path,default=ROOT/'results/core-comparison.jsonl');args=parser.parse_args()
    assert '/research/core/src/' in str(agenttree.__file__) or Path(agenttree.__file__).resolve().is_relative_to(ROOT.parent/'core/src'),agenttree.__file__
    with httpx.Client(timeout=10,trust_env=False) as client:
        tag=next(m for m in client.get(args.origin+'/api/tags').raise_for_status().json()['models'] if m['name']==args.model)
        parameters=client.post(args.origin+'/api/show',json={'model':args.model}).raise_for_status().json().get('parameters')
    args.out.parent.mkdir(parents=True,exist_ok=True);cases=json.loads(args.cases.read_text())[:args.limit]
    for repeat in range(args.repeats):
        for index,case in enumerate(cases):
            order=[('static',static),('agenttree',proposed)];order=order if (index+repeat)%2==0 else list(reversed(order))
            for method,execute in order:
                provider=BoundedProvider(args.model,args.origin,args.seconds,args.completion_tokens,args.calls);started=time.monotonic();output=None;trace=[];error=None
                try:output,trace,status=execute(provider,case)
                except Exception as exc:status='failed';error=type(exc).__name__
                parsed,accuracy=exact(output,case['expected']);accuracy=accuracy if status=='completed' else 0
                actual=parsed or {};fields=sum(type(actual.get(k)) is type(v) and actual.get(k)==v for k,v in case['expected'].items()) if status=='completed' else 0
                row={'trial':{'case':case['id'],'repeat':repeat,'method':method},'category':case['category'],'status':status,'error':error,'expected':case['expected'],'actual':output,'accuracy':accuracy,'preserved_fields':fields,'required_fields':len(case['expected']),'seconds':time.monotonic()-started,'model':args.model,'model_digest':tag['digest'],'parameters':parameters,'budget':{'seconds':args.seconds,'calls':args.calls,'completion_tokens':args.completion_tokens,'per_call':1024,'temperature':.3},'model_calls':len(provider.calls),'input_tokens_reported':sum(c.get('input_tokens') or 0 for c in provider.calls),'output_tokens_reported_or_reserved':sum(c.get('output_tokens',0) for c in provider.calls),'usage_complete':all(c.get('usage_reported',False) for c in provider.calls),'calls':provider.calls,'trace':trace,'revision_events':sum('revision' in t.get('event_type','') and 'requested' in t.get('event_type','') for t in trace)}
                with args.out.open('a') as f:f.write(json.dumps(row,ensure_ascii=False,default=str)+'\n')
                print(json.dumps({'case':case['id'],'method':method,'status':status,'accuracy':accuracy,'seconds':round(row['seconds'],2)}),flush=True)


if __name__=='__main__':main()
