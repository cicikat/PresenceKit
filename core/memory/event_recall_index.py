"""Bounded, rebuildable in-memory lexical index of immutable ledger events.

Only query acceleration: canonical SQLite scope/source/visibility/time checks
still decide eligibility before LIMIT. No evidence file or event ID is written.
"""
from collections import OrderedDict
from dataclasses import dataclass,field
import threading
from core.text_match import ngram_tokens

_INDEXES=OrderedDict()
_GUARD=threading.Lock()


@dataclass
class _Index:
    identity: tuple
    last_row: int=0
    postings: dict=field(default_factory=dict)
    ordinals: dict=field(default_factory=dict)
    withdrawn_rows: set=field(default_factory=set)
    metadata: list=field(default_factory=list)


def score_planes(path,connection,scope,terms,cancelled=None,*,after=None,before=None,ingested_before=None):
    stat=path.stat();identity=(stat.st_dev,stat.st_ino)
    key=(str(path.resolve()),scope.uid,scope.character_id,scope.domain)
    with _GUARD:
        index=_INDEXES.get(key)
        if index is None or index.identity!=identity:
            index=_Index(identity);_INDEXES[key]=index
        _INDEXES.move_to_end(key)
        while len(_INDEXES)>2:_INDEXES.popitem(last=False)
    # The query owner's recovery -> ledger lock serializes this scope. The
    # immutable ledger permits incremental ingestion; tombstones/restores are
    # always rechecked in canonical SQL, never trusted to the cache.
    def add(row):
        event_id=row['event_id']
        if row['redaction_state']=='tombstoned':
            index.withdrawn_rows.add(int(row['rowid']));return
        if event_id not in index.ordinals:
            ordinal=len(index.ordinals);bit=1<<ordinal
            for token in ngram_tokens(row['body']):
                index.postings[token]=index.postings.get(token,0)|bit
            index.ordinals[event_id]=ordinal
            index.metadata.append((event_id,float(row['occurred_at']),int(row['seq']),float(row['ingested_at']),row['source']))
        index.withdrawn_rows.discard(int(row['rowid']))
    pending=list(index.withdrawn_rows)
    for offset in range(0,len(pending),128):
        ids=pending[offset:offset+128]
        rows=connection.execute("SELECT rowid,event_id,redaction_state,occurred_at,seq,ingested_at,source,COALESCE(NULLIF(memory_text,''),visible_text,'') AS body FROM events WHERE uid=? AND char_id=? AND realm=? AND rowid IN ("+','.join('?' for _ in ids)+")",
            (scope.uid,scope.character_id,scope.domain,*ids)).fetchall()
        for row in rows:
            if cancelled is not None and cancelled.is_set():return None,len(index.ordinals),[]
            add(row)
    while True:
        rows=connection.execute("""SELECT rowid,event_id,redaction_state,occurred_at,seq,ingested_at,source,
            COALESCE(NULLIF(memory_text,''),visible_text,'') AS body FROM events
            WHERE uid=? AND char_id=? AND realm=? AND rowid>? ORDER BY rowid LIMIT 128""",
            (scope.uid,scope.character_id,scope.domain,index.last_row)).fetchall()
        for row in rows:
            if cancelled is not None and cancelled.is_set():
                return None,len(index.ordinals),[]
            add(row)
            index.last_row=int(row['rowid'])
        if len(rows)<128:break
    # Bit-sliced integer addition computes all document hit counts in parallel,
    # preserving the original unique n-gram score without rescanning prose.
    planes=[]
    for term in terms:
        if cancelled is not None and cancelled.is_set():return None,len(index.ordinals),[]
        carry=index.postings.get(term,0);position=0
        while carry:
            if position==len(planes):planes.append(0)
            planes[position],carry=planes[position]^carry,planes[position]&carry
            position+=1
    from core.memory.source_policy import is_isolated
    union=0
    for plane in planes:union|=plane
    ranked=[]
    # Only representable counts exist. Higher values would alias the low bits
    # and duplicate lower-scoring documents when a long query has few hits.
    for value in range(min(len(terms),(1 << len(planes))-1),0,-1):
        if cancelled is not None and cancelled.is_set():return None,len(index.ordinals),[]
        mask=union
        for position,plane in enumerate(planes):mask&=plane if value&(1<<position) else ~plane
        while mask:
            bit=mask&-mask;ordinal=bit.bit_length()-1;mask^=bit
            event_id,occurred,seq,ingested,source=index.metadata[ordinal]
            if is_isolated(source) or (after is not None and occurred<after) or (before is not None and occurred>before) or (ingested_before is not None and ingested>ingested_before):continue
            ranked.append((event_id,value,occurred,seq))
    ranked.sort(key=lambda row:(row[1],row[2],row[3],row[0]),reverse=True)
    # SQL remains the authority for all eligibility checks. These immutable
    # fields only avoid fetching future/isolated candidates during offline replay.
    return True,len(index.ordinals),[row[0] for row in ranked]
