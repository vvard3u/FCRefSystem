# FCRefSystem

Веб-приложение для отбора кандидатов в клуб. Spring Boot отдаёт и интерфейс, и JSON API на одном порту. Команды выполняйте из папки с `pom.xml`.

[Архитектура и сценарии](docs/ReadME.md) · [Запуск тестов](docs/tests.md) · [База данных](docs/database.md) · [Результаты ревью](docs/review.md)

После [подготовки тестового окружения](tests/README.md) в Linux или WSL один раз выполните `./mvnw verify`. На показе с готовым JAR запустите `bash tests/check.sh show`. В показ входят проверка трёх браузеров, приём кандидата после доработки и сохранность двух голосов после перезапуска. Для трёх бизнес-циклов отдельно выполните `bash tests/check.sh cycle`.

## Что установить

| Задача | Пакеты |
| --- | --- |
| Запустить готовый JAR | Java 17 и PostgreSQL 16. Для БД проще использовать Docker с Compose v2 |
| Собрать из исходников | JDK 17. Maven Wrapper уже в проекте, при первом запуске нужен интернет. Можно использовать Maven 3.9 |
| Проверить сервер и интерфейс | Python 3.11+ с `venv` и `pip`, клиент PostgreSQL 16 с `pg_dump` и `pg_restore`, зависимости из `tests/requirements.txt`, браузеры Playwright, Chrome и ChromeDriver для Selenium |
| Измерить нагрузку отдельно | Apache JMeter 5.6.3 |
| Проверить стиль файлов интерфейса | Node.js 22 и npm. Для работы сайта они не нужны |

В Ubuntu 24.04 для сборки и проверок пригодятся `openjdk-17-jdk`, `python3-venv`, `python3-pip`, `postgresql-client-16`, `curl` и `unzip`. В Windows установите JDK 17, Docker Desktop и добавьте `bin` клиентских утилит PostgreSQL 16 в `PATH`. Для сборки достаточно одного из вариантов Maven.

## Запуск

1. Убедитесь, что 5432 и 8080 свободны. Запустите БД и дождитесь сообщения `accepting connections`.

```sh
docker compose up -d postgres
docker compose exec postgres pg_isready -U fcref -d fcref
```

2. Соберите актуальный JAR из исходников командами для своей ОС. В каталоге `dist` исходного архива может лежать более ранняя версия.

Linux и macOS

```sh
bash mvnw -f backend/pom.xml "-Dtest=*Test,SelectionBoundariesIT" package checkstyle:check
java -jar backend/target/fc-ref-system-0.1.0-SNAPSHOT.jar --server.address=127.0.0.1
```

Windows PowerShell

```powershell
.\mvnw.cmd -f backend/pom.xml "-Dtest=*Test,SelectionBoundariesIT" package checkstyle:check
java -jar backend/target/fc-ref-system-0.1.0-SNAPSHOT.jar --server.address=127.0.0.1
```

