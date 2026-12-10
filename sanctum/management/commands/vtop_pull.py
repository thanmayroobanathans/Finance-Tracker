"""Sign in to VTOP from THIS device and import the student's pages into Sanctum.

Runs on the student's own computer or phone (Termux) — never on Sanctum's server. The VTOP password is
read with getpass, sent once to VTOP over HTTPS, and never written to disk, logs or the database. The
CAPTCHA is shown for the student to type; it is never solved automatically. If VTOP presents Google's
reCAPTCHA (common from data-centre IPs, rare from a personal connection), the command stops and tells the
student to use paste instead — that challenge cannot be answered off VTOP's own page.

It writes directly to the same database the site uses, so run it from the project folder with the site's
database settings (for a hosted site, set DATABASE_URL). Only recognised academic data is stored; the raw
pages and the password are discarded.
"""
from __future__ import annotations

import base64
import getpass
import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from core.models import User
from sanctum import engine
from sanctum import models as sm
from sanctum.vtop import portal, schema, sync, vault

MAX_CAPTCHA_TRIES = 4


class Command(BaseCommand):
    help = "Sign in to VTOP on this device and import your academic pages into Sanctum."

    def add_arguments(self, parser):
        parser.add_argument("--user", help="Your Sanctum username (the account to import into)")
        parser.add_argument("--username", help="Your VTOP username (you will be prompted if omitted)")
        parser.add_argument("--url", default=None, help="Override VTOP base URL (default: PFMS_VTOP_BASE)")
        parser.add_argument("--apply-safe", action="store_true",
                            help="Apply changes that do not clash with your own entries (default: stage for review)")
        parser.add_argument("--captcha-out", default=str(Path.home() / ".sanctum" / "vtop-captcha.png"),
                            help="Where to write the CAPTCHA image to look at")
        parser.add_argument("--save", action="store_true",
                            help="After signing in, save your VTOP login on THIS device, encrypted (AES-256) "
                                 "under a passphrase you choose, so you need not retype it next time")
        parser.add_argument("--forget", action="store_true",
                            help="Delete the saved VTOP login from this device and exit")
        parser.add_argument("--vault", default=str(vault.DEFAULT_PATH),
                            help="Where the encrypted login is stored on this device")

    # -- helpers
    def _resolve_user(self, name):
        qs = User.objects.all()
        if name:
            user = qs.filter(username=name).first()
            if not user:
                raise CommandError(f"No Sanctum user named {name!r}.")
            return user
        if qs.count() == 1:
            return qs.first()
        raise CommandError("Several Sanctum accounts exist; pass --user <your Sanctum username>.")

    def _credentials(self, o):
        """Return (vuser, vpass, offer_save) from the vault or by prompting. Password stays in memory only."""
        vault_path = o["vault"]
        if o["username"]:
            return o["username"], getpass.getpass("VTOP password (hidden, never stored): "), bool(o["save"])
        if vault.exists(vault_path):
            self.stdout.write(f"A saved VTOP login was found on this device ({vault_path}).")
            for _ in range(3):
                phrase = getpass.getpass("Unlock passphrase (or leave blank to type the login instead): ")
                if not phrase:
                    break
                try:
                    data = vault.load(phrase, vault_path)
                    self.stdout.write(self.style.SUCCESS("Login unlocked from this device."))
                    return data.get("username", ""), data.get("password", ""), False
                except vault.VaultError as exc:
                    self.stderr.write(self.style.WARNING(f"  {exc}"))
        vuser = input("VTOP username: ").strip()
        vpass = getpass.getpass("VTOP password (hidden, never stored): ")
        return vuser, vpass, bool(o["save"])

    def _save_credentials(self, vuser, vpass, path):
        self.stdout.write("Saving your VTOP login on THIS device only, encrypted. It never goes to Sanctum's server.")
        a = getpass.getpass("Choose an unlock passphrase: ")
        b = getpass.getpass("Repeat the passphrase: ")
        if a != b or not a:
            self.stderr.write(self.style.WARNING("Passphrases did not match; login was not saved."))
            return
        try:
            saved = vault.save({"username": vuser, "password": vpass}, a, path)
            self.stdout.write(self.style.SUCCESS(f"Saved (AES-256) to {saved}. Run with --forget to erase it."))
        except vault.VaultError as exc:
            self.stderr.write(self.style.WARNING(f"Could not save the login: {exc}"))

    def _write_captcha(self, data_url, path):
        if not data_url or "," not in data_url:
            return None
        try:
            raw = base64.b64decode(data_url.split(",", 1)[1])
        except Exception:  # noqa: BLE001
            return None
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(raw)
        return p

    def handle(self, *args, **o):
        if o["forget"]:
            removed = vault.forget(o["vault"])
            self.stdout.write(self.style.SUCCESS("Saved VTOP login erased from this device.") if removed
                              else "No saved VTOP login on this device.")
            return

        user = self._resolve_user(o["user"])
        link = sm.VtopLink.objects.filter(user=user).first()
        if link is None:
            raise CommandError("Connect VTOP in Sanctum first (open /vtop/connect/ and choose what to import), then re-run.")

        base = (o["url"] or settings.VTOP_BASE).rstrip("/")
        p = portal.Portal(state={"base": base})
        self.stdout.write(f"Opening VTOP at {base} …")
        try:
            start = p.start()
        except portal.PortalError as exc:
            self._explain(exc)
            raise CommandError("Could not open VTOP's sign-in.")

        vuser, vpass, offer_save = self._credentials(o)
        try:
            self._do_login(p, start, vuser, vpass, o["captcha_out"])
            if offer_save:
                self._save_credentials(vuser, vpass, o["vault"])
        finally:
            vpass = "x" * len(vpass)  # drop the reference promptly
            del vpass
        self.stdout.write(self.style.SUCCESS("Signed in. Reading your pages…"))

        pages = [pg for pg in portal.pages() if any(c in link.scopes for c in pg.get("categories", []))]
        applied_total, staged_total, failed = 0, 0, []
        try:
            for pg in pages:
                try:
                    htmls, meta = p.fetch(pg)
                except portal.PortalError as exc:
                    failed.append((pg["label"], str(exc)))
                    if exc.kind in ("expired", "unavailable"):
                        self.stderr.write(self.style.ERROR(f"  {pg['label']}: {exc}"))
                        break
                    continue
                a, s = self._ingest(user, pg, htmls, meta, o["apply_safe"])
                applied_total += a
                staged_total += s
                sem = f" ({meta.get('semester_label')})" if meta.get("semester_label") else ""
                self.stdout.write(f"  {pg['label']}{sem}: {a} applied, {s} staged for review")
                time.sleep(portal.PAUSE)
        finally:
            p.logout()
            self.stdout.write("Signed out of VTOP; the session was discarded.")

        self.stdout.write(self.style.SUCCESS(
            f"Done. {applied_total} record(s) applied, {staged_total} staged for review."
            + (f" Review them at /vtop/imports/." if staged_total else "")))
        for label, why in failed:
            self.stdout.write(self.style.WARNING(f"  Not read — {label}: {why}"))

    def _do_login(self, p, start, vuser, vpass, captcha_out):
        for attempt in range(1, MAX_CAPTCHA_TRIES + 1):
            captcha = ""
            if start.get("needs_captcha"):
                saved = self._write_captcha(start.get("captcha"), captcha_out)
                if saved:
                    self.stdout.write(f"CAPTCHA image saved to {saved} — open it and read the characters.")
                else:
                    self.stdout.write("VTOP wants a CAPTCHA but its image could not be saved; try paste import instead.")
                captcha = input("Type the CAPTCHA exactly as shown: ").strip()
            try:
                p.login(vuser, vpass, captcha)
                return
            except portal.PortalError as exc:
                if exc.kind == "captcha" and attempt < MAX_CAPTCHA_TRIES:
                    self.stderr.write(self.style.WARNING(f"  {exc}"))
                    start = p.start()  # fresh CAPTCHA
                    continue
                self._explain(exc)
                raise CommandError("VTOP did not accept the sign-in.")

    def _ingest(self, user, page, htmls, meta, apply_safe):
        from sanctum.vtop.tables import from_html
        tables = [t for h in htmls for t in from_html(h)]
        cap = schema.capture(tables, engine.today())
        cap.found = {c: ex for c, ex in cap.found.items() if c in page["categories"]}
        if not cap.found:
            sm.VtopImport.objects.create(user=user, category=page["categories"][0], origin="device",
                                         status="failed", message=f"Opened {page['label']} but found no matching table.")
            return 0, 0
        applied, staged = 0, 0
        for imp in sync.stage(user, cap, "device"):
            if imp.status != "preview":
                continue
            if apply_safe and not imp.counts.get("conflict"):
                plan = sync.apply_import(imp, {})
                applied += plan.summary["create"] + plan.summary["update"]
            else:
                staged += 1
        return applied, staged

    def _explain(self, exc: portal.PortalError):
        self.stderr.write(self.style.ERROR(str(exc)))
        if exc.kind == "challenge":
            self.stderr.write("VTOP is using Google's reCAPTCHA here. It cannot be answered outside VTOP's own page. "
                              "Open VTOP in a browser and use paste import on the website instead.")
        if exc.diag:
            self.stderr.write("Technical report (no personal data):")
            for step in exc.diag:
                self.stderr.write(f"  {step.get('step')}: status={step.get('status')} path={step.get('path')} {step.get('note', '')}")
