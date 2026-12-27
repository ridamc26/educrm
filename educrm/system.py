"""Puts the parts together and runs the small jobs that happen on a timer."""
from __future__ import annotations

import hashlib
import hmac
import logging
import threading
import time
from pathlib import Path

from .assist import Assist
from .bus import Bus
from .config import Settings
from .db import Database, now
from .gate import Gate
from .gateway import Gateway, tariffs
from .leads import Leads
from .logbook import Logbook
from .vault import Vault, VaultError

notes = logging.getLogger("educrm")


class EduCRM:
    def __init__(self, settings: Settings):
        self.settings = settings
        tariffs.use(settings)
        data = settings.data_dir
        data.mkdir(parents=True, exist_ok=True)
        key = Path(settings.key_file) if settings.key_file else data / "keys" / "master.key"
        if (data / "educrm.db").exists() and not key.exists():  # a new key would lock everyone out of the old data
            raise VaultError(f"The key file is missing: {key}\nConnect the drive that holds it, then start again. EduCRM will not make a new key, because it could not open the student data you already have.")
        self.vault = Vault.open_or_create(key)
        self.db = Database(data / "educrm.db")
        mark, known = self.vault.fingerprint("key", "check"), self.db.setting("key_check")
        if known and known != mark:
            self.db.close()
            raise VaultError(f"This key file belongs to a different EduCRM: {key}\nUse the key that was made with this database.")
        self.db.set_setting("key_check", mark)
        self.bus = Bus()
        self.log = Logbook(self.db, self.vault, data / "keys" / "log.seal")
        self.gate = Gate(self.db, self.log, self.bus, settings)
        self.leads = Leads(self.db, self.vault, self.log, self.bus, settings)
        self.outside = None
        if settings.demo:
            from .gateway.outside import Outside
            settings.whatsapp_app_secret = settings.whatsapp_app_secret or self._secret("whatsapp")
            settings.exotel_hook_secret = settings.exotel_hook_secret or self._secret("exotel")
            self.outside = Outside(data / "outside.db", self.bus, settings.whatsapp_app_secret, settings.exotel_hook_secret)
        self.gateway = Gateway(self.db, self.vault, self.log, self.bus, self.gate, self.leads, settings, self.outside)
        self.answers = self.gateway.answers
        self.assist = Assist(self.db, self.vault, self.leads, self.gateway, settings)
        self.started_at = now()
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None

    def _secret(self, purpose: str) -> str:
        return hmac.new(self.vault.hook_key, purpose.encode(), hashlib.sha256).hexdigest()

    # ---- background jobs ---------------------------------------------------

    def start(self) -> None:
        self.answers.catch_up()
        self._worker = threading.Thread(target=self._run, name="educrm-jobs", daemon=True)
        self._worker.start()

    def _run(self) -> None:
        run_due = self.jobs()
        while not self._stop.wait(0.5):
            run_due()

    def jobs(self):
        """The background jobs. Call what this returns twice a second, and it runs whichever are due."""
        never = float("-inf")  # so every job also runs once straight after the start
        jobs = [
            [1, never, self.gateway.tick],
            [5, never, self.log.seal],
            [15, never, lambda: self.leads.pass_on_untouched(self.started_at)],
            [60, never, self.gate.tidy],
            [3600, never, self.daily_backup],
        ]
        if "email" in self.gateway.live and self.settings.email_imap:
            jobs.append([30, never, self.collect_mail])

        def run_due() -> None:
            for job in jobs:
                every, last, work = job
                if time.monotonic() - last >= every:
                    job[1] = time.monotonic()
                    try:
                        work()
                    except Exception:  # one failed job must not stop the others
                        notes.exception("A background job failed")
        return run_due

    def collect_mail(self) -> int:
        messages = self.gateway.live["email"].collect()
        for message in messages:
            self.gateway.receive(message)
        return len(messages)

    def make_backup(self) -> Path:
        """Write an encrypted backup, then clear the ones no longer needed."""
        from .backup import backup, backup_folder, share_erased, tidy
        folder = backup_folder(self.settings)
        try:
            file = backup(self, folder)
            tidy(folder)
            share_erased(self.settings, folder)
        except OSError:
            self.gate.alert("BACKUP_FAILED")
            raise
        self.db.set_setting("last_backup", str(now()))
        return file

    def daily_backup(self) -> None:
        last = int(self.db.setting("last_backup") or 0) / 1000
        if self.db.value("SELECT COUNT(*) FROM students") and time.strftime("%Y%m%d", time.localtime(last)) != time.strftime("%Y%m%d"):
            self.make_backup()

    def close(self) -> None:
        if self._stop.is_set():
            return
        self._stop.set()
        for provider in self.gateway.live.values():
            if hasattr(provider, "close"):
                provider.close()
        if self._worker:
            self._worker.join(timeout=3)
        self.bus.close()
        self.log.seal()
        self.db.close()
        if self.outside:
            self.outside.close()
