# Как посмотреть PostgreSQL и попробовать SQL

[Проект и сценарии](ReadME.md) · [Запуск тестов](tests.md)

## Открыть базу в WSL

Из PowerShell перейдите в Ubuntu командой `wsl.exe -d Ubuntu-Recovered`. Для просмотра базы можно находиться в любой папке. Сайт и Maven для этого не нужны.

На этом компьютере приложение для показа использует копию `fcref_demo`. База `fcref` сохраняет данные до обновления. Если контейнер остановлен, запустите его. Дождитесь `accepting connections`. Если видите `no response`, через пару секунд повторите вторую команду.

```bash
docker start fcref-postgres
docker exec fcref-postgres pg_isready -U fcref -d fcref_demo
```

Откройте консоль PostgreSQL. Следующая команда по умолчанию разрешает только чтение в этом сеансе.

```bash
docker exec -it -e PGOPTIONS='-c default_transaction_read_only=on' fcref-postgres psql -X -P pager=off -U fcref -d fcref_demo
```

Когда появится `fcref_demo=#`, вводите команды по одной. Команды с обратной косой чертой понимает сама консоль `psql`. SQL-запрос заканчивается точкой с запятой.

| Команда | Что покажет |
| --- | --- |
| `\conninfo` | К какой базе подключились и под каким пользователем |
| `SHOW transaction_read_only;` | `on` означает, что обычный запрос на изменение данных будет отклонён |
| `\dt` | Все 18 таблиц в схеме `public` |
| `\d candidates` | Поля, типы и индексы карточки кандидата |
| `\d stage_attempts` | Срок попытки и связь с прохождением этапа |
| `\x auto` | Вывод широких строк по полям |
| `\q` | Возврат в терминал Ubuntu |

## Как увидеть запись в момент нажатия кнопки

Выполните запрос в `psql`. Он показывает пять последних событий, самое новое сверху.

```sql
SELECT event_order, occurred_at, event_type, actor_user_id, candidate_id
FROM selection_events
ORDER BY event_order DESC
LIMIT 5;
```

