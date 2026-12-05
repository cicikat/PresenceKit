"""Legacy food store inspection + generic domain migration controls.

ABCD batch 03: the dedicated food-memory settings/management surface
is retired.  What remains here is (a) read-only inspection of the
legacy store during its rollback window and (b) the generic domain
migration endpoints (dry-run / run / verify) that move food,
relationship, quote and document data onto the unified fact contract
and the character self DB.  Actual production migration is an
operator action taken explicitly through these endpoints.
"""
from fastapi import APIRouter, Depends, Query
from admin.auth import require_scopes
from core import food_memory as store
from admin import food_requests
from core.memory import domain_migration

router = APIRouter()


@router.get('/settings/food-memory')
async def get_settings(_auth=Depends(require_scopes('admin'))):
    return store.settings()


@router.get('/observability/food-memory')
async def observe(char_id: str = Query(min_length=1, max_length=100), query: str = Query('', max_length=100),
                  limit: int = Query(20, ge=1, le=50), _auth=Depends(require_scopes('state.read'))):
    uid, char_id = food_requests.food_owner_scope(char_id)
    result = store.snapshot(uid, char_id, query, limit)
    from core.memory.domain_cutover import active
    verification = domain_migration.verify(uid, char_id)
    return {**result, "retired": True, "cutover_active": active(uid, char_id),
            "migration": {"plan": domain_migration.dry_run(uid, char_id)["totals"],
                          "verified": verification["ok"], "checked": verification["checked"]}}


@router.get('/migration/domain-migration')
async def migration_dry_run(char_id: str = Query(min_length=1, max_length=100),
                            _auth=Depends(require_scopes('state.read'))):
    uid, char_id = food_requests.food_owner_scope(char_id)
    return domain_migration.dry_run(uid, char_id)


@router.post('/migration/domain-migration/run')
async def migration_run(char_id: str = Query(min_length=1, max_length=100),
                        _auth=Depends(require_scopes('admin'))):
    uid, char_id = food_requests.food_owner_scope(char_id)
    return domain_migration.run_migration(uid, char_id)
