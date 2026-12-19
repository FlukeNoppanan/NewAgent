"""Fail closed before migration unless this is the isolated research database."""
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

url = urlsplit(os.environ['AGENTTREE_STUDIO_DATABASE_URL'])
if (url.hostname, url.port, url.path, url.username) != ('research-db', 5432, '/agenttree_research', 'research'):
    raise SystemExit('Research Edition requires its own research-db/agenttree_research database.')
if os.environ.get('AGENTTREE_STUDIO_RUNTIME_STORE') != '/research-storage/runtime.sqlite':
    raise SystemExit('Research Edition requires its dedicated runtime volume.')
import agenttree
if not Path(agenttree.__file__).resolve().is_relative_to(Path('/research/core/src')):
    raise SystemExit('Core import must resolve to the Research Edition copy.')
from backend.db.session import initialize_database, SessionLocal
from backend.learning.store import POLICY_SCOPE
from backend.models.runtime_policy import RuntimePolicy
from backend.services.auth_service import AuthService

initialize_database()
with SessionLocal() as db:
    AuthService(db).bootstrap(os.environ['AGENTTREE_STUDIO_ADMIN_USERNAME'], os.environ['AGENTTREE_STUDIO_ADMIN_PASSWORD'])
    row = db.get(RuntimePolicy, POLICY_SCOPE)
    if row is None:
        row = RuntimePolicy(scope=POLICY_SCOPE)
        db.add(row)
    row.values = {**(row.values or {}), 'memory_enabled': False, 'research_enabled': False,
                  'knowledge_retention': False, 'auto_resume': False, 'native_ann_enabled': False}
    db.commit()
print('Research Edition: isolated database, local Core source and Learning: Disabled', flush=True)
os.execvp(sys.argv[1], sys.argv[1:])
