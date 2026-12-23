"""CFG-01..05, UI-01..07. Use synthetic accounts on the disposable JAR only."""

from contextlib import contextmanager
import os
from pathlib import Path
import re
import unittest

from playwright.sync_api import expect, sync_playwright

from harness import ADMIN, BLOCK, SUPPORT, VOTER, application


@contextmanager
def profile(browser):
    context = browser.new_context(viewport={"width": 1440, "height": 960}, locale="ru-RU")
    context.set_default_timeout(6000)
    try:
        yield context.new_page()
    finally:
        context.close()


def login(page, app, account):
    page.goto(app.url)
    form = page.locator("#login-form")
    expect(form).to_be_visible()
    for name, value in zip(("username", "password"), account):
        field = form.locator(f"[name={name}]")
        expect(field).to_be_visible()
        expect(field).to_have_accessible_name("Логин" if name == "username" else "Пароль")
        field.fill(value)
    form.get_by_role("button", name="Войти").click()
    expect(page.locator("#logout-button")).to_be_visible()


def open_view(page, view, person=None):
    page.locator(f'[data-view="{view}"]').click()
    if person:
        page.locator(f'[data-candidate-select="{view}"]').select_option(person.id)


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = cls.enterClassContext(application())
        cls.pw = cls.enterClassContext(sync_playwright())
        cls.chromium = cls.engine("chromium")
        cls.addClassCleanup(cls.chromium.close)

    @classmethod
    def engine(cls, name):
        options = {}
        if name == "chromium" and os.getenv("FCR_CHROMIUM"):
            options["executable_path"] = os.environ["FCR_CHROMIUM"]
        return getattr(cls.pw, name).launch(**options)

    def test_cfg01_to_05_ui01_to_03(self):
        versions, observed = {}, {}
        for name in ("chromium", "firefox", "webkit"):
            with self.subTest(engine=name):
                browser = self.engine(name)
                try:
                    versions[name] = browser.version
                    print(f"CFG {name} {browser.version}", flush=True)
                    observed[name] = self.workflow(browser, name)
                finally:
                    browser.close()
        if len(observed) == 3:
            self.assertEqual(len(set(observed.values())), 1, f"CFG-05: {versions}, {observed}")

    def test_ui06_login_palette_and_adaptive_layout(self):
        with profile(self.chromium) as page:
            page.goto(self.app.url)
            form = page.locator("#login-form")
            button = form.get_by_role("button", name="Войти")
            expect(page.locator("body")).to_have_css("background-color", "rgb(245, 247, 250)")
            expect(button).to_have_css("background-color", "rgb(37, 99, 235)")
            expect(button).to_have_css("color", "rgb(255, 255, 255)")
            expect(button).to_have_css("font-weight", "700")
            expect(button).to_have_css("border-radius", "8px")
            for width in (1440, 390):
                with self.subTest(width=width):
                    page.set_viewport_size({"width": width, "height": 900})
                    fields = [form.locator(f"[name={name}]") for name in ("username", "password")]
                    boxes = [control.bounding_box() for control in [*fields, button]]
                    for box in boxes:
                        self.assertGreaterEqual(box["height"], 40)
                        self.assertGreaterEqual(box["x"], 0)
                        self.assertLessEqual(box["x"] + box["width"], width)
                    for left, right in zip(boxes, boxes[1:]):
                        if width == 1440:
                            self.assertLessEqual(left["x"] + left["width"], right["x"])
                        else:
                            self.assertLessEqual(left["y"] + left["height"], right["y"])
                    self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)

    def test_ui07_status_badges_keep_text_and_colour(self):
        person = self.app.register()
        self.app.submit(person, "answer")
        self.app.judge(person, "PASSED")
        with profile(self.chromium) as page:
            login(page, self.app, ADMIN)
            open_view(page, "stage", person)
            badge = page.locator("#app .status-strip .badge").first
            expect(badge).to_have_text("Голосование")
            expect(badge).to_have_css("background-color", "rgb(255, 244, 214)")
            expect(badge).to_have_css("color", "rgb(183, 121, 31)")
            self.app.post(person.path("blocks"), ADMIN, BLOCK)
            page.reload()
            open_view(page, "stage", person)
            expect(badge).to_have_text("Заблокирован")
            expect(badge).to_have_css("background-color", "rgb(253, 232, 229)")
            expect(badge).to_have_css("color", "rgb(194, 65, 58)")

    def test_rbac05_logout_clears_browser_authorization(self):
        with profile(self.chromium) as page:
            login(page, self.app, ADMIN)
            page.locator("#logout-button").click()
            expect(page.locator("#login-form")).to_be_visible()
            page.reload()
            expect(page.locator("#login-form")).to_be_visible()
            expect(page.locator("[data-view]")).to_have_count(0)
            self.assertEqual(page.request.get(self.app.url + "/api/snapshot").status, 401)

    def test_ui02_card_decision_and_journal_terms(self):
        app = self.app
        p = app.register()
        app.submit(p, "work")
        app.judge(p, "FAILED", "decision")
        with profile(self.chromium) as page:
            login(page, app, p.auth)
            expect(page.locator("#app .status-strip .status-item strong")).to_have_text(
                ["Не прошел", "Анкета кандидата", "Завершен"])
            expect(page.locator("#app .stage-details strong").first).to_have_text("Анкета кандидата")
            expect(page.get_by_role("heading", name="Не пройден", exact=True)).to_be_visible()
        with profile(self.chromium) as page:
            login(page, app, ADMIN)
            expect(page.locator("#auth-panel")).to_contain_text("Администратор")
            open_view(page, "stage", p)
            expect(page.locator("#app .status-strip .status-item strong")).to_have_text(
                ["Не прошел", "Анкета кандидата", "Завершен"])
            expect(page.locator("#verdict-form option[value=FAILED]")).to_have_text("Не пройден")
            open_view(page, "journal")
            expect(page.locator(".event-list")).to_contain_text("Фиксация вердикта")
            expect(page.locator(".event-list")).to_contain_text("Отправка результата")

    @contextmanager
    def checked_page(self, browser, name, step):
        with profile(browser) as page:
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            try:
                yield page
                self.assertFalse(errors, f"{step}: {errors}")
            except Exception:
                if os.getenv("FCR_SCREENSHOTS"):
                    folder = Path(os.environ["FCR_SCREENSHOTS"])
                    folder.mkdir(exist_ok=True, parents=True)
                    page.screenshot(path=folder / f"{name}-{step}.png",
                                    mask=[page.locator(".credential-card, input, textarea, table")])
                raise

    def workflow(self, browser, name):
        app = self.app
        member = "cfg-" + name
        app.db.execute("insert into app_users values (%s,%s,'{noop}fixture','Member',true)", (member, member))
        app.db.execute("insert into app_user_roles values (%s,'MEMBER')", (member,))
        with self.checked_page(browser, name, "invite") as page:
            login(page, app, (member, "fixture"))
            open_view(page, "invitations")
            form = page.locator("#create-invitation-form")
            expect(form.get_by_text("Комментарий к рекомендации")).to_be_visible()
            form.locator("[name=comment]").fill("Кандидат клуба")
            with page.expect_response("**/api/invitations") as promise:
                form.locator("button[type=submit]").click()
            self.assertTrue(promise.value.ok)
            invitation = promise.value.json()
            link = page.locator(".credential-card a")
            expect(link).to_be_visible()
            url = link.get_attribute("href")
            self.assertTrue(url.startswith(app.url + "/activate.html?"))
            self.assertEqual(app.one("select count(*) from invitations where author_user_id=%s", member), (1,))
        with self.checked_page(browser, name, "activation") as page:
            page.goto(url)
            form = page.locator("#activation-form")
            self.assertTrue(form.locator("[name=token]").input_value() == invitation["token"])
            form.locator("[name=fullName]").fill("Кандидат " + name)
            with page.expect_response("**/api/invitations/activate") as promise:
                form.locator("button[type=submit]").click()
            self.assertTrue(promise.value.ok)
            body = promise.value.json()
            credentials = page.locator("#activation-result .credential-card")
            expect(credentials).to_be_visible()
            self.assertTrue(credentials.locator("strong").inner_text() == "Логин: " + body["username"])
            self.assertTrue(credentials.locator("code").inner_text() == "Пароль: " + body["password"])
        with self.checked_page(browser, name, "stage") as page:
            login(page, app, (body["username"], body["password"]))
            open_view(page, "stage")
            expect(page.locator("#auth-panel .user-chip span")).to_have_text("Кандидат")
            status = page.locator("#app .status-strip .status-item strong")
            expect(status).to_have_text(["В процессе", "Анкета кандидата", "Отправка результата"])
            form = page.locator("#stage-result-form")
            submit = form.locator("button[type=submit]")
            expect(submit).to_be_enabled()
            form.locator("textarea").fill("Контрольный ответ")
            with page.expect_response("**/stage-results") as result:
                submit.click()
            self.assertEqual(result.value.json()["state"], "SUBMITTED")
            expect(submit).to_be_disabled()
            expect(submit).to_have_css("opacity", "0.55")
            expect(submit).to_have_css("cursor", "not-allowed")
            page.reload()
            expect(status).to_have_text(["На проверке", "Анкета кандидата", "Проверка результата"])
            expect(submit).to_be_disabled()
            expect(page.get_by_text("Решение еще не принято")).to_be_visible()
            return tuple(status.all_text_contents()) + (submit.is_disabled(),)

    def check_confirmation(self, view, selector, kind, person=None):
        """First dismiss, then accept. Never silently accept a write without a confirmation."""
        app = self.app
        before = app.get()
        with profile(self.chromium) as page:
            login(page, app, ADMIN)
            open_view(page, view, person)
            button = page.locator(selector)
            expect(button).to_be_enabled()
            seen = []

            def decide(dialog):
                seen.append(dialog.type)
                if len(seen) == 1:
                    dialog.dismiss()
                else:
                    dialog.accept()

            page.on("dialog", decide)

            def act(accept):
                old_count = len(seen)
                button.click()
                if len(seen) > old_count:
                    self.assertEqual(seen[-1], "confirm")
                    return
                modal = page.locator('dialog[open], [role="dialog"], [role="alertdialog"]').first
                if not modal.is_visible():
                    self.fail(f"{kind}: нет запроса подтверждения перед выполнением команды")
                pattern = "Подтвердить|Да" if accept else "Отмена|Нет"
                modal.get_by_role("button", name=re.compile(pattern)).click()

            act(False)
            self.assertEqual(app.get(), before, "Cancel changed the snapshot")
            with page.expect_response(lambda r: r.request.method == "POST" and "/api/" in r.url) as response:
                act(True)
            self.assertTrue(response.value.ok)
            ids = {event["id"] for event in before["events"]}
            new = [e for e in app.get()["events"] if e["id"] not in ids and e["type"] == kind]
            self.assertEqual(len(new), 1, f"Expected exactly one {kind}")

    def test_ui04_block(self):
        self.check_confirmation("blocking", "#block-form button[type=submit]", "CANDIDATE_BLOCKED", self.app.register())

    def test_ui_decision_vote_and_close_across_engines(self):
        app = self.enterContext(application())
        app.rules("task")
        for name in ("chromium", "firefox", "webkit"):
            with self.subTest(engine=name), self.engine(name) as browser:
                person = app.register()
                app.submit(person, "answer")
                with self.checked_page(browser, name, "verdict") as page:
                    login(page, app, person.reviewer)
                    open_view(page, "stage", person)
                    form = page.locator("#verdict-form")
                    form.locator("select").select_option("PASSED")
                    with page.expect_response("**/verdicts") as response:
                        form.locator("button[type=submit]").click()
                    self.assertEqual(response.value.json()["state"], "PASSED")
                with self.checked_page(browser, name, "vote") as page:
                    login(page, app, VOTER)
                    open_view(page, "voting", person)
                    page.locator('[data-choice="SUPPORT"]').click()
                    submit = page.locator("#vote-form button[type=submit]")
                    submit.click()
                    withdraw = page.locator("[data-withdraw]")
                    expect(withdraw).to_be_visible()
                    page.once("dialog", lambda dialog: dialog.accept())
                    withdraw.click()
                    expect(withdraw).to_have_count(0)
                    submit.click()
                    expect(withdraw).to_be_visible()
                with self.checked_page(browser, name, "close") as page:
                    login(page, app, ADMIN)
                    open_view(page, "voting", person)
                    page.once("dialog", lambda dialog: dialog.accept())
                    with page.expect_response("**/voting/close") as response:
                        page.locator("#close-vote").click()
                    self.assertIs(response.value.json()["accepted"], True)
                    expect(page.locator("#app .status-strip .status-item strong").first).to_have_text("Прошел")
                self.assertEqual(app.card(person)["status"], "PASSED")

    def test_ui04_unblock(self):
        p = self.app.register()
        self.app.post(p.path("blocks"), p.reviewer, BLOCK)
        with profile(self.chromium) as page:
            login(page, self.app, ADMIN)
            expect(page.locator('#app p[role="status"]')).to_contain_text(self.app.card(p)["fullName"])
        self.check_confirmation("blocking", "#unblock-candidate", "CANDIDATE_UNBLOCKED", p)

    def test_ui05_close_vote(self):
        p = self.app.ready()
        self.app.post(p.path("votes"), VOTER, SUPPORT)
        self.check_confirmation("voting", "#close-vote", "VOTE_CLOSED", p)

    def test_ui05_activate_regulation(self):
        self.check_confirmation("regulation", "#regulation-form button[type=submit]", "REGULATION_CHANGED")

    def test_ui04_confirm_grant_and_revoke_role(self):
        app = self.app
        with self.checked_page(self.chromium, "chromium", "role") as page:
            login(page, app, ADMIN)
            open_view(page, "roles")
            form = page.locator("#role-form")
            for operation, method in [("grant", "POST"), ("revoke", "DELETE")]:
                form.locator("[name=userId]").select_option("member-1")
                form.locator("[name=role]").select_option("MODERATOR")
                form.locator("[name=operation]").select_option(operation)
                before = app.get()
                page.once("dialog", lambda dialog: dialog.dismiss())
                form.locator("button").click()
                self.assertEqual(app.get(), before)
                page.once("dialog", lambda dialog: dialog.accept())
                with page.expect_response(lambda r: r.request.method == method and "/member-1/roles" in r.url) as reply:
                    with page.expect_response("**/api/snapshot") as refresh:
                        form.locator("button").click()
                self.assertTrue(reply.value.ok)
                self.assertTrue(refresh.value.ok)
                self.assertEqual("MODERATOR" in reply.value.json()["roles"], operation == "grant")
                expect(form.locator("[name=operation]")).to_have_value("grant")

    def test_ui05_add_task_and_confirm_archive(self):
        app = self.app
        with self.checked_page(self.chromium, "chromium", "catalog") as page:
            login(page, app, ADMIN)
            open_view(page, "regulation")
            form = page.locator("#new-task")
            form.locator("[name=name]").fill("Разбор ситуации")
            form.locator("[name=description]").fill("Обоснуйте решение")
            with page.expect_response(lambda r: r.request.method == "POST" and r.url.endswith("/api/tasks")) as added:
                form.locator("button").click()
            self.assertTrue(added.value.ok)
            key = added.value.json()["id"]
            archive = page.locator("#archive-task")
            expect(archive.locator("option")).to_have_text("Первое испытание · Разбор ситуации")
            page.once("dialog", lambda dialog: dialog.dismiss())
            archive.locator("button").click()
            self.assertEqual([task["id"] for task in app.get("/tasks")], [key])
            page.once("dialog", lambda dialog: dialog.accept())
            with page.expect_response("**/api/tasks/" + key + "/archive") as archived:
                archive.locator("button").click()
            self.assertTrue(archived.value.ok)
            expect(archive.locator("button")).to_be_disabled()
            self.assertEqual(app.get("/tasks"), [])

    def test_ui04_role_control_available(self):
        with profile(self.chromium) as page:
            login(page, self.app, ADMIN)
            control = page.get_by_role("button", name=re.compile("Роли|Управление ролями|Изменить роль"))
            self.assertGreater(control.count(), 0, "UI-04: нет управления ролями в интерфейсе администратора")

    def test_ui05_archive_control_available(self):
        with profile(self.chromium) as page:
            login(page, self.app, ADMIN)
            open_view(page, "regulation")
            control = page.get_by_role("button", name=re.compile("Архивировать|В архив"))
            self.assertGreater(control.count(), 0, "UI-05: нет архивирования задания в форме регламента")


if __name__ == "__main__":
    unittest.main(verbosity=2)
