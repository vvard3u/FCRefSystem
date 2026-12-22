-- Historical PostgreSQL 16 fixture for test_model.py. Load only in an empty test schema.
-- The current SAD describes backend/src/main/resources/schema.sql from the JAR.

CREATE TABLE app_users (
    id varchar(64) NOT NULL,
    username varchar(64) NOT NULL UNIQUE,
    password varchar(255) NOT NULL,
    display_name varchar(255) NOT NULL,
    enabled boolean NOT NULL,
    PRIMARY KEY (id)
);

CREATE TABLE app_user_roles (
    user_id varchar(64) NOT NULL,
    role varchar(64) NOT NULL,
    PRIMARY KEY (user_id, role)
);

CREATE TABLE user_sessions (
    id_hash bytea NOT NULL,
    user_id varchar(64) NOT NULL,
    created_at timestamptz NOT NULL,
    last_activity_at timestamptz NOT NULL,
    revoked_at timestamptz,
    PRIMARY KEY (id_hash)
);

CREATE TABLE invitations (
    id varchar(64) NOT NULL,
    token_hash bytea NOT NULL UNIQUE,
    author_user_id varchar(64) NOT NULL,
    comment text,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    status varchar(32) NOT NULL,
    activated_at timestamptz,
    PRIMARY KEY (id)
);

CREATE TABLE candidates (
    id varchar(64) NOT NULL,
    candidate_user_id varchar(64) NOT NULL UNIQUE,
    invitation_id varchar(64) NOT NULL UNIQUE,
    regulation_id varchar(64) NOT NULL,
    full_name varchar(255) NOT NULL,
    registered_at timestamptz NOT NULL,
    status varchar(32) NOT NULL,
    current_stage_id varchar(64),
    PRIMARY KEY (id),
    UNIQUE (id, regulation_id)
);

CREATE TABLE selection_regulations (
    id varchar(64) NOT NULL,
    name varchar(255) NOT NULL,
    description text,
    created_by_user_id varchar(64) NOT NULL,
    created_at timestamptz NOT NULL,
    active boolean NOT NULL,
    PRIMARY KEY (id)
);

CREATE TABLE selection_stage_rules (
    regulation_id varchar(64) NOT NULL,
    stage_id varchar(64) NOT NULL,
    stage_order integer NOT NULL,
    name varchar(255) NOT NULL,
    stage_type varchar(32) NOT NULL,
    attempt_limit integer NOT NULL,
    due_days integer NOT NULL,
    threshold_percent integer,
    criteria text NOT NULL,
    requires_submission boolean NOT NULL,
    on_pass varchar(32) NOT NULL,
    on_retry_exhausted varchar(32) NOT NULL,
    PRIMARY KEY (regulation_id, stage_id),
    UNIQUE (regulation_id, stage_order),
    CHECK (attempt_limit >= 1),
    CHECK (due_days >= 1),
    CHECK (threshold_percent BETWEEN 1 AND 100)
);

CREATE TABLE candidate_stage_progress (
    id varchar(64) NOT NULL,
    candidate_id varchar(64) NOT NULL,
    regulation_id varchar(64) NOT NULL,
    stage_id varchar(64) NOT NULL,
    assigned_interviewer_user_id varchar(64),
    state varchar(32) NOT NULL,
    PRIMARY KEY (id)
);

CREATE TABLE selection_stage_tasks (
    id varchar(64) NOT NULL,
    regulation_id varchar(64) NOT NULL,
    stage_id varchar(64) NOT NULL,
    task_order integer NOT NULL,
    name varchar(255) NOT NULL,
    description text NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (regulation_id, stage_id, task_order)
);

CREATE TABLE stage_attempts (
    id varchar(64) NOT NULL,
    progress_id varchar(64) NOT NULL,
    attempt_number integer NOT NULL,
    started_at timestamptz NOT NULL,
    due_at timestamptz NOT NULL,
    submitted_result text,
    submitted_at timestamptz,
    PRIMARY KEY (id),
    UNIQUE (progress_id, attempt_number),
    CHECK (attempt_number >= 1)
);

CREATE TABLE stage_task_results (
    id varchar(64) NOT NULL,
    attempt_id varchar(64) NOT NULL,
    task_id varchar(64) NOT NULL,
    result text NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (attempt_id, task_id)
);

