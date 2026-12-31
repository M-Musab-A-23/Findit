CREATE TABLE migration (
    version INTEGER PRIMARY KEY,
    checksum TEXT NOT NULL
);
CREATE TABLE collection (
    cid TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    visibility TEXT NOT NULL DEFAULT 'private' CHECK (visibility = 'private'),
    allowed_types TEXT NOT NULL CHECK(json_valid(allowed_types)),
    policy_version INTEGER NOT NULL DEFAULT 1,
    rules TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(rules)),
    language_hint TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    active_gid TEXT,
    epoch INTEGER NOT NULL DEFAULT 0 CHECK(epoch >= 0),
    state TEXT NOT NULL DEFAULT 'active' CHECK(state IN ('active','deleting','deleted')),
    FOREIGN KEY(cid,active_gid) REFERENCES generation(cid,gid)
);
CREATE UNIQUE INDEX collection_active_name ON collection(owner,name) WHERE state = 'active';
CREATE TABLE mutation_receipt (
    owner TEXT NOT NULL,
    operation_key TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    result_id TEXT NOT NULL,
    expires_at REAL NOT NULL,
    PRIMARY KEY(owner,operation_key)
);
CREATE TABLE source (
    sid TEXT PRIMARY KEY,
    cid TEXT NOT NULL REFERENCES collection(cid),
    kind TEXT NOT NULL,
    external_key TEXT NOT NULL,
    canonical_url TEXT,
    local_label TEXT NOT NULL,
    rights_basis TEXT NOT NULL,
    evidence_ref TEXT NOT NULL,
    acquired_at TEXT NOT NULL,
    retention_until TEXT,
    consent_version INTEGER NOT NULL,
    UNIQUE(cid,kind,external_key),
    UNIQUE(cid,sid)
);
CREATE TABLE blob (
    cid TEXT NOT NULL REFERENCES collection(cid),
    raw_hash TEXT NOT NULL,
    size INTEGER NOT NULL CHECK(size >= 0),
    relative_object_key TEXT NOT NULL,
    media_type TEXT NOT NULL,
    refs INTEGER NOT NULL CHECK(refs >= 0),
    PRIMARY KEY(cid,raw_hash)
);
CREATE TABLE document (
    did TEXT PRIMARY KEY,
    cid TEXT NOT NULL,
    sid TEXT NOT NULL,
    current_version INTEGER,
    status TEXT NOT NULL CHECK(status IN ('staged','active','revoked')),
    UNIQUE(cid,sid),
    UNIQUE(cid,did),
    FOREIGN KEY(cid,sid) REFERENCES source(cid,sid),
    FOREIGN KEY(did,current_version) REFERENCES revision(did,version)
);
CREATE TABLE revision (
    did TEXT NOT NULL,
    cid TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version >= 1),
    title TEXT NOT NULL,
    format TEXT NOT NULL,
    source_label TEXT NOT NULL,
    author TEXT,
    publisher TEXT,
    published_at TEXT,
    ingested_at TEXT NOT NULL,
    language TEXT NOT NULL DEFAULT 'und',
    license TEXT,
    provenance_ref TEXT NOT NULL,
    raw_hash TEXT NOT NULL,
    normalized_hash TEXT NOT NULL,
    parse_status TEXT NOT NULL CHECK(parse_status IN ('staged','parsed','failed','unsupported')),
    parser_version TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(metadata)),
    PRIMARY KEY(did,version),
    FOREIGN KEY(cid,did) REFERENCES document(cid,did),
    FOREIGN KEY(cid,raw_hash) REFERENCES blob(cid,raw_hash)
);
CREATE TABLE block (
    did TEXT NOT NULL,
    version INTEGER NOT NULL,
    ordinal INTEGER NOT NULL,
    display TEXT NOT NULL,
    normalized TEXT NOT NULL,
    span_map TEXT NOT NULL CHECK(json_valid(span_map)),
    kind TEXT NOT NULL,
    location TEXT NOT NULL CHECK(json_valid(location)),
    PRIMARY KEY(did,version,ordinal),
    FOREIGN KEY(did,version) REFERENCES revision(did,version)
);
CREATE TABLE chunk (
    chunk_id TEXT PRIMARY KEY,
    did TEXT NOT NULL,
    version INTEGER NOT NULL,
    seq INTEGER NOT NULL,
    start INTEGER NOT NULL CHECK(start >= 0),
    end INTEGER NOT NULL CHECK(end >= start),
    normalized_text TEXT NOT NULL,
    token_count INTEGER NOT NULL CHECK(token_count >= 0),
    location TEXT NOT NULL CHECK(json_valid(location)),
    hash TEXT NOT NULL,
    span_map TEXT NOT NULL CHECK(json_valid(span_map)),
    UNIQUE(did,version,seq),
    FOREIGN KEY(did,version) REFERENCES revision(did,version)
);
CREATE TABLE generation (
    cid TEXT NOT NULL REFERENCES collection(cid),
    gid TEXT NOT NULL,
    parent_gid TEXT,
    build_key TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    corpus_hash TEXT NOT NULL,
    manifest_hash TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('staging','ready','active','retired','bad')),
    created_at TEXT NOT NULL,
    docs INTEGER NOT NULL,
    chunks INTEGER NOT NULL,
    tokens INTEGER NOT NULL,
    bytes INTEGER NOT NULL,
    PRIMARY KEY(cid,gid),
    FOREIGN KEY(cid,parent_gid) REFERENCES generation(cid,gid)
);
CREATE UNIQUE INDEX generation_one_active ON generation(cid) WHERE state = 'active';
CREATE TABLE member (
    cid TEXT NOT NULL,
    gid TEXT NOT NULL,
    did TEXT NOT NULL,
    version INTEGER NOT NULL,
    representative_did TEXT NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0 CHECK(deleted IN (0,1)),
    document_length INTEGER NOT NULL CHECK(document_length >= 0),
    metadata TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(metadata)),
    PRIMARY KEY(cid,gid,did),
    FOREIGN KEY(cid,gid) REFERENCES generation(cid,gid),
    FOREIGN KEY(cid,did) REFERENCES document(cid,did),
    FOREIGN KEY(did,version) REFERENCES revision(did,version),
    FOREIGN KEY(cid,representative_did) REFERENCES document(cid,did)
);
CREATE TABLE job (
    job_id TEXT PRIMARY KEY,
    cid TEXT NOT NULL REFERENCES collection(cid),
    kind TEXT NOT NULL CHECK(kind IN ('import','rebuild','purge')),
    session_owner TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    input_digest TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('queued','running','succeeded','partial','failed','cancelled')),
    phase TEXT NOT NULL,
    lease_until REAL,
    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0,1)),
    limits TEXT NOT NULL CHECK(json_valid(limits)),
    counts TEXT NOT NULL CHECK(json_valid(counts)),
    safe_code TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    base_gid TEXT,
    output_gid TEXT,
    UNIQUE(session_owner,idempotency_key),
    FOREIGN KEY(cid,base_gid) REFERENCES generation(cid,gid),
    FOREIGN KEY(cid,output_gid) REFERENCES generation(cid,gid)
);
CREATE INDEX job_queue ON job(state,created_at,job_id);
CREATE TABLE job_item (
    job_id TEXT NOT NULL REFERENCES job(job_id),
    item_no INTEGER NOT NULL,
    source_handle TEXT NOT NULL,
    dedup_outcome TEXT,
    did TEXT REFERENCES document(did),
    attempted_version INTEGER,
    bytes INTEGER NOT NULL CHECK(bytes >= 0),
    status TEXT NOT NULL CHECK(status IN ('pending','added','updated','duplicate','skipped','failed','cancelled')),
    safe_code TEXT,
    retry_count INTEGER NOT NULL DEFAULT 0 CHECK(retry_count BETWEEN 0 AND 2),
    PRIMARY KEY(job_id,item_no)
);
CREATE TABLE revocation (
    cid TEXT NOT NULL REFERENCES collection(cid),
    epoch INTEGER NOT NULL,
    did TEXT NOT NULL,
    version_cutoff INTEGER,
    reason TEXT NOT NULL,
    purge_status TEXT NOT NULL CHECK(purge_status IN ('pending','purged')),
    requested_at TEXT NOT NULL,
    PRIMARY KEY(cid,epoch,did)
);
