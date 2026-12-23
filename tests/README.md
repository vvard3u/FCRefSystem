# FCRefSystem. Проверки по плану тестирования

Базовый коммит `4ef1407aa6f1aa72a064d0c3eabdba5476e4bbed`. Используйте код и тесты из одной поставки.
Идентификаторы соответствуют [плану тестирования](https://docs.google.com/document/d/11eath9ZLDgbiaW_kvacMPkM48A6FT50oWfHewTdD-ZI/edit). Модель данных приведена в [разделе 8 SAD](https://docs.google.com/document/d/14kpOWF0DWiKrJjWSaCWnieQZAxL9DHs1GwvTpvWxHRo/edit).

## Безопасный запуск

После подготовки окружения в Linux или WSL выполните `npm --prefix frontend ci` и `./mvnw verify`. Для короткого показа на этой сборке используйте `bash tests/check.sh show`. Остальные группы и результаты перечислены в [инструкции по запуску](../docs/tests.md). Поиск предела нагрузки запускается отдельно и для показа не требуется.

Начните в корне репозитория. Сборка с JDK 17 запускает обычные тесты и тест роли с одним соединением `JdbcUserDirectoryTest`, собирает JAR в `backend/target` и запускает проверки границ `SelectionBoundariesIT`. В PowerShell вместо `bash mvnw` используйте `.\mvnw.cmd`. Если установлен Maven 3.9, можно воспользоваться `mvn`.

```sh
bash mvnw -f backend/pom.xml "-Dtest=*Test,SelectionBoundariesIT" package checkstyle:check
```

Если Mockito не может подключить агент к виртуальной машине в изолированной среде, укажите путь к `byte-buddy-agent` из зависимостей сборки. Пример для Linux и Maven с локальным репозиторием по умолчанию приведён ниже.

```sh
AGENT="$HOME/.m2/repository/net/bytebuddy/byte-buddy-agent/1.14.19/byte-buddy-agent-1.14.19.jar"
mvn -f backend/pom.xml "-DargLine=-javaagent:$AGENT" package
mvn -f backend/pom.xml "-DargLine=-javaagent:$AGENT" -Dtest=SelectionBoundariesIT test
```

## Проверки поставки

Сначала соберите JAR из исходников, даже если в архиве есть готовый файл в `dist`. Подготовьте PostgreSQL 16 на порту 55432 отдельно от приложения. Тесты запускают собственный JAR на случайном местном порту. Сценарии создают и удаляют только базы `fcr_test_<uuid>` на `127.0.0.1`. Проверки DDL работают во временной схеме с откатом. У тестовой роли должны быть права создавать базы.

Установите Python 3.11+ и клиент PostgreSQL 16. Проверьте `pg_dump --version` и `pg_restore --version` в том же терминале. Без обеих команд REC-05 будет пропущен. Установленный отдельно Chromium можно указать в `FCR_CHROMIUM`. Папка для снимков экрана при ошибке задаётся переменной `FCR_SCREENSHOTS`.

### Linux и macOS

```sh
python3 -m venv .venv
. .venv/bin/activate
export PGPORT=55432 PGUSER=fcref
export PGPASSWORD="$(python -c 'import secrets; print(secrets.token_hex(16))')"
docker run --rm -d --name fcref-plan-pg -p "127.0.0.1:$PGPORT:5432" \
  -e POSTGRES_USER="$PGUSER" -e POSTGRES_PASSWORD="$PGPASSWORD" postgres:16
docker exec fcref-plan-pg pg_isready -U fcref -d postgres
```

### Windows PowerShell

```powershell
py -3.11 -m venv .venv
$env:Path = "$PWD\.venv\Scripts;$env:Path"
$env:PGPORT = "55432"
$env:PGUSER = "fcref"
$env:PGPASSWORD = [guid]::NewGuid().ToString("N")
docker run --rm -d --name fcref-plan-pg -p "127.0.0.1:55432:5432" -e POSTGRES_USER=fcref -e "POSTGRES_PASSWORD=$env:PGPASSWORD" postgres:16
docker exec fcref-plan-pg pg_isready -U fcref -d postgres
```

Если установлена другая версия Python 3.11+, замените `-3.11` на её номер.

### Общие команды

Для бизнес-циклов нужен Chrome или Chromium и совместимый ChromeDriver. При первом запуске Selenium Manager может загрузить драйвер. Для запуска без загрузок добавьте `chromedriver` в `PATH`, а для нестандартного расположения браузера задайте `FCR_CHROMIUM` с полным путём к исполняемому файлу.

Дождитесь `accepting connections` в проверке `pg_isready` и работайте в том же терминале. Для Linux с недостающими библиотеками браузеров дополнительно выполните `python -m playwright install-deps`.

```sh
python -m pip install -r tests/requirements.txt
python -m playwright install chromium firefox webkit
python -m unittest discover -s tests/system -p "test_*.py" -v
```

Для выборочного запуска укажите файл и при необходимости класс или метод.

```sh
python tests/system/test_model.py
python tests/system/test_delivery.py LiveTests.test_pg01_link_account_stage_and_duplicate_activation
python tests/system/test_browser.py BrowserTests.test_cfg01_to_05_ui01_to_03
python tests/system/test_capacity.py
```

## Что проверяет каждый набор

| Раздел плана | Файл | Предмет проверки |
| --- | --- | --- |
| UT-01, 5.2, 5.3 | DomainContractTest.java | Состояния карточки, попытки, приглашения, голоса, блокировки, авторы, время, перечисления JSON |
| UT-02, JAR-01, REC-03 | SelectionPolicyTest.java | Настройки квоты и срока, проверка пользователя, порядок записи события и снимка, отсутствие повторной записи |
| UT-03 | ApiErrorContractTest.java | Код HTTP и поля ApiError для неверных данных, отказа в доступе, отсутствия объекта и конфликта |
| UT-03, UT-04, JAR-01–05, RBAC-01–05 | PlanApplicationTest.java | Контекст Spring, MockMvc, H2, контроллер, проверка владельца и назначенного интервьюера, откат снимка |
| UT-05 | Maven Surefire, Failsafe | При `verify` отчёты находятся в `backend/target/surefire-reports` и `backend/target/failsafe-reports` |
| JAR-03, UC-05 | SelectionBoundariesIT.java, test_deadline.py | Срок ровно в момент сдачи, повтор до и после срока, новая попытка и перезапуск |
| RBAC-02/03, REC-03/04, DB-05, UI-03 | test_contract.py | Права модератора, интервьюера и администратора, ключи повторов, сеанс, ограничения базы и квота |
| Дополнительно к плану | test_installation.py | Первый запуск на пустой БД, интерфейс, доступ гостя, создание карточки и повторный запуск |
| JAR-01, JAR-04, JAR-05 | SelectionBoundariesIT.java | Срок приглашения и голосования, освобождение квоты, запрет голоса и подведения итога при блокировке |
| DB-01–05 | test_model.py | Схема JAR, SQLSTATE, контрольные выборки после отката и отдельная проверка ранней схемы |
| PG-01–05, E2E-01–05, REC-01–05 | test_delivery.py | Команды JAR, записи в PostgreSQL, повтор и конкуренция запросов, сбой записи, перезапуск и восстановление копии |
| RBAC-01, RBAC-05 | test_delivery.py, test_browser.py | Проверка вложенных полей ответа, анонимного запроса, выхода и сроков действия сеанса |
| BC-01–03 | test_cycle.py | Selenium проходит путь от выдачи приглашения до приёма после повтора, отказа интервьюера и отказа по голосованию. Итоги, роли и события сверяются с БД. |
| UI-01–07, CFG-01–05 | test_browser.py | Приглашение, регистрация, работа кандидата, вердикт, отзыв и повторная подача голоса, закрытие в трёх движках. В Chromium проверяются также термины, подтверждения, цвета статусов, недоступные кнопки и компоновка формы входа при ширине 390 и 1440 пикселей. |
| VOL-01–05 | volume.py | Независимая проверка 500 карточек и 501-й, повторной попытки и журнала |
| PERF-01–05, STRESS-01–05 | selection.jmx, load.py | Apache JMeter измеряет время ответов. Проверяются пределы времени ответа при 20 пользователях и поиск границы при росте нагрузки |
| Поиск границы нагрузки | test_capacity.py | Поиск границы на заданных искусственных значениях. В число проверок продукта не входит |

Пять случаев JAR представляют проверки прецедентов через контроллер. Исполняемая поставка дополнительно проверяется через HTTP и SQL. Отмена приглашения и отзыв собственного голоса проверяются через HTTP в `test_contract.py`. Текущая схема БД приведена в § 8.5 SAD.

Сеанс проверяют по выданному токену. В изолированной базе меняют время входа и последней активности. Через 7 суток бездействия, 30 суток после входа и после выхода ожидается HTTP 401. Для ролей и архивирования проверяют отмену, подтверждение и состояние после команды. Для уже назначенного задания проверяют сохранение ответа после архивации.

## Объём и нагрузка

Для `smoke`, `perf` и `stress` распакуйте Apache JMeter 5.6.3 и добавьте его каталог `bin` в `PATH`. Проверьте `jmeter -v`. В WSL также поддерживается `~/.local/share/fcref/apache-jmeter-5.6.3/bin/jmeter`. Для `verify` и `volume` JMeter не требуется.

Сценарий [selection.jmx](system/selection.jmx) выполняет HTTP-запросы и проверяет ответы. Python готовит отдельную БД и данные для потоков, читает JTL и сверяет итог с PostgreSQL. Отчёты JMeter лежат в `backend/target/jmeter/<дата-время>/`. В `profile.jtl` записано семь отдельных операций, в `20-perf.jtl` — запросы нагрузки вместе с прогревом. В итоговый расчёт входят только измерения после прогрева.

Выполняйте испытания по одному на выделенном стенде. Подготовка карточек выполняется через API перед каждым запуском. Длительность подготовки в расчёт времени ответа не входит.

```sh
python tests/system/volume.py
python tests/system/load.py smoke
python tests/system/load.py perf --samples perf.jsonl
python tests/system/load.py stress --maximum 40 --samples stress.jsonl
```

- `smoke` проверяет сам сценарий на 25 карточках за 10 секунд измерений. Его результат не определяет допустимую нагрузку.
- `perf` выполняет разовые замеры чтения и шести команд. Затем 20 отдельных учётных записей администратора чередуют чтение снимка и блокировку либо снятие блокировки на своей выделенной карточке. Между действиями проходит 1 с. После 60 с прогрева измерения идут 300 с. Состояние и число событий сверяются с БД.
- `stress` начинает с 20 пользователей. Шаг равен 10, допустимый верхний предел от 20 до 100. Указывайте согласованный предел стенда. Между последней успешной и первой неуспешной ступенями выполняется уточнение до одного пользователя. Граница перепроверяется на трёх независимых наборах с одинаковым объёмом. В конце нагрузка возвращается к 20 пользователям. Если все ступени успешны, установлен только нижний предел.
- В файлы JSONL записываются длительности отдельных запросов без тел, паролей и токенов. Предел для чтения составляет 2 с, для записи 3 с. В итогах указаны максимум, 95-й процентиль, число превышений и коды ответов. Не усредняйте неудачные запросы вместе с успешными при принятии решения.

Если использовали контейнер из примера, завершите его после всех запусков.

```sh
docker stop fcref-plan-pg
unset PGPASSWORD PGPORT PGUSER
```

В PowerShell после остановки тестового контейнера очистите переменные через `Remove-Item Env:PGPASSWORD, Env:PGUSER, Env:PGPORT`.