1. Сразу после запроса введите `\watch 2` отдельной строкой. Консоль будет повторять запрос каждые две секунды.
2. Откройте [сайт](http://127.0.0.1:8081/). Если он выключен, [запустите его в другом терминале](ReadME.md#запуск-в-wsl).
3. Войдите как `member` с паролем `member`. Откройте «Приглашения» и нажмите «Создать приглашение». Действие создаёт настоящую запись в демобазе и расходует одно место в квоте.
4. В консоли появится `INVITATION_CREATED`. У нового приглашения ещё нет кандидата, поэтому поле `candidate_id` пустое. После активации ссылки появятся `INVITATION_ACTIVATED`, `CANDIDATE_REGISTERED` и `STAGE_ASSIGNED`.
5. Нажмите Ctrl+C, чтобы остановить обновление. Войдите как `admin` и сравните записи с разделом «Журнал». Время с пометкой `+00` в SQL указано по UTC. Браузер показывает местное время.

Чтобы показать уже сохранённые данные без создания приглашения, выполните только запросы ниже.

## Как найти кандидата и проследить его историю

**1. Приглашения.** Строка связывает автора и зарегистрированного по ссылке кандидата. Секретный код ссылки в выборку не попадает.

```sql
SELECT id, author_user_id, status, created_at, activated_by_candidate_id
FROM invitations
ORDER BY created_at DESC
LIMIT 10;
```

**2. Текущий этап.** В `candidates` хранится общий статус карточки. В `candidate_stage_progress` лежит состояние конкретного этапа. `JOIN` связывает строки по идентификаторам. `LEFT JOIN` оставляет карточку в результате, даже если у неё ещё нет интервьюера.

```sql
SELECT c.id, c.status, p.stage_name, p.state, p.attempt_number,
       u.username AS interviewer
FROM candidates c
LEFT JOIN candidate_stage_progress p
       ON p.candidate_id = c.id AND p.stage_id = c.current_stage_id
LEFT JOIN app_users u ON u.id = p.assigned_interviewer_user_id
ORDER BY c.registered_at DESC
LIMIT 10;
```

Например, `IN_PROGRESS` и `AVAILABLE` означают, что кандидат проходит отбор и может отправить работу. После отправки ожидаются `IN_REVIEW` и `SUBMITTED`. В `interviewer` показан логин для проверки работы.

**3. Попытки и решения.** Подставьте вместо `candidate-101` нужный `id` из предыдущего запроса. Пустое `submitted_at` означает, что работа ещё не отправлена. Если решения пока нет, поле `verdict` будет пустым.

```sql
SELECT p.stage_name, a.attempt_number, a.due_at, a.submitted_at, v.verdict
FROM candidate_stage_progress p
JOIN stage_attempts a ON a.progress_id = p.id
LEFT JOIN stage_verdicts v ON v.attempt_id = a.id
WHERE p.candidate_id = 'candidate-101'
ORDER BY a.started_at;
```

**4. Голосование.** До успешного прохождения этапа строк может не быть. Поле `accepted` заполняется после подведения итога.

```sql
SELECT s.candidate_id, s.stage_id, s.status, s.accepted,
       v.voter_user_id, v.choice
FROM voting_sessions s
LEFT JOIN votes v ON v.voting_session_id = s.id
WHERE s.candidate_id = 'candidate-101'
ORDER BY s.opened_at, v.created_at;
```

## Как попробовать UPDATE без изменения карточек

В той же консоли `psql` выполните блок целиком. `BEGIN READ WRITE` разрешает запись на время одной транзакции. `CREATE TEMP TABLE` копирует два поля во временную таблицу текущего подключения. Команда `UPDATE` адресована только этой копии.

```sql
BEGIN READ WRITE;
CREATE TEMP TABLE practice AS SELECT id, status FROM candidates;
UPDATE pg_temp.practice SET status = 'Пробный статус';
SELECT c.id, c.status AS original, p.status AS experiment
FROM candidates c JOIN pg_temp.practice p ON p.id = c.id
LIMIT 5;
ROLLBACK;
SHOW transaction_read_only;
```

В результате рядом видны исходный и пробный статусы. `ROLLBACK` отменяет весь эксперимент вместе с созданием копии. В конце снова ожидается `on`. Если прервали блок или получили ошибку на середине, выполните `ROLLBACK;`.

Изменяйте настоящие карточки через сайт. Сервер держит часть состояния в памяти. Ручная правка таблиц обходит проверку прав, переходы между этапами и запись в журнал.

## Как подключиться из Windows через DBeaver или pgAdmin

Создайте подключение PostgreSQL. На этом локальном стенде параметры такие.

| Поле | Значение |
| --- | --- |
| Сервер | `127.0.0.1` |
| Порт | `5433` |
| База | `fcref_demo` |
| Пользователь и пароль | `fcref` и `fcref` |

Откройте базу `fcref_demo` → схемы → `public` → таблицы. Для просмотра откройте данные `candidates` или `selection_events`. В SQL-редакторе можно выполнить запросы выше. Для защиты от случайных правок сначала выполните `SET default_transaction_read_only = on;` в этом же подключении. Команды со знаком `\` доступны только в `psql`.

Проверьте порт командой `docker port fcref-postgres 5432` в Ubuntu. На этом компьютере файл `~/.local/share/fcref/compose.override.yml` перенаправляет порт `5433` на внутренний `5432`. В основном [docker-compose.yml](../docker-compose.yml) указан стандартный `5432`. Порт `55432` принадлежит тестовому контейнеру `fcref-plan-pg`. Его временные базы удаляются после тестов.

## Где что хранится

| Данные | Таблицы |
| --- | --- |
| Пользователи, роли, сеансы | `app_users`, `app_user_roles`, `user_sessions` |
| Правила отбора, этапы, задания | `selection_regulations`, `selection_stage_rules`, `selection_stage_tasks` |
| Приглашения, карточки, прохождение | `invitations`, `candidates`, `candidate_stage_progress` |
| Попытки, ответы, решения | `stage_attempts`, `stage_task_results`, `stage_verdicts` |
| Голосования, голоса, жалобы, блокировки | `voting_sessions`, `votes`, `complaints`, `block_records` |
| Журнал и защита от повторной команды | `selection_events`, `processed_commands` |

Таблицы приложения описаны в [schema.sql](../backend/src/main/resources/schema.sql) и в § 8.5 SAD. В PostgreSQL 16 у новой базы 18 таблиц, 134 поля и 9 внешних ключей. Часть правил проверяет Java. Например, авторство голоса проверяет `SelectionService`, а второй голос того же участника в одном голосовании дополнительно запрещает индекс `uq_vote_author`.

Для показа выполните в `psql` команды `\d votes` и `\d stage_attempts`. Затем сравните журнал с голосами. Отозванная запись остаётся в журнале. Повторный голос получает новый номер.

```sql
SELECT event_type, candidate_id, aggregate_id, occurred_at
FROM selection_events
WHERE event_type IN ('VOTE_CAST', 'VOTE_WITHDRAWN', 'VOTE_CLOSED', 'STAGE_EXPIRED')
ORDER BY event_order DESC LIMIT 10;

SELECT voting_session_id, voter_user_id, choice
FROM votes ORDER BY created_at DESC LIMIT 10;
```

[Старая схема](../tests/postgres/FCRefSystem_PostgreSQL16.sql) нужна только для регрессионных тестов в изолированной схеме. Не применяйте её к базе приложения. Данные переживают остановку контейнера. Не удаляйте том.