CREATE TABLE stage_verdicts (
    id varchar(64) NOT NULL,
    attempt_id varchar(64) NOT NULL UNIQUE,
    verdict varchar(32) NOT NULL,
    report text NOT NULL,
    decided_by_user_id varchar(64) NOT NULL,
    decided_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    CHECK (verdict IN ('PASSED', 'FAILED', 'RETRY')),
    CHECK (btrim(report) <> '')
);

CREATE TABLE voting_sessions (
    id varchar(64) NOT NULL,
    progress_id varchar(64) NOT NULL,
    opened_by_user_id varchar(64) NOT NULL,
    opened_at timestamptz NOT NULL,
    closes_at timestamptz NOT NULL,
    threshold_percent integer NOT NULL,
    status varchar(32) NOT NULL,
    accepted boolean,
    closed_by_user_id varchar(64),
    closed_at timestamptz,
    PRIMARY KEY (id),
    CHECK (threshold_percent BETWEEN 1 AND 100)
);

CREATE TABLE votes (
    id varchar(64) NOT NULL,
    voting_session_id varchar(64) NOT NULL,
    voter_user_id varchar(64) NOT NULL,
    choice varchar(32) NOT NULL,
    reason text NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (voting_session_id, voter_user_id)
);

CREATE TABLE block_records (
    id varchar(64) NOT NULL,
    candidate_id varchar(64) NOT NULL,
    actor_user_id varchar(64) NOT NULL,
    category varchar(255) NOT NULL,
    reason text NOT NULL,
    created_at timestamptz NOT NULL,
    active boolean NOT NULL,
    resolved_by_user_id varchar(64),
    resolution_reason text,
    resolved_at timestamptz,
    PRIMARY KEY (id)
);

CREATE TABLE complaints (
    id varchar(64) NOT NULL,
    candidate_id varchar(64) NOT NULL,
    actor_user_id varchar(64) NOT NULL,
    reason text NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (id)
);

CREATE TABLE selection_events (
    id varchar(96) NOT NULL,
    event_type varchar(64) NOT NULL,
    actor_user_id varchar(64),
    candidate_id varchar(64),
    aggregate_id varchar(64),
    command_id varchar(96),
    details jsonb NOT NULL,
    occurred_at timestamptz NOT NULL,
    PRIMARY KEY (id)
);

CREATE TABLE processed_commands (
    id varchar(96) NOT NULL,
    scope varchar(255) NOT NULL,
    request_id varchar(128) NOT NULL,
    payload_hash bytea NOT NULL,
    result_ref varchar(128) NOT NULL,
    created_at timestamptz NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (scope, request_id)
);

ALTER TABLE app_user_roles ADD CONSTRAINT fk_app_user_roles_user_id
    FOREIGN KEY (user_id) REFERENCES app_users (id);

ALTER TABLE user_sessions ADD CONSTRAINT fk_user_sessions_user_id
    FOREIGN KEY (user_id) REFERENCES app_users (id);

ALTER TABLE invitations ADD CONSTRAINT fk_invitations_author_user_id
    FOREIGN KEY (author_user_id) REFERENCES app_users (id);

ALTER TABLE candidates ADD CONSTRAINT fk_candidates_candidate_user_id
    FOREIGN KEY (candidate_user_id) REFERENCES app_users (id);

ALTER TABLE candidates ADD CONSTRAINT fk_candidates_invitation_id
    FOREIGN KEY (invitation_id) REFERENCES invitations (id);

ALTER TABLE selection_regulations ADD CONSTRAINT fk_selection_regulations_created_by_user_id
    FOREIGN KEY (created_by_user_id) REFERENCES app_users (id);

ALTER TABLE candidates ADD CONSTRAINT fk_candidates_regulation_id
    FOREIGN KEY (regulation_id) REFERENCES selection_regulations (id);

ALTER TABLE selection_stage_rules ADD CONSTRAINT fk_selection_stage_rules_regulation_id
    FOREIGN KEY (regulation_id) REFERENCES selection_regulations (id);

ALTER TABLE candidates ADD CONSTRAINT fk_candidates_current_stage_id
    FOREIGN KEY (regulation_id, current_stage_id) REFERENCES selection_stage_rules (regulation_id, stage_id);

ALTER TABLE candidate_stage_progress ADD CONSTRAINT fk_candidate_stage_progress_regulation_id
    FOREIGN KEY (candidate_id, regulation_id) REFERENCES candidates (id, regulation_id);

