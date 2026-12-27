"""Command line: python -m educrm [serve | reset | init | setup-link | backup | restore | check-log | break-in]"""
from __future__ import annotations

import argparse
import getpass
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import __version__
from .config import Settings


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # old Windows consoles cannot print every character
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if sys.version_info < (3, 10):
        print("EduCRM needs Python 3.10 or newer. Get it from python.org.")
        return 1
    parser = argparse.ArgumentParser(prog="python -m educrm", description="EduCRM keeps student data inside the office.")
    commands = parser.add_subparsers(dest="command")
    serve = commands.add_parser("serve", help="start EduCRM")
    serve.add_argument("--open", action="store_true", help="open the browser when ready")
    serve.add_argument("--lan", action="store_true", default=None, help="let other office computers connect, over HTTPS")
    serve.add_argument("--fresh", action="store_true", help="demo only: reload the synthetic data first")
    commands.add_parser("reset", help="demo only: reload the synthetic data")
    commands.add_parser("init", help="office mode: create the first manager and network")
    commands.add_parser("setup-link", help="print a one-time link that registers a computer")
    backup = commands.add_parser("backup", help="write an encrypted backup")
    backup.add_argument("folder", nargs="?", default="")
    restore = commands.add_parser("restore", help="restore an encrypted backup (stop EduCRM first)")
    restore.add_argument("file")
    commands.add_parser("check-log", help="check that no log entry was changed or removed")
    commands.add_parser("break-in", help="attack the running server and report what held")
    parser.add_argument("--version", action="version", version=f"EduCRM {__version__}")
    args = parser.parse_args()
    command = args.command or "serve"

    from .system import EduCRM
    from .vault import VaultError
    try:
        crm = EduCRM(Settings.load(lan=getattr(args, "lan", None)))
    except (VaultError, ValueError) as error:
        print(error)
        return 1
    try:
        return {"serve": _serve, "reset": _reset, "init": _init, "setup-link": _setup_link, "backup": _backup, "restore": _restore,
                "check-log": _check_log, "break-in": _break_in}[command](crm, args)
    finally:
        if command != "serve":
            crm.close()


def _address(crm) -> str:
    return f"{'https' if crm.settings.tls else 'http'}://localhost:{crm.settings.office_port}"


def _serve(crm, args) -> int:
    from .serve import Doors
    s = crm.settings
    fresh = s.demo and getattr(args, "fresh", False)
    if not s.demo and not crm.db.value("SELECT COUNT(*) FROM staff"):
        print("No staff yet. Run: python -m educrm init")
        crm.close()
        return 1
    doors = Doors(crm)
    busy = doors.open()  # before any data is touched: another window may be using it
    if busy:
        return _busy(crm, busy, fresh, getattr(args, "open", False))
    if fresh or (s.demo and not crm.db.value("SELECT COUNT(*) FROM staff")):
        from .seed import seed
        print("Loading synthetic data...", flush=True)
        made = seed(crm)
        print(f"  {made['students']} invented students, {made['events']:,} conversations and calls, {made['staff']} staff")
    if s.lan:
        _add_own_network(crm)
    link = f"{_address(crm)}/#setup={crm.gate.new_setup_token()}"
    print(f"\nEduCRM {__version__} is running for {s.institute}.\n")
    print(f"  Office app      {_address(crm)}")
    print(f"  College site    {s.student_url}")
    if s.demo:
        print(f"  Student phone   {s.student_url}/phone")
        print(f"  From home       http{'s' if s.tls else ''}://localhost:{s.home_port}   (always refused)")
    if s.lan:
        from .certificate import lan_addresses
        for a in lan_addresses():
            print(f"  Other computers https://{a}:{s.office_port}")
        print(f"  Install once on each office computer: {doors.authority}")
    print(f"\n  First time in this browser? Use this link once, within 30 minutes:\n  {link}\n\nPress Ctrl+C to stop.\n", flush=True)
    if getattr(args, "open", False):
        threading.Thread(target=lambda: (time.sleep(1.2), webbrowser.open(link)), daemon=True).start()
    _steady_window()
    try:
        doors.run_forever()
    except KeyboardInterrupt:
        pass
    print("EduCRM has stopped.")
    return 0


def _busy(crm, ports: list[int], fresh: bool, open_it: bool) -> int:
    """Something holds our ports. If it is EduCRM itself, just show it."""
    from .serve import is_educrm
    s = crm.settings
    if not is_educrm(s.office_port, s.tls):
        print(f"Port {', '.join(map(str, ports))} is used by another program.")
        print("Close that program, or set EDUCRM_OFFICE_PORT, EDUCRM_PUBLIC_PORT and EDUCRM_HOME_PORT in .env.")
    elif fresh:
        print("EduCRM is already open in another window, so nothing was reloaded.\nClose that window, then start this again.")
    else:
        link = f"{_address(crm)}/#setup={crm.gate.new_setup_token()}"
        print(f"EduCRM is already open in another window. Use it here:\n  {link}")
        if open_it:
            webbrowser.open(link)
        crm.close()
        return 0
    crm.close()
    return 1


