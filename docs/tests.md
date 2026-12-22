# FCRefSystem. Запуск тестов

[Проект и сценарии](ReadME.md) · [Просмотр базы](database.md)

## Запуск в WSL

Если вы ещё в PowerShell, откройте Ubuntu командой `wsl.exe -d Ubuntu-Recovered`. Из папки `FCRefSystem-Desktop` один раз перейдите в каталог проекта. Если рядом уже есть `mvnw` и `pom.xml`, этот шаг пропустите.

```bash
cd FCRefSystem
```

**Для показа** соберите проект и запустите три сценария.

```bash
./mvnw verify -Dgroup=show
```

**Для сборки и 130 проверок** запустите Maven без выбора группы. Длительные испытания запускаются отдельно.

```bash
./mvnw verify
```

На этом стенде не нужно активировать Python, задавать `PYTHONPATH` или вручную поднимать базу. Если остались в родительской папке `FCRefSystem-Desktop`, команда для показа с пересборкой — `./FCRefSystem/mvnw -f FCRefSystem verify -Dgroup=show`, с уже собранным JAR — `bash FCRefSystem/tests/check.sh show`.

| Что запустить | Команда из `FCRefSystem` |
| --- | --- |
| Только Java, 64 обычных теста | `./mvnw test` |
| Один Java-класс | `./mvnw test -Dtest=SelectionServiceTest` |
| Браузеры, 11 методов | `./mvnw verify -Dgroup=browser` |
| Схемы PostgreSQL, 7 методов | `./mvnw verify -Dgroup=model` |
| API, БД и восстановление, 21 метод | `./mvnw verify -Dgroup=delivery` |
| Контракт, полномочия и повторы, 9 методов | `./mvnw verify -Dgroup=contract` |
| Только восстановление и повторы, 9 методов | `./mvnw verify -Dgroup=recovery` |
| Срок сдачи и повторная попытка, 2 метода | `./mvnw verify -Dgroup=deadline` |
| Установка на пустую базу и повторный запуск, 1 метод | `./mvnw verify -Dgroup=installation` |
| Алгоритм подбора нагрузки, 5 методов | `./mvnw verify -Dgroup=capacity` |

При выборе `-Dgroup` Maven собирает JAR и запускает выбранную группу. Строки `Tests are skipped` в этом режиме относятся к Java. Число выполненных методов Python указано после `Ran`. Группы пересекаются. Для полного прогона уберите `-Dgroup`.

**Повтор без сборки** — `bash tests/check.sh show`. Вместо `show` можно подставить любое имя группы из таблицы. Для всех 56 методов Python с проверкой стиля интерфейса используйте `system`. После изменения исходников сначала выполните `./mvnw verify`.

На этом стенде [check.sh](../tests/check.sh) загружает настройки из `~/.local/share/fcref`, запускает тестовый контейнер `fcref-plan-pg` и ждёт PostgreSQL на порту 55432. Каждый тестовый сервер использует отдельную временную базу и свободный порт. Сайт на 8081 для тестов не требуется. Записи из тестов не попадут в [демобазу на 5433](database.md). Подготовка другого компьютера описана в [README](../tests/README.md).

Если видите `ModuleNotFoundError: No module named test_browser`, проверьте текущий каталог командой `pwd`. В папке `FCRefSystem-Desktop` нет `tests/system`. Перейдите в `FCRefSystem` и используйте Maven или `bash tests/check.sh show`.

## Короткий показ

«Участник приглашает кандидата. Кандидат отправляет работу. Назначенный интервьюер проверяет её, участники с привилегиями голосуют, администратор подводит итог. Я покажу, что видит кандидат, как сервер принимает решение и что сохраняется после перезапуска».

| Что показать | Что проверяет тест |
| --- | --- |
| [Браузеры](../tests/system/test_browser.py), CFG-01–05 | Chromium, Firefox и WebKit создают приглашение, активируют его и отправляют работу. После обновления остаётся статус «На проверке». Браузеры работают без видимого окна, в терминале выводятся версии. |
| [Сквозной сценарий](../tests/system/test_delivery.py), E2E-01–05 | Первый кандидат получает повтор, сдаёт работу и после голосования переходит на второй этап. Второму отказано. Проверяются история и доступ только к своей карточке. |
| [Перезапуск](../tests/system/test_contract.py), REC-04 | После голосования процесс Java останавливается и запускается заново с той же базой. Тест использует прежний токен, сравнивает весь снимок и отдельно сверяет голос. |

