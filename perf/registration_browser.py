"""Run with Playwright and a local Chromium: manage.py test perf.registration_browser."""
import os
import re
from unittest.mock import patch
from urllib.parse import urlencode

from django.apps import apps
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core import mail
from django.http import HttpResponse
from django.test import override_settings
from django.urls import path, reverse
from django.utils.html import format_html
from playwright.sync_api import expect, sync_playwright

from club import providers
from config.urls import urlpatterns as production_urls


def authorize(request, provider):
    callback = request.GET["redirect_uri"]
    expected = f"http://localhost:{request.get_port()}" + reverse(provider + "_callback")
    if callback != expected:
        return HttpResponse(status=400)
    state = request.GET["state"]
    return HttpResponse(format_html(
        '<a href="{}">Подтвердить</a> <a href="{}">Отменить</a>',
        callback + "?" + urlencode({"code": "test-code", "state": state}),
        callback + "?" + urlencode({"error": "access_denied", "state": state}),
    ))


urlpatterns = [path("test-provider/<slug:provider>/", authorize), *production_urls]


@override_settings(ROOT_URLCONF=__name__, EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
                   QUEUE_EMAIL=False, GITHUB_CLIENT_ID="test", GITHUB_CLIENT_SECRET="test",
                   TELEGRAM_CLIENT_ID="test", TELEGRAM_CLIENT_SECRET="test")
