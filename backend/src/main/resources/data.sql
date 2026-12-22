-- Development fixtures. Only provision roles for accounts created by this statement.
with created as (
insert into app_users (id, username, password, display_name, enabled) values
    ('admin-1', 'admin', '{noop}admin', 'Administrator', true),
    ('member-1', 'member', '{noop}member', 'Active club member', true),
    ('privileged-1', 'privileged', '{noop}privileged', 'Privileged club member', true),
    ('privileged-2', 'privileged2', '{noop}privileged2', 'Second privileged club member', true)
on conflict (id) do nothing returning id
)
insert into app_user_roles (user_id, role)
select seed.user_id, seed.role from (values
    ('admin-1', 'MEMBER'),
    ('admin-1', 'ADMIN'),
    ('member-1', 'MEMBER'),
    ('privileged-1', 'MEMBER'),
    ('privileged-1', 'PRIVILEGED_MEMBER'),
    ('privileged-2', 'MEMBER'),
    ('privileged-2', 'PRIVILEGED_MEMBER')
) as seed(user_id, role) join created on created.id=seed.user_id;
