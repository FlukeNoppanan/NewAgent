"""Qualify an explicitly configured local Ollama model in the research DB."""
import json
import os
from time import monotonic
from urllib.parse import urlsplit

import httpx
from sqlalchemy import select

assert urlsplit(os.environ['AGENTTREE_STUDIO_DATABASE_URL']).path == '/agenttree_research'
origin = os.environ['RESEARCH_OLLAMA_ORIGIN']
model = os.environ['RESEARCH_OLLAMA_MODEL']
assert model and urlsplit(origin).hostname in {'host.docker.internal', 'localhost', '127.0.0.1'}
from backend.db.session import SessionLocal
from backend.models.provider import ProviderConnection
from backend.schemas.provider import ProviderCreate
from backend.services.provider_service import ProviderService
from backend.services.model_discovery_service import ModelDiscoveryService
from backend.services.runtime_policy import model_policy

with httpx.Client(timeout=20, trust_env=False) as client:
    tag = next(item for item in client.get(origin+'/api/tags').raise_for_status().json()['models'] if item['name']==model)
    show=client.post(origin+'/api/show',json={'model':model}).raise_for_status().json()
with SessionLocal() as db:
    provider=db.scalar(select(ProviderConnection).where(ProviderConnection.name=='Research local Ollama'))
    if provider is None:
        provider=ProviderService(db).create(ProviderCreate(name='Research local Ollama',provider_type='ollama',base_url=origin))
    service=ModelDiscoveryService(db)
    service.test_connection(provider.id)
    service.discover_catalog(provider.id)
    started=monotonic()
    result=service.verify_model(provider.id,model)
    print(json.dumps({'provider_id':provider.id,'model_id':result.model.id,'model':model,'tag':tag,'parameters':show.get('parameters'),
        'qualification_status':result.model.qualification_status,'qualification_seconds':monotonic()-started,
        'runtime_policy':model_policy(db,provider.id,model),'qualification':result.model.model_dump(mode='json')},default=str,indent=2))