ALTER TABLE candidate_stage_progress ADD CONSTRAINT fk_candidate_stage_progress_stage_id
    FOREIGN KEY (regulation_id, stage_id) REFERENCES selection_stage_rules (regulation_id, stage_id);

ALTER TABLE candidate_stage_progress ADD CONSTRAINT fk_candidate_stage_progress_assigned_interviewer_user_id
    FOREIGN KEY (assigned_interviewer_user_id) REFERENCES app_users (id);

ALTER TABLE selection_stage_tasks ADD CONSTRAINT fk_selection_stage_tasks_stage_id
    FOREIGN KEY (regulation_id, stage_id) REFERENCES selection_stage_rules (regulation_id, stage_id);

ALTER TABLE stage_attempts ADD CONSTRAINT fk_stage_attempts_progress_id
    FOREIGN KEY (progress_id) REFERENCES candidate_stage_progress (id);

ALTER TABLE stage_task_results ADD CONSTRAINT fk_stage_task_results_attempt_id
    FOREIGN KEY (attempt_id) REFERENCES stage_attempts (id);

ALTER TABLE stage_task_results ADD CONSTRAINT fk_stage_task_results_task_id
    FOREIGN KEY (task_id) REFERENCES selection_stage_tasks (id);

ALTER TABLE stage_verdicts ADD CONSTRAINT fk_stage_verdicts_attempt_id
    FOREIGN KEY (attempt_id) REFERENCES stage_attempts (id);

ALTER TABLE stage_verdicts ADD CONSTRAINT fk_stage_verdicts_decided_by_user_id
    FOREIGN KEY (decided_by_user_id) REFERENCES app_users (id);

ALTER TABLE voting_sessions ADD CONSTRAINT fk_voting_sessions_progress_id
    FOREIGN KEY (progress_id) REFERENCES candidate_stage_progress (id);

ALTER TABLE voting_sessions ADD CONSTRAINT fk_voting_sessions_opened_by_user_id
    FOREIGN KEY (opened_by_user_id) REFERENCES app_users (id);

ALTER TABLE voting_sessions ADD CONSTRAINT fk_voting_sessions_closed_by_user_id
    FOREIGN KEY (closed_by_user_id) REFERENCES app_users (id);

ALTER TABLE votes ADD CONSTRAINT fk_votes_voting_session_id
    FOREIGN KEY (voting_session_id) REFERENCES voting_sessions (id);

ALTER TABLE votes ADD CONSTRAINT fk_votes_voter_user_id
    FOREIGN KEY (voter_user_id) REFERENCES app_users (id);

ALTER TABLE block_records ADD CONSTRAINT fk_block_records_candidate_id
    FOREIGN KEY (candidate_id) REFERENCES candidates (id);

ALTER TABLE block_records ADD CONSTRAINT fk_block_records_actor_user_id
    FOREIGN KEY (actor_user_id) REFERENCES app_users (id);

ALTER TABLE block_records ADD CONSTRAINT fk_block_records_resolved_by_user_id
    FOREIGN KEY (resolved_by_user_id) REFERENCES app_users (id);

ALTER TABLE complaints ADD CONSTRAINT fk_complaints_candidate_id
    FOREIGN KEY (candidate_id) REFERENCES candidates (id);

ALTER TABLE complaints ADD CONSTRAINT fk_complaints_actor_user_id
    FOREIGN KEY (actor_user_id) REFERENCES app_users (id);

ALTER TABLE selection_events ADD CONSTRAINT fk_selection_events_candidate_id
    FOREIGN KEY (candidate_id) REFERENCES candidates (id);

ALTER TABLE selection_events ADD CONSTRAINT fk_selection_events_actor_user_id
    FOREIGN KEY (actor_user_id) REFERENCES app_users (id);

ALTER TABLE selection_events ADD CONSTRAINT fk_selection_events_command_id
    FOREIGN KEY (command_id) REFERENCES processed_commands (id);

CREATE UNIQUE INDEX uq_active_regulation ON selection_regulations (active) WHERE active;

CREATE UNIQUE INDEX uq_open_vote ON voting_sessions (progress_id) WHERE status = 'OPEN';

CREATE UNIQUE INDEX uq_active_block ON block_records (candidate_id) WHERE active;

CREATE INDEX ix_candidate_status ON candidates (status, registered_at);

CREATE INDEX ix_candidate_events ON selection_events (candidate_id, occurred_at);

CREATE INDEX ix_vote_deadline ON voting_sessions (status, closes_at);