Ожидайте `Ran 3 tests` и `OK`. Это три выбранных метода из полного набора.

## Что делает verify

1. Maven выбирает JDK 17. Surefire выполняет 64 Java-теста, после этого Maven собирает JAR.
2. Failsafe запускает ещё 10 проверок границ `SelectionBoundariesIT`. Отчёты Java лежат в `backend/target/surefire-reports` и `backend/target/failsafe-reports`.
3. Checkstyle проверяет Java. Затем запускаются линтеры интерфейса и 56 методов Python. Для полного прогона ожидайте `Ran 56 tests`, `OK` и итоговое `BUILD SUCCESS`. Ошибка любого этапа передаётся Maven.

Длительные испытания запускаются по одному. Команда `bash tests/check.sh volume` проверяет 500 и 501 карточку, `smoke` проверяет сам сценарий нагрузки, `perf` запускает 20 пользователей, `stress` проверяет ступени до 40 пользователей. Эти испытания считаются отдельно от 130 методов.

## Как связать результат с документацией

Сверка по [тест-плану](https://docs.google.com/document/d/11eath9ZLDgbiaW_kvacMPkM48A6FT50oWfHewTdD-ZI/edit) и [SAD](https://docs.google.com/document/d/14kpOWF0DWiKrJjWSaCWnieQZAxL9DHs1GwvTpvWxHRo/edit). Прогон 23.12.2026 в Ubuntu 24.04 на WSL 2, Java 17, PostgreSQL 16.16. [Итоги ревью и границы проверки](review.md).

| Код и требования | Где смотреть | Результат |
| --- | --- | --- |
| UT-01–05, JAR-01–05, FR-001–018 | Java, в том числе `PlanApplicationTest` и `SelectionBoundariesIT` | 74 из 74. MockMvc вызывает контроллер внутри приложения. Для быстрых проверок используется БД H2. |
| DB-01–05, SAD § 8.6 | [test_model.py](../tests/system/test_model.py) | 7 из 7. Проверки проектного SQL и отдельных свойств схемы поставки. |
| PG, E2E, RBAC, REC, NFR-005–011 | [test_delivery.py](../tests/system/test_delivery.py) | 21 из 21. Настоящие HTTP-запросы к JAR, выборки из PostgreSQL, откат, восстановление из копии. |
| UI и CFG, NFR-001–004 | [test_browser.py](../tests/system/test_browser.py) | 11 из 11. Chromium 151.0.7922.34, Firefox 153.0, WebKit 26.5. Подтверждения и отмена операций отдельно в Chromium. |
| DB-05, REC-03/04, UI-03, RBAC-02/03 | [test_contract.py](../tests/system/test_contract.py) | 9 из 9. Формат ошибок, отключённый пользователь, ограничения БД, изменённый запрос с прежним ключом, повтор первой работы после второй, сохранность сеанса и голоса, квота, права модератора, интервьюера и администратора. |
| JAR-03, UC-05 | [test_deadline.py](../tests/system/test_deadline.py) | 2 из 2. Срок текущей попытки после перезапуска, запрет просроченной сдачи и отдельный срок исправления. |
| INST-01–05 | [test_installation.py](../tests/system/test_installation.py) | 1 из 1. Пустая БД, 18 таблиц, страницы, состояние сервера, отказ гостю и повторный запуск с данными. |
| Алгоритм поиска границы | [test_capacity.py](../tests/system/test_capacity.py) | 5 из 5 на искусственных данных. Проверяется сам генератор нагрузки. |

**Итого прошли 125 проверок приложения и 5 проверок генератора нагрузки.** В Java выполнено 64 + 10, в Python 56. Нет падений, ошибок и пропусков. Checkstyle, ESLint, Stylelint и HTMLHint прошли.

### Как показать исправления

```bash
bash tests/check.sh deadline
bash tests/check.sh recovery
```

Первая команда проверяет, что после перезапуска просроченная работа получает HTTP 409 и код `STAGE_EXPIRED`. Ключ команды и событие при отказе не записываются. Отдельно в Java [SelectionBoundariesIT](../tests/backend/java/ru/fcref/system/service/SelectionBoundariesIT.java) проверяет сдачу за секунду до срока и ровно в момент его наступления.

Во второй группе откройте `test_rec03_replay_after_retry_returns_the_original_submission`. Тест отправляет первую работу, получает разрешение на повтор и сдаёт исправление. После перезапуска повтор исходного запроса возвращает первую работу. В карточке остаётся вторая, журнал не меняется.
