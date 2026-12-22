package ru.fcref.system.service;

import java.security.SecureRandom;
import java.sql.Timestamp;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Base64;
import java.util.Optional;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import ru.fcref.system.domain.UserAccount;

@Service
public class SessionService {
    private final JdbcTemplate db;
    private final UserDirectory users;
    private final SecureRandom random = new SecureRandom();

    public SessionService(JdbcTemplate db, UserDirectory users) {
        this.db = db;
        this.users = users;
    }

    public String issue(UserAccount account) {
        byte[] bytes = new byte[32];
        random.nextBytes(bytes);
        String token = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes);
        Timestamp now = Timestamp.from(Instant.now());
        db.update("insert into user_sessions(id_hash, user_id, created_at, last_activity_at) values(?,?,?,?)",
                JdbcSelectionStateRepository.digest(token), account.getId(), now, now);
        return token;
    }

    @Transactional
    public Optional<UserAccount> authenticate(String token) {
        Instant now = Instant.now();
        byte[] hash = JdbcSelectionStateRepository.digest(token);
        int touched = db.update("""
                update user_sessions set last_activity_at=?
                where id_hash=? and revoked_at is null and created_at>? and last_activity_at>?
                """, Timestamp.from(now), hash, Timestamp.from(now.minus(30, ChronoUnit.DAYS)),
                Timestamp.from(now.minus(7, ChronoUnit.DAYS)));
        if (touched == 0) {
            return Optional.empty();
        }
        String id = db.queryForObject("select user_id from user_sessions where id_hash=?", String.class, hash);
        return users.findById(id);
    }

    public void revoke(String token) {
        db.update("update user_sessions set revoked_at=? where id_hash=? and revoked_at is null",
                Timestamp.from(Instant.now()), JdbcSelectionStateRepository.digest(token));
    }
}
