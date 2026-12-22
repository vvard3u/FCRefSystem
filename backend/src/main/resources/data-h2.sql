-- Only used for isolated H2 test contexts sharing a named in-memory database.
delete from user_sessions;
delete from processed_commands;
delete from stage_task_results;
delete from selection_stage_tasks;
delete from stage_verdicts;
delete from stage_attempts;
delete from votes;
delete from voting_sessions;
delete from complaints;
delete from block_records;
delete from candidate_stage_progress;
delete from candidates;
delete from invitations;
delete from selection_stage_rules;
delete from selection_regulations;
delete from selection_events;

delete from app_user_roles
where role = 'INTERVIEWER'
   or user_id = 'interviewer-1'
   or user_id like 'candidate-user-%';

delete from app_users
where id = 'interviewer-1'
   or id like 'candidate-user-%';

merge into app_users (id, username, password, display_name, enabled) key(id) values
    ('admin-1', 'admin', '{noop}admin', 'Administrator', true),
    ('member-1', 'member', '{noop}member', 'Active club member', true),
    ('privileged-1', 'privileged', '{noop}privileged', 'Privileged club member', true),
    ('privileged-2', 'privileged2', '{noop}privileged2', 'Second privileged club member', true);

merge into app_user_roles (user_id, role) key(user_id, role) values
    ('admin-1', 'MEMBER'),
    ('admin-1', 'ADMIN'),
    ('member-1', 'MEMBER'),
    ('privileged-1', 'MEMBER'),
    ('privileged-1', 'PRIVILEGED_MEMBER'),
    ('privileged-2', 'MEMBER'),
    ('privileged-2', 'PRIVILEGED_MEMBER');
