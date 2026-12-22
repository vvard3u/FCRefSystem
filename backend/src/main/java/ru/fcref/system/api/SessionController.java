package ru.fcref.system.api;

import java.util.Map;
import org.springframework.security.core.Authentication;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RestController;
import ru.fcref.system.service.BusinessRuleException;
import ru.fcref.system.service.CurrentUserService;
import ru.fcref.system.service.SessionService;

@RestController
public class SessionController {
    private final SessionService sessions;
    private final CurrentUserService users;

    public SessionController(SessionService sessions, CurrentUserService users) {
        this.sessions = sessions;
        this.users = users;
    }

    @PostMapping("/api/session")
    public Map<String, String> login(Authentication auth, @RequestHeader("Authorization") String header) {
        if (!header.startsWith("Basic ")) {
            throw new BusinessRuleException("ACCESS_DENIED", "Для входа нужен пароль");
        }
        return Map.of("token", sessions.issue(users.requireCurrent(auth)));
    }

    @DeleteMapping("/api/session")
    public Map<String, Boolean> logout(@RequestHeader("Authorization") String header) {
        if (!header.startsWith("Bearer ")) {
            throw new BusinessRuleException("VALIDATION_SESSION", "Не указан сеанс");
        }
        sessions.revoke(header.substring(7));
        return Map.of("revoked", true);
    }
}
