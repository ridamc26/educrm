"""Settings.

Values come from the environment first, then from a `.env` file beside this
package. Nothing secret is written in code: copy `.env.example` to `.env`.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLACEHOLDER = "Please enter API Key"


def read_env_file(path: Path) -> dict[str, str]:
    """Read KEY=VALUE lines. Blank values and untouched placeholders are ignored."""
    values: dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if value and value != PLACEHOLDER:
            values[key.strip()] = value
    return values


@dataclass
class Settings:
    # "demo" adds synthetic data, simulated phone networks and a pretend home
    # connection. "office" has none of these.
    mode: str = "demo"
    institute: str = "Jacaranda Institute of Management"
    institute_domain: str = "jacaranda.example"  # links and addresses staff may share
    institute_phones: str = ""  # the institute's own public numbers, separated by commas, which staff may share
    data_dir: Path = ROOT / "data"
    key_file: str = ""  # keep the key on another drive or USB stick if you can

    # Two separate doors. The office door serves the CRM. The public door only
    # accepts messages and serves single-use student links.
    lan: bool = False
    office_port: int = 8470
    public_port: int = 8471
    home_port: int = 8472  # demo only: behaves like a connection from home
    public_url: str = ""
    visitor_header: str = ""  # set when a tunnel on this computer carries the public door, such as CF-Connecting-IP

    session_hours: int = 10
    idle_minutes: int = 20
    response_minutes: int = 15  # target for answering a student
    pass_minutes: int = 30  # an untouched new lead moves to the next counsellor
    view_limit: int = 40  # different student records one person may open...
    view_window_minutes: int = 10  # ...in this many minutes
    guess_limit: int = 15  # numbers one person may look up in ten minutes that lead to nobody on their list
    backup_dir: str = ""

    # Optional on-premise language model. Never a cloud model.
    ollama_url: str = "http://127.0.0.1:11434"
    ollama_model: str = ""

    # Live channel accounts. Leave empty to keep a channel on the simulator.
    whatsapp_token: str = ""
    whatsapp_phone_id: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_api: str = "https://graph.facebook.com/v23.0"
    exotel_sid: str = ""
    exotel_key: str = ""
    exotel_token: str = ""
    exotel_caller_id: str = ""
    exotel_api: str = "https://api.exotel.com"
    exotel_hook_secret: str = ""
    dlt_entity_id: str = ""
    whatsapp_paise: float = 11.5  # what your providers charge, before GST
    sms_paise: float = 22.5
    call_paise: float = 12.0
    asterisk_host: str = ""  # your own phone server, such as 127.0.0.1:5038
    asterisk_user: str = "educrm"
    asterisk_secret: str = ""
    asterisk_line: str = ""  # the number both sides see
    asterisk_desk: str = "PJSIP/{extension}"
    email_address: str = ""
    email_password: str = ""
    email_smtp: str = ""
    email_imap: str = ""

    extra: dict = field(default_factory=dict)

    @property
    def demo(self) -> bool:
        return self.mode == "demo"

    @property
    def tls(self) -> bool:
        """Browsers only allow device keys on localhost or over HTTPS."""
        return self.lan

    @property
    def student_url(self) -> str:
        """Address that students see in links."""
        if self.public_url:
            return self.public_url.rstrip("/")
        scheme = "https" if self.tls else "http"
        return f"{scheme}://localhost:{self.public_port}"

    @classmethod
    def load(cls, env_file: Path | None = None, **overrides) -> "Settings":
        values = read_env_file(env_file or ROOT / ".env")
        values.update({k: v for k, v in os.environ.items() if k.startswith("EDUCRM_") and v})
        chosen = {}
        for f in fields(cls):
            raw = values.get(f"EDUCRM_{f.name.upper()}")
            if f.name in overrides and overrides[f.name] is not None:
                chosen[f.name] = overrides[f.name]
            elif raw is not None and f.name != "extra":
                chosen[f.name] = _convert(raw, f.type)
        settings = cls(**chosen)
        settings.data_dir = Path(settings.data_dir)
        if not settings.data_dir.is_absolute():
            settings.data_dir = ROOT / settings.data_dir
        if settings.mode not in ("demo", "office"):
            raise ValueError("EDUCRM_MODE must be demo or office")
        return settings


def _convert(raw: str, kind: str):
    if kind == "bool":
        return raw.strip().lower() in ("1", "true", "yes", "on")
    if kind in ("int", "float"):
        return {"int": int, "float": float}[kind](raw)
    if kind == "Path":
        return Path(raw)
    return raw
