"""Read-only profile endpoints for the standalone Research Edition."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from backend.db.session import get_db
from backend.learning.store import policy

router = APIRouter()


@router.get('/architect/experience/readiness')
def readiness():
    return {'memory_enabled': False, 'research_enabled': False, 'search': 'unconfigured',
            'embedding_model': None, 'embedding_available': False, 'native_vector': None}


@router.get('/runtime-settings/learning')
def learning_policy(db: Session = Depends(get_db)):
    effective = policy(db)
    return {'revision': 0, 'values': effective, 'defaults': effective}


@router.put('/runtime-settings/learning')
def deny_learning_changes():
    raise HTTPException(409, 'Learning is disabled in AgentTree Research Edition.')
