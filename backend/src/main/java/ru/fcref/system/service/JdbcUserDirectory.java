package ru.fcref.system.service;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.security.crypto.password.PasswordEncoder;
import org.springframework.stereotype.Service;
import ru.fcref.system.domain.Role;
import ru.fcref.system.domain.UserAccount;

@Service
public class JdbcUserDirectory implements UserDirectory {

    private static final String ENABLED_USERS = """
            select u.id, u.username, u.display_name, r.role
            from app_users u left join app_user_roles r on r.user_id=u.id
            where u.enabled=true
            """;

    private final JdbcTemplate jdbcTemplate;
    private final PasswordEncoder passwordEncoder;

    public JdbcUserDirectory(JdbcTemplate jdbcTemplate, PasswordEncoder passwordEncoder) {
        this.jdbcTemplate = jdbcTemplate;
        this.passwordEncoder = passwordEncoder;
    }

    @Override
    public List<UserAccount> listUsers() {
        return readUsers(ENABLED_USERS + "order by u.display_name, u.id, r.role");
    }

    private List<UserAccount> readUsers(String sql, Object... args) {
        Map<String, UserAccount> users = new LinkedHashMap<>();
        jdbcTemplate.query(sql, row -> {
            String id = row.getString("id");
            if (!users.containsKey(id)) {
                users.put(id, new UserAccount(id, row.getString("username"), row.getString("display_name"), Set.of()));
            }
            String role = row.getString("role");
            if (role != null) {
                users.get(id).assignRole(Role.valueOf(role));
            }
        }, args);
        return List.copyOf(users.values());
    }

    @Override
    public Optional<UserAccount> findById(String userId) {
        return readUsers(ENABLED_USERS + "and u.id = ?", userId).stream().findFirst();
    }

    @Override
    public Optional<UserAccount> findByUsername(String username) {
        return readUsers(ENABLED_USERS + "and u.username = ?", username).stream().findFirst();
    }

    @Override
    public UserAccount createUser(
            String userId,
            String username,
            String rawPassword,
            String displayName,
            Set<Role> roles
    ) {
        jdbcTemplate.update(
                "insert into app_users (id, username, password, display_name, enabled) values (?, ?, ?, ?, true)",
                userId,
                username,
                passwordEncoder.encode(rawPassword),
                displayName
        );
        roles.forEach(role -> jdbcTemplate.update(
                "insert into app_user_roles (user_id, role) values (?, ?)",
                userId,
                role.name()
        ));
        return requireById(userId);
    }

    @Override
    public UserAccount assignRole(String userId, Role role) {
        UserAccount user = requireById(userId);
        if (!user.hasRole(role)) {
            jdbcTemplate.update(
                    "insert into app_user_roles (user_id, role) values (?, ?)",
                    userId,
                    role.name()
            );
        }
        return requireById(userId);
    }

    @Override
    public UserAccount revokeRole(String userId, Role role) {
        requireById(userId);
        jdbcTemplate.update("delete from app_user_roles where user_id = ? and role = ?", userId, role.name());
        return requireById(userId);
    }

    private UserAccount requireById(String userId) {
        return findById(userId)
                .orElseThrow(() -> new BusinessRuleException("USER_NOT_FOUND", "User not found"));
    }
}