3. Откройте [сайт](http://127.0.0.1:8080/). [Проверка состояния](http://127.0.0.1:8080/actuator/health) должна вернуть `UP`. [Описание API](http://127.0.0.1:8080/openapi.yaml) доступно на том же сервере.

Для остановки нажмите Ctrl+C и выполните `docker compose stop postgres`. Повторный запуск сохраняет данные. Параметры подключения задаются через `DATABASE_URL`, `DATABASE_USERNAME`, `DATABASE_PASSWORD`, порт приложения через `PORT`. По умолчанию используются `jdbc:postgresql://localhost:5432/fcref` и `fcref` в качестве имени и пароля. Если PostgreSQL уже установлен, создайте отдельную пустую базу и укажите её параметры, запускать Compose не нужно.

## Как показать отбор

Учебные учётные записи предназначены для локального стенда. У каждой пароль совпадает с логином.

1. Войдите как `member`, создайте приглашение и откройте ссылку в приватном окне.
2. Активируйте приглашение. Сохраните выданные кандидату логин и пароль, войдите под ними и отправьте работу.
3. Посмотрите, кто назначен интервьюером. Войдите как `privileged` или `privileged2` согласно назначению и вынесите вердикт.
4. Под пользователем `admin` проверьте журнал, регламент и роли. В открытом голосовании голосует участник с привилегиями. Администратор может подвести итог досрочно. По истечении срока голосование закрывается автоматически.

## Проверки

Сборка выше запускает тесты Java, включая `SelectionBoundariesIT`, и Checkstyle. Отчёты находятся в `backend/target/surefire-reports`. При изменении интерфейса пересоберите JAR.

- Запуск проверок PostgreSQL, браузеров, восстановления и нагрузки описан в [tests/README.md](tests/README.md). Используйте отдельный экземпляр PostgreSQL на порту 55432.
- Для проверки интерфейса выполните `npm --prefix frontend ci` и `npm --prefix frontend run lint`. В PowerShell доступна команда `npm.cmd`.

## PostgreSQL и SQL для демонстрации

При запуске Spring выполняет [schema.sql](backend/src/main/resources/schema.sql) и [data.sql](backend/src/main/resources/data.sql). В базе 18 таблиц, 134 поля и 9 внешних ключей. Эту схему описывает § 8.5 SAD. [SQL ранней версии для тестов](tests/postgres/FCRefSystem_PostgreSQL16.sql) проверяется отдельно в пустой схеме. Не применяйте его поверх рабочей базы.

| Что хранится | Таблицы |
| --- | --- |
| Учётные записи, доступ | `app_users`, `app_user_roles`, `user_sessions` |
| Регламент, этапы, задания | `selection_regulations`, `selection_stage_rules`, `selection_stage_tasks` |
| Приглашение, кандидат, прохождение | `invitations`, `candidates`, `candidate_stage_progress` |
| Попытки, ответы, решения | `stage_attempts`, `stage_task_results`, `stage_verdicts` |
| Голосования, жалобы, блокировки | `voting_sessions`, `votes`, `complaints`, `block_records` |
| Журнал, защита от повторной команды | `selection_events`, `processed_commands` |

Откройте `docker compose exec postgres psql -U fcref -d fcref`. В `psql` команды `\dt` и `\d candidates` показывают таблицы и поля. После регистрации кандидата выполните следующие запросы.

```sql
-- Кандидат, приглашение и назначенный интервьюер
SELECT c.id, c.status, i.author_user_id, c.regulation_id, c.current_stage_id,
       p.assigned_interviewer_user_id
FROM candidates c
JOIN invitations i ON i.id = c.invitation_id
LEFT JOIN candidate_stage_progress p
       ON p.candidate_id = c.id AND p.stage_id = c.current_stage_id
ORDER BY c.registered_at DESC LIMIT 10;

-- Все попытки, включая ожидающие проверки
SELECT p.candidate_id, p.stage_id, a.attempt_number, a.submitted_at, v.verdict
FROM candidate_stage_progress p
JOIN stage_attempts a ON a.progress_id = p.id
LEFT JOIN stage_verdicts v ON v.attempt_id = a.id
ORDER BY a.started_at DESC LIMIT 10;

-- Последние события и права пользователей
SELECT occurred_at, event_type, actor_user_id, candidate_id
FROM selection_events ORDER BY event_order DESC LIMIT 15;
SELECT u.username, r.role FROM app_users u
JOIN app_user_roles r ON r.user_id = u.id ORDER BY 1, 2;
```

Для выхода введите `\q`. Перед обновлением существующей базы сделайте резервную копию. Подставьте свободное имя вместо `fcref-before.dump`, если такой файл уже есть.

```sh
docker compose exec postgres pg_dump -U fcref -d fcref -Fc -f /tmp/fcref-before.dump
docker compose cp postgres:/tmp/fcref-before.dump ./fcref-before.dump
```

Восстановление проверяйте в новой пустой базе. Не публикуйте дампы, токены и пароли.

[Описание архитектуры](https://docs.google.com/document/d/14kpOWF0DWiKrJjWSaCWnieQZAxL9DHs1GwvTpvWxHRo/edit) · [План тестирования](https://docs.google.com/document/d/11eath9ZLDgbiaW_kvacMPkM48A6FT50oWfHewTdD-ZI/edit)