class RegistrationBrowserTests(StaticLiveServerTestCase):
    # Include the release's FK-linked application archive in PostgreSQL's test flush.
    available_apps = [config.name for config in apps.get_app_configs()]

    def submit_mail_code(self, page, address):
        expect(page.get_by_label("Код из письма")).to_have_attribute("inputmode", "numeric")
        self.assertEqual(mail.outbox[-1].to, [address.lower()])
        code = re.search(r"\b\d{6}\b", mail.outbox[-1].body).group()
        page.get_by_label("Код из письма").fill(code)
        page.get_by_role("button", name="Подтвердить почту").click()

    def fits(self, page):
        self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))

    def run_path(self, ctx, method, width):
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.set_default_timeout(7000)
        name = f"{method}-{width}"
        address = name + "@mai.education"
        personal = name + "@example.org"
        password = "Local-fixture-Password-27"
        url = self.live_server_url
        page.goto(url)
        expect(page.get_by_role("img", name="MyEducation")).to_be_visible()
        expect(page.get_by_role("heading", name="Вход", exact=True)).to_be_visible()
        self.fits(page)
        expect(page.get_by_label("Пароль")).to_be_hidden()
        page.get_by_label("Почта").fill("student@gmail.com")
        expect(page.get_by_label("Пароль")).to_be_visible()
        page.get_by_label("Пароль").fill("previously entered")
        page.get_by_label("Почта").fill(f"code-{name}@MAI.EDUCATION")
        expect(page.get_by_label("Пароль")).to_be_hidden()
        expect(page.get_by_label("Пароль")).to_have_value("")
        if method == "password":
            page.get_by_role("button", name="Получить код").click()
            expect(page.get_by_role("heading", name="Введите код из письма")).to_be_visible()
            page.get_by_role("link", name="Изменить адрес").click()
        page.get_by_role("link", name="Зарегистрироваться", exact=True).click()
        expect(page.get_by_role("heading", name="Введите почту МАИ")).to_be_visible()
        expect(page.get_by_text("Открыть почту МАИ")).to_have_attribute("target", "_blank")
        self.fits(page)
        page.get_by_label("Почта").fill(address)
        page.get_by_role("button", name="Получить код").click()
        expect(page.get_by_role("heading", name="Введите код из письма")).to_be_visible()
        self.fits(page)
        self.submit_mail_code(page, address)
        page.goto(url + "/register/")
        expect(page.get_by_text("Обычная регистрация")).to_be_visible()
        self.fits(page)
        if method == "password":
            page.get_by_label("Личная почта").fill(personal)
            page.get_by_label("Пароль").fill(password)
            page.get_by_role("button", name="Зарегистрироваться", exact=True).click()
            page.goto(url + "/register/")
            self.submit_mail_code(page, personal)
        else:
            button = page.get_by_role("button", name="Зарегистрироваться через " + method, exact=True)
            button.click()
            page.get_by_text("Отменить").click()
            expect(button).to_be_visible()
            button.click()
            page.get_by_text("Подтвердить", exact=True).click()
        page.goto(url)
        expect(page.get_by_role("heading", name="Имя и учебная группа")).to_be_visible()
        self.fits(page)
        if method == "password":
            page.get_by_text("Моей группы нет в списке").click()
            page.get_by_label("Полный код вашей группы").fill("М8О-199БВ-26")
            page.get_by_role("button", name="Сообщить о группе").click()
            expect(page.get_by_text("Запрос на проверке", exact=False)).to_be_visible()
        page.get_by_label("Имя").fill("Анна")
        page.get_by_label("Фамилия").fill(name)
        course = page.locator("#id_course")
        group = page.get_by_label("Учебная группа")
        course.select_option("2")
        group.select_option("М8О-201БВ-25")
        course.select_option("1")
        expect(group).to_have_value("")
        expect(group.locator('option[value="М8О-201БВ-25"]')).to_have_count(0)
        if method == "password":
            group.evaluate("(el) => el.add(new Option('М8О-201БВ-25', 'М8О-201БВ-25'))")
            group.select_option("М8О-201БВ-25")
            page.get_by_role("button", name="Перейти на карту").click()
            expect(page.get_by_text("Выберите группу своего курса.")).to_be_visible()
        group.select_option("М8О-103БВ-26")
        page.get_by_role("button", name="Перейти на карту").click()
        expect(page).to_have_url(url + "/")
        welcome = page.locator(".welcome-note")
        expect(welcome.get_by_role("link", name="Заполнить профиль")).to_be_visible()
        welcome.get_by_role("link", name="Заполнить профиль").click(trial=True)
        self.assertIn("hh.ru", welcome.inner_text())
        for label in ("GitHub", "Telegram"):
            self.assertEqual(label in welcome.inner_text(), method != label)
        page.reload()
        expect(welcome).to_have_count(0)
        ctx.clear_cookies()
        page.goto(url)
        if method == "password":
            page.get_by_label("Почта").fill(personal)
            page.get_by_label("Пароль").fill(password)
            page.get_by_role("button", name="Войти", exact=True).click()
        else:
            page.get_by_role("button", name="Войти через " + method).click()
            page.get_by_text("Подтвердить", exact=True).click()
        expect(page).to_have_url(url + "/")
        page.goto(url + "/me/")
        expect(page.locator('[name="name"]')).to_have_value("Анна " + name)
        self.assertEqual(errors, [])

    def test_registration_and_returning_login(self):
        # A distinct origin exercises the actual browser redirect and session-cookie boundary.
        provider_origin = self.live_server_url.replace("://localhost:", "://127.0.0.1:")
        urls = {key: provider_origin + "/test-provider/" + key + "/" for key in ("github", "telegram")}
        with patch.dict(providers.AUTHORIZE_URLS, urls), sync_playwright() as pw:
            browser = pw.chromium.launch(channel=os.getenv("PERF_BROWSER_CHANNEL") or None, headless=True)
            for width, height in ((390, 844), (1440, 900)):
                for method in ("password", "GitHub", "Telegram"):
                    identity = {"external_id": str(width), "username": "student", "details": {}, "url": ""}
                    with (
                        self.subTest(width=width, method=method),
                        patch.object(providers, "github_identity", return_value=identity),
                        patch.object(providers, "telegram_identity", return_value=identity),
                        browser.new_context(viewport={"width": width, "height": height},
                                            is_mobile=width < 500, has_touch=width < 500) as ctx,
                    ):
                        self.run_path(ctx, method, width)
            browser.close()
