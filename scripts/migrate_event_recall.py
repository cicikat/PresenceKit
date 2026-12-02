"""Prepare T7 recall on a verified restore or an explicitly selected offline installation.

Dry-run by default. Apply requires a formal inventory backup, preserves original
bytes, quarantines unknowns outside events, and backfills only exact lineage.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys

SOURCE_ROOT=Path(__file__).resolve().parents[1]


def prepare(root: Path, *, apply=False, backup_output: Path | None = None, installation=False,
            rebuild_semantic=False) -> dict:
    if rebuild_semantic and not apply:
        raise ValueError('semantic_rebuild_requires_apply')
    receipt_path=root/'.presencekit-recovery/recovery-report.json'
    if not installation:
        if root==SOURCE_ROOT or not receipt_path.is_file():
            raise ValueError('verified_restore_required')
        receipt=json.loads(receipt_path.read_text(encoding='utf-8'))
        if receipt.get('overall_status')!='ok':
            raise ValueError('full_restore_required')
    inherited_config=os.environ.get('PRESENCEKIT_CONFIG_PATH')
    if installation and inherited_config and Path(inherited_config).resolve()!=(root/'config.yaml').resolve():
        raise ValueError('effective_config_unprotected')
    sys.path.insert(0,str(SOURCE_ROOT))
    os.chdir(root)
    os.environ['PRESENCEKIT_CONFIG_PATH']=str(root/'config.yaml')
    if apply:
        from core.backup_state import service_state,ServiceState,BackupError
        state=service_state(root)
        if state!=ServiceState.OFFLINE:
            raise BackupError('service_running' if state==ServiceState.RUNNING else 'service_state_unknown',
                              'offline migration requires a stopped installation')
    from core.sandbox import get_paths,init_paths
    init_paths(mode='production',project_root=root)
    from core.memory import event_migration, event_store, lineage
    from core.memory.scope import MemoryScope
    from core.memory.path_resolver import resolve_path
    if not get_paths().root_dir().resolve().is_relative_to(root):
        raise ValueError('installation_scope_mismatch')
    semantic_phase=False
    def deny_network(event,args):
        if event=='socket.connect' and not semantic_phase:
            raise PermissionError('offline_migration_no_network')
    sys.addaudithook(deny_network)
    backup={}
    if apply:
        if backup_output is None:
            raise ValueError('backup_output_required')
        from core.backup_state import create_snapshot,verify_snapshot
        if backup_output.exists():
            raise ValueError('backup_output_must_be_new')
        create_snapshot(root,backup_output,protection_mode='protected_volume')
        verified=verify_snapshot(backup_output)
        if not verified.get('ok'):
            raise ValueError('backup_verify_failed')
        manifest=json.loads((backup_output/'manifest.json').read_text(encoding='utf-8'))
        backup={'verified':True,'backup_id':manifest['backup_id'],
                'manifest_sha256':(backup_output/'manifest.sha256').read_text(encoding='ascii').strip()}
    reports=[]
    memory_root=get_paths().memory_char_root().parent
    for folder in sorted(memory_root.glob('*/*')):
        if not folder.is_dir() or folder.is_symlink():
            continue
        try:
            scope=MemoryScope.reality_scope(folder.name,folder.parent.name)
        except ValueError:
            continue
        # No implicit assignment of uid-only shared history to a character.
        legacy=event_migration.legacy_event_log_dir(scope)
        if legacy.is_dir() and any(legacy.glob('*.md')):
            raise ValueError('explicit_legacy_scope_assignment_required')
        plan=event_migration.scan_legacy(scope)
        row={'scope_digest':hashlib.sha256((scope.uid+':'+scope.character_id).encode()).hexdigest(),
             'plan_total':plan['total'],'would_write':plan['would_write'],
             'conflict':plan['ledger_conflict'],'unknown':plan['legacy_unknown']}
        has_derived=any(resolve_path(scope,key).is_file() for key in ('mid_term','episodic'))
        has_markdown=any(resolve_path(scope,'event_log').glob('*.md'))
        if apply and (plan['total'] or has_derived or has_markdown or resolve_path(scope,'event_store').is_file()):
            if installation:
                from core.backup_state import service_state,ServiceState
                if service_state(root)!=ServiceState.OFFLINE:
                    raise ValueError('service_not_offline')
            status=event_store.initialize(scope)
            if not status.healthy:
                raise RuntimeError('ledger_initialization_failed')
            # Rescan after derived DDL preparation; canonical evidence is unchanged.
            plan=event_migration.scan_legacy(scope)
            while True:
                progress=event_migration.apply_batch(scope,plan,batch_size=100,backup=backup,skip_conflicts=True)
                if progress.get('status')=='completed':
                    break
                if progress.get('last_error') not in {'','conflict','plan_conflict'}:
                    raise RuntimeError('migration_batch_blocked')
            row['migration']={key:progress.get(key) for key in ('status','written','quarantined','conflict','next_offset','total')}
            row['lineage']=lineage.migrate_retained_lineage(scope,backup=backup)
            # Files without even a parseable entry still retain their exact bytes.
            for path in sorted(resolve_path(scope,'event_log').glob('*.md')):
                event_store.preserve_migration_source(scope,artifact='event_log',source_name=path.name,
                    content=path.read_bytes(),reference='original_file',reason='retained_source_original')
            row['preservation']=event_store.migration_preservation_status(scope)
        if apply and rebuild_semantic:
            import asyncio
            from core.memory import vector_store
            if row.get('preservation') is not None or vector_store._db_path(scope.uid,scope.character_id).is_file():
                semantic_phase=True
                try:
                    row['semantic_records']=asyncio.run(vector_store.rebuild(scope.uid,scope.character_id,only_missing=True))
                finally:
                    semantic_phase=False
        reports.append(row)
    return {'mode':('apply_installation' if installation else 'apply_restored_copy') if apply else 'dry_run',
            'production_modified':bool(installation and apply),
            'primary_activated':False,'scope_count':len(reports),'backup':backup,'scopes':reports}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    roots=parser.add_mutually_exclusive_group(required=True)
    roots.add_argument('--restored-root',type=Path)
    roots.add_argument('--installation-root',type=Path,help='explicit installation; apply requires offline state and formal backup')
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--backup-output',type=Path)
    parser.add_argument('--rebuild-semantic',action='store_true',
        help='explicitly use the configured embedding provider to fill missing canonical projections; no conversations')
    args=parser.parse_args()
    try:
        output=args.backup_output.resolve() if args.backup_output else None
        root=args.installation_root or args.restored_root
        result=prepare(root.resolve(),apply=args.apply,backup_output=output,installation=args.installation_root is not None,
                       rebuild_semantic=args.rebuild_semantic)
        print(json.dumps(result,ensure_ascii=False));return 0
    except Exception as exc:
        code=getattr(exc,'code',str(exc) if isinstance(exc,ValueError) else 'migration_failed')
        print(json.dumps({'ok':False,'error_type':type(exc).__name__,'code':code}));return 1


if __name__=='__main__':raise SystemExit(main())