def _steady_window() -> None:
    """On Windows, a click inside the black window starts a selection, which can freeze whatever prints next.

    Turn that off for this window, so an accidental click cannot stop EduCRM."""
    if sys.platform != "win32":
        return
    import ctypes
    try:
        kernel, mode = ctypes.windll.kernel32, ctypes.c_uint()
        window = kernel.GetStdHandle(-10)
        if kernel.GetConsoleMode(window, ctypes.byref(mode)):
            kernel.SetConsoleMode(window, (mode.value & ~0x40) | 0x80)  # quick edit off, extended flags on
    except (AttributeError, OSError):
        pass


def _add_own_network(crm) -> None:
    import ipaddress
    from .certificate import lan_addresses
    from .gate import Refused
    for a in lan_addresses():
        if ipaddress.ip_address(a).is_private and not crm.gate.office_network(a):
            try:
                crm.gate.add_network(f"{a}/24", "Office LAN")
                print(f"Added this computer's network to the office list: {a}/24")
            except Refused:
                pass


def _reset(crm, args) -> int:
    from .seed import seed
    if not crm.settings.demo:
        print("This works only in demo mode. Office data was not touched.")
        return 1
    made = seed(crm)
    print(f"Fresh synthetic data: {made['students']} students, {made['events']:,} events.")
    return 0


def _init(crm, args) -> int:
    from .gate import add_staff
    if crm.settings.demo:
        print("Set EDUCRM_MODE=office in .env first. Demo mode already has staff.")
        return 1
    if crm.db.value("SELECT COUNT(*) FROM staff"):
        print("The first manager already exists.")
        return 1
    name, login = input("Manager's full name: ").strip(), input("Sign-in name: ").strip().lower()
    password = getpass.getpass("Password (10 characters or more): ")
    if not name or not login or len(password) < 10:
        print("Nothing saved. Enter a name, a sign-in name and a longer password.")
        return 1
    for i, level in enumerate(("Undergraduate", "Postgraduate"), 1):
        crm.db.run("INSERT OR IGNORE INTO teams(id,name,level) VALUES(?,?,?)", i, level, level)
    add_staff(crm.db, login, name, "manager", password)
    from .seed import TEMPLATES
    for title, language, purpose, body in TEMPLATES:
        crm.db.run("INSERT INTO templates(name,language,purpose,body) VALUES(?,?,?,?)", title, language, purpose, body)
    for cidr, label in (("127.0.0.0/8", "This computer"), ("::1/128", "This computer")):
        crm.gate.add_network(cidr, label)
    print("Saved. Start with: python -m educrm serve --lan\nThen add your staff and programmes on the Set-up screen.")
    return 0


def _setup_link(crm, args) -> int:
    print(f"Open this once, within 30 minutes, on the computer you want to register:\n{_address(crm)}/#setup={crm.gate.new_setup_token()}")
    return 0


def _backup(crm, args) -> int:
    from .backup import backup, backup_folder, share_erased
    folder = Path(args.folder) if args.folder else backup_folder(crm.settings)
    file = backup(crm, folder)
    share_erased(crm.settings, folder)
    print(f"Encrypted backup written: {file}\nKeep the key file somewhere else. Without it, nobody can open this backup.")
    return 0


def _restore(crm, args) -> int:
    from .backup import ERASED, erase_again, patiently, restore
    from .serve import port_free
    from .system import EduCRM
    from .vault import VaultError
    if not port_free("127.0.0.1", crm.settings.office_port):
        print("EduCRM is still running. Stop it first, then restore.")
        return 1
    target = crm.settings.data_dir / "educrm.db"
    ready, earlier = target.with_name("restoring.db"), target.with_name(f"before-restore-{time.strftime('%Y%m%d-%H%M%S')}.db")
    crm.close()  # this also folds the two files below into the database
    try:
        restore(Path(args.file), crm.vault, ready)  # nothing is touched until the whole backup has been checked
        for extra in ("-wal", "-shm"):
            patiently(Path(str(target) + extra).unlink, True)
        if target.exists():
            patiently(target.replace, earlier)
        try:
            patiently(ready.replace, target)
        except OSError:  # put the present data back where it was
            if earlier.exists():
                patiently(earlier.replace, target)
            raise
    except (VaultError, OSError) as error:
        print(f"Not restored: {error}. Your present data was not changed.")
        return 1
    crm.log.forget_seal()
    again = EduCRM(crm.settings)
    erased = erase_again(again, crm.settings.data_dir / "keys" / ERASED, Path(args.file).parent / ERASED)
    again.close()
    print("Restored. The earlier database was kept beside it.")
    if erased:
        print(f"{erased} student{'s' if erased > 1 else ''} erased since this backup {'were' if erased > 1 else 'was'} erased again.")
    return 0


def _check_log(crm, args) -> int:
    result = crm.log.verify()
    print(f"{result['checked']:,} entries checked. " + ("No entry was changed or removed." if result["ok"] else f"Problem: {result['why']}."))
    return 0 if result["ok"] else 1


def _break_in(crm, args) -> int:
    from .breakin import run_all
    try:
        results = run_all(crm)
    except (OSError, RuntimeError) as error:
        print(f"Start EduCRM first, then run this in a second window. ({error})")
        return 1
    for r in results:
        print(f"  {'held  ' if r['held'] else 'BROKEN'}  {r['title']:<42} {r['answer']}")
    held = sum(r["held"] for r in results)
    print(f"\n{held} of {len(results)} attacks were stopped.")
    return 0 if held == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
