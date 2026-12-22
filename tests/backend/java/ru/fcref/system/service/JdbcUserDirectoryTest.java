package ru.fcref.system.service;

import static org.assertj.core.api.Assertions.assertThat;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import ru.fcref.system.domain.Role;

@SpringBootTest(properties = {
        "spring.datasource.url=jdbc:h2:mem:directory;MODE=PostgreSQL;DATABASE_TO_LOWER=TRUE",
        "spring.datasource.driver-class-name=org.h2.Driver",
        "spring.datasource.username=sa",
        "spring.datasource.password=",
        "spring.sql.init.data-locations=classpath:data-h2.sql",
        "spring.datasource.hikari.maximum-pool-size=1",
        "spring.datasource.hikari.connection-timeout=1000"
})
class JdbcUserDirectoryTest {

    @Test
    void oneConnectionIsEnoughToReadAUserAndAllRoles(@Autowired UserDirectory users) {
        var user = users.findByUsername("privileged").orElseThrow();
        assertThat(user.getRoles()).containsExactlyInAnyOrder(Role.MEMBER, Role.PRIVILEGED_MEMBER);
        assertThat(users.findById(user.getId()).orElseThrow().getRoles()).isEqualTo(user.getRoles());
        assertThat(users.findByUsername("missing")).isEmpty();
    }
}
