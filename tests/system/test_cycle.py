"""Business cycles in Selenium. Only fixture setup and independent checks bypass the UI."""

import os
import shutil
import unittest

from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import Select, WebDriverWait

from harness import ADMIN, MEMBER, REVIEWERS, VOTER, application


class BusinessCycleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = cls.enterClassContext(application())
        cls.app.rules("Задание")
        options = webdriver.ChromeOptions()
        options.add_argument("--headless=new")
        options.add_argument("--window-size=1440,960")
        if os.getenv("FCR_CHROMIUM"):
            options.binary_location = os.environ["FCR_CHROMIUM"]
        options.add_experimental_option("prefs", {"credentials_enable_service": False,
                                                 "profile.password_manager_leak_detection": False})
        cls.browser = webdriver.Chrome(service=Service(shutil.which("chromedriver")), options=options)
        cls.addClassCleanup(cls.browser.quit)
        cls.wait = WebDriverWait(cls.browser, 8, poll_frequency=0.1)

    def element(self, selector):
        return self.wait.until(EC.visibility_of_element_located((By.CSS_SELECTOR, selector)))

    def login(self, account, view):
        if self.browser.find_elements(By.ID, "logout-button"):
            self.element("#logout-button").click()
            self.element("#login-form")
        self.browser.get(self.app.url)
        for field, value in zip(("username", "password"), account):
            control = self.element(f"[name={field}]")
            control.clear()
            control.send_keys(value)
        self.element("#login-form button").click()
        self.element(f'[data-view="{view}"]').click()
        if view in ("stage", "voting") and account != self.candidate:
            picker = Select(self.element(f'[data-candidate-select="{view}"]'))
            picker.select_by_value(self.card_id)

    def submit_form(self, form, message):
        self.element(f"#{form} button[type=submit]").click()
        self.wait.until(EC.text_to_be_present_in_element((By.ID, "toast"), message))

    def setUp(self):
        self.login(MEMBER, "invitations")
        self.submit_form("create-invitation-form", "Приглашение создано")
        link = self.element(".credential-card a").get_attribute("href")
        self.element("#logout-button").click()
        self.element("#login-form")
        self.browser.get(link)
        name = self._testMethodName
        self.element("[name=fullName]").send_keys(name)
        self.element("#activation-form button[type=submit]").click()
        self.candidate = tuple(self.element("#activation-result " + tag).text.split(": ", 1)[1]
                               for tag in ("strong", "code"))
        self.card_id, self.user_id = self.app.one(
            "select id, candidate_user_id from candidates where full_name=%s", name)
        reviewer, = self.app.one(
            "select assigned_interviewer_user_id from candidate_stage_progress where candidate_id=%s", self.card_id)
        self.reviewer = REVIEWERS[reviewer]

    def submit(self, answer):
        self.login(self.candidate, "stage")
        self.element("#stage-result-form textarea").send_keys(answer)
        self.submit_form("stage-result-form", "Результат отправлен")
        self.assertFalse(self.element("#stage-result-form button").is_enabled())
        self.assertEqual(self.element(".status-strip strong").text, "На проверке")

    def decide(self, verdict):
        self.login(self.reviewer, "stage")
        Select(self.element("[name=verdict]")).select_by_value(verdict)
        self.submit_form("verdict-form", "Вердикт сохранен")

    def vote(self, choice):
        self.login(VOTER, "voting")
        self.element(f'[data-choice="{choice}"]').click()
        self.submit_form("vote-form", "Голос принят")
        self.login(ADMIN, "voting")
        self.element("#close-vote").click()
        self.wait.until(EC.alert_is_present()).accept()
        self.wait.until(EC.text_to_be_present_in_element((By.ID, "toast"), "Голосование закрыто"))

    def check_outcome(self, status, events):
        self.assertEqual(self.app.one("select status from candidates where id=%s", self.card_id), (status,))
        member = self.app.one("select count(*) from app_user_roles where user_id=%s and role='MEMBER'", self.user_id)
        self.assertEqual(member, (1 if status == "PASSED" else 0,))
        rows = self.app.rows("select event_type from selection_events where candidate_id=%s order by event_order",
                             self.card_id)
        self.assertEqual([kind for kind, in rows if kind in {"STAGE_RESULT_SUBMITTED", "VERDICT_RECORDED",
                          "VOTE_OPENED", "VOTE_CAST", "VOTE_CLOSED"}], events)

    def test_retry_then_admission(self):
        self.submit("Первый ответ")
        self.decide("RETRY")
        self.submit("Исправленный ответ")
        self.decide("PASSED")
        self.vote("SUPPORT")
        self.assertEqual(self.element(".status-strip strong").text, "Прошел")
        self.check_outcome("PASSED", ["STAGE_RESULT_SUBMITTED", "VERDICT_RECORDED"] * 2 +
                           ["VOTE_OPENED", "VOTE_CAST", "VOTE_CLOSED"])
        attempts = self.app.rows("select a.attempt_number, a.submitted_result from stage_attempts a "
                                 "join candidate_stage_progress p on p.id=a.progress_id "
                                 "where p.candidate_id=%s order by a.attempt_number", self.card_id)
        self.assertEqual(attempts, [(1, "Первый ответ"), (2, "Исправленный ответ")])

    def test_reviewer_rejects(self):
        self.submit("Ответ без обоснования")
        self.decide("FAILED")
        self.check_outcome("FAILED", ["STAGE_RESULT_SUBMITTED", "VERDICT_RECORDED"])
        self.assertEqual(self.app.one("select count(*) from voting_sessions where candidate_id=%s", self.card_id), (0,))

    def test_vote_rejects(self):
        self.submit("Полный ответ")
        self.decide("PASSED")
        self.vote("REJECT")
        self.assertEqual(self.element(".status-strip strong").text, "Не прошел")
        self.check_outcome("FAILED", ["STAGE_RESULT_SUBMITTED", "VERDICT_RECORDED",
                           "VOTE_OPENED", "VOTE_CAST", "VOTE_CLOSED"])
