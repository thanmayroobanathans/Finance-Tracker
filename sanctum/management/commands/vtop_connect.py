"""Open VTOP in a visible browser on this computer, let the student log in, and capture what they open."""
from __future__ import annotations

import os
import shutil
import stat
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.models import User
from sanctum import engine
from sanctum import models as sm
from sanctum.vtop import schema, sync
from sanctum.vtop.companion import Companion

HOME = Path(os.environ.get("SANCTUM_HOME", Path.home() / ".sanctum"))
PROFILE = HOME / "vtop-profile"
LOCK = HOME / "vtop.lock"
POLL_SECONDS = 2.5


class Command(BaseCommand):
    help = "Capture your VTOP data through a browser window you log in to yourself."

    def add_arguments(self, parser):
        parser.add_argument("--user", help="Your Sanctum username")
        parser.add_argument("--url", default=settings.VTOP_LOGIN_URL)
        parser.add_argument("--remember", action="store_true", help="Keep the VTOP session in a private folder on this computer")
        parser.add_argument("--forget", action="store_true", help="Delete the remembered VTOP session and exit")
        parser.add_argument("--minutes", type=int, default=20, help="Stop after this many minutes")
        parser.add_argument("--apply-safe", action="store_true", help="Apply captures that have no conflicts with your own entries")
        parser.add_argument("--no-logout", action="store_true", help="Do not click VTOP's logout at the end")

    def handle(self, *args, **o):
        if o["forget"]:
            shutil.rmtree(PROFILE, ignore_errors=True)
            self.stdout.write(self.style.SUCCESS("The remembered VTOP session was deleted from this computer."))
            return
        if not o["user"]:
            raise CommandError("Pass --user with your Sanctum username.")
        try:
            user = User.objects.get(username=o["user"])
        except User.DoesNotExist as exc:
            raise CommandError(f"No Sanctum user '{o['user']}'.") from exc
        link = sync.link_for(user)
        if link is None:
            raise CommandError("Connect VTOP in Sanctum first (VTOP > Connect), so it knows what you allow.")
        try:
            from playwright.sync_api import Error as PWError, sync_playwright
        except ImportError as exc:
            raise CommandError("Playwright is not installed: pip install -r requirements-companion.txt && python -m playwright install chromium") from exc

        HOME.mkdir(parents=True, exist_ok=True)
        os.chmod(HOME, stat.S_IRWXU)
        if LOCK.exists() and time.time() - LOCK.stat().st_mtime < 3600:
            raise CommandError(f"Another capture seems to be running. If not, delete {LOCK}.")
        LOCK.write_text(str(os.getpid()))
        try:
            self._run(user, link, o, sync_playwright, PWError)
        finally:
            LOCK.unlink(missing_ok=True)

    def _run(self, user, link, o, sync_playwright, PWError):
        out = self.stdout
        with sync_playwright() as p:
            try:
                if o["remember"]:
                    PROFILE.mkdir(parents=True, exist_ok=True)
                    os.chmod(PROFILE, stat.S_IRWXU)
                    ctx = p.chromium.launch_persistent_context(str(PROFILE), headless=False)
                    browser = None
                else:
                    browser = p.chromium.launch(headless=False)
                    ctx = browser.new_context()
            except PWError as exc:
                raise CommandError("Could not open a visible browser window here. Run this on your own computer, "
                                   f"not a server. ({str(exc).splitlines()[0]})") from exc
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.goto(o["url"])
            comp = Companion(page, engine.today(), link.scopes)
            out.write(self.style.MIGRATE_HEADING("A browser window has opened on VTOP."))
            out.write("Log in there as usual. Sanctum does not see what you type and will not touch the CAPTCHA.")
            out.write("Then open the pages you want: course registration, time table, attendance, marks, exam schedule, grades…")
            out.write("Close the browser window (or press Ctrl+C here) when you are done.\n")
            deadline = time.time() + o["minutes"] * 60
            last_state = None
            try:
                while time.time() < deadline and not page.is_closed():
                    state = comp.session_state()
                    if state != last_state:
                        if state == "login":
                            out.write("· Waiting for you to log in" + (" (the CAPTCHA is yours to answer)" if comp.captcha_visible else "") + "…")
                        elif state == "authenticated":
                            out.write(self.style.SUCCESS("· Signed in. Open the pages you want to capture."))
                        if last_state == "authenticated" and state == "login":
                            out.write(self.style.WARNING("· Your VTOP session ended. Log in again in the window to continue."))
                        last_state = state
                    if state != "login":
                        for cat, n in comp.scan().items():
                            out.write(self.style.SUCCESS(f"  ✓ {schema.LABELS[cat]}: {n} new row{'s' if n != 1 else ''}"))
                    page.wait_for_timeout(POLL_SECONDS * 1000)
            except KeyboardInterrupt:
                out.write("\nStopping.")
            except PWError:
                pass  # window closed
            if not page.is_closed() and not o["no_logout"] and not o["remember"]:
                if comp.logout():
                    out.write("· Logged out of VTOP.")
            try:
                ctx.close()
                if browser:
                    browser.close()
            except PWError:
                pass
        self._stage(user, comp, o["apply_safe"])

    def _stage(self, user, comp, apply_safe):
        out = self.stdout
        if not comp.cap.found:
            out.write(self.style.WARNING("No academic tables were captured, so nothing was imported. Nothing has changed."))
            return
        try:
            made = sync.stage(user, comp.cap, "companion")
        except (sync.RateLimited, PermissionError) as exc:
            raise CommandError(str(exc)) from exc
        for imp in made:
            label = schema.LABELS.get(imp.category, imp.category)
            if imp.status == "failed":
                out.write(self.style.ERROR(f"✗ {label}: {imp.message}"))
                continue
            c = imp.counts
            if apply_safe and not c.get("conflict"):
                plan = sync.apply_import(imp, {})
                s = plan.summary
                out.write(self.style.SUCCESS(f"✓ {label}: applied ({s['create']} new, {s['update']} changed, {s['same']} same)"))
            else:
                out.write(f"• {label}: ready to review ({c.get('create', 0)} new, {c.get('update', 0)} changed, {c.get('conflict', 0)} to decide)")
        if sm.VtopImport.objects.filter(user=user, status="preview").exists():
            out.write("Review and apply in Sanctum: VTOP › History.")
