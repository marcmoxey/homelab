"""Command line entry point: one pass, or a loop for running as a container."""

from __future__ import annotations

import argparse
import logging
import os
import re
import signal
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from . import __version__
from .client import SonarrClient, SonarrError
from .logic import DEFAULT_MATCH_REGEX, decide_files, group_blocked, plan_download
from .notify import Notifier, NtfyNotifier, NullNotifier

log = logging.getLogger("sonarr_autoimport")

TERMINAL_STATUSES = {"completed", "failed", "aborted", "cancelled", "orphaned"}
HEARTBEAT_FILE = Path(os.environ.get("HEARTBEAT_FILE", "/tmp/sonarr-autoimport.heartbeat"))


class ConfigError(Exception):
    pass


@dataclass
class Config:
    sonarr_url: str
    api_key: str
    apply: bool = False
    import_mode: str = "auto"
    allow_partial: bool = False
    match: re.Pattern[str] = field(default_factory=lambda: re.compile(DEFAULT_MATCH_REGEX, re.IGNORECASE))
    command_timeout: float = 120.0


@dataclass
class RunState:
    """Memory across passes in --loop mode, so skips aren't re-announced every 15 minutes."""

    notified: set[str] = field(default_factory=set)
    logged: set[str] = field(default_factory=set)


@dataclass
class RunSummary:
    blocked: int = 0
    eligible: int = 0
    imported_files: int = 0
    skipped: int = 0
    failed: int = 0


def env_bool(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def read_api_key() -> str:
    """SONARR_API_KEY_FILE (a Docker secret or a file) wins over SONARR_API_KEY."""
    key_file = os.environ.get("SONARR_API_KEY_FILE")
    if key_file:
        try:
            return Path(key_file).read_text().strip()
        except OSError as exc:
            raise ConfigError(f"can't read SONARR_API_KEY_FILE: {exc.strerror}") from exc
    return os.environ.get("SONARR_API_KEY", "").strip()


def build_config(args: argparse.Namespace) -> Config:
    url = os.environ.get("SONARR_URL", "").strip()
    key = read_api_key()
    if not url:
        raise ConfigError("SONARR_URL is not set (e.g. http://sonarr:8989)")
    if not key:
        raise ConfigError("SONARR_API_KEY or SONARR_API_KEY_FILE is not set")
    pattern = os.environ.get("MATCH_REGEX", "").strip() or DEFAULT_MATCH_REGEX
    try:
        match = re.compile(pattern, re.IGNORECASE)
    except re.error as exc:
        raise ConfigError(f"MATCH_REGEX is not a valid regex: {exc}") from exc
    return Config(
        sonarr_url=url,
        api_key=key,
        apply=args.apply or env_bool("APPLY"),
        import_mode=args.import_mode or os.environ.get("IMPORT_MODE", "auto"),
        allow_partial=args.allow_partial or env_bool("ALLOW_PARTIAL"),
        match=match,
    )


def build_notifier() -> Notifier:
    url = os.environ.get("NTFY_URL", "").strip()
    if not url:
        return NullNotifier()
    return NtfyNotifier(url, token=os.environ.get("NTFY_TOKEN", "").strip() or None)


def wait_for_command(
    client: SonarrClient,
    command_id: int,
    timeout: float,
    sleep: Callable[[float], None] = time.sleep,
    poll: float = 2.0,
) -> str:
    """Poll a queued Sonarr command until it finishes; return its final status."""
    waited = 0.0
    status = "queued"
    while waited < timeout:
        status = (client.command(command_id) or {}).get("status", "unknown")
        if status in TERMINAL_STATUSES:
            return status
        sleep(poll)
        waited += poll
    return f"still {status} after {int(timeout)}s"


def run_once(
    client: SonarrClient,
    cfg: Config,
    notifier: Notifier,
    state: RunState | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> RunSummary:
    """One pass over the queue. Returns counts; never raises for a single bad download."""
    state = state if state is not None else RunState()
    summary = RunSummary()
    groups = group_blocked(client.queue())
    summary.blocked = len(groups)
    if not groups:
        log.info("queue checked: nothing blocked")
        return summary

    for download_id, records in groups.items():
        plan = plan_download(download_id, records, cfg.match)
        label = f"{plan.series_title} | {plan.title}"

        if plan.eligible:
            try:
                candidates = client.manual_import_candidates(download_id, plan.series_id)
            except SonarrError as exc:
                log.error("SKIP %s: couldn't list files: %s", label, exc)
                summary.failed += 1
                continue
            decide_files(plan, candidates, allow_partial=cfg.allow_partial)

        if not plan.eligible:
            summary.skipped += 1
            # First time: INFO. Same download again on later passes: DEBUG only.
            level = logging.DEBUG if download_id in state.logged else logging.INFO
            state.logged.add(download_id)
            log.log(level, "SKIP %s: %s", label, plan.skip_reason)
            for f in plan.files:
                if not f.importable:
                    log.log(level, "    %s: %s", Path(f.path).name, f.reason)
            if plan.files and download_id not in state.notified:
                # On the allow list, but a file was doubtful: a human should look.
                notifier.send(
                    "Sonarr import needs a look",
                    f"{label}\n{plan.skip_reason}",
                    priority="default",
                    tags="warning",
                )
                state.notified.add(download_id)
            continue

        summary.eligible += 1
        files = [f.payload for f in plan.importable_files if f.payload]
        if plan.outside_files:
            log.info("    ignored %d other file(s) in its folder (not episodes of this download)", plan.outside_files)
        for f in plan.importable_files:
            log.info("    %s -> episode ids %s", Path(f.path).name, f.payload.get("episodeIds") if f.payload else "?")

        if not cfg.apply:
            log.info("DRY RUN would import %d file(s): %s", len(files), label)
            continue

        try:
            cmd = client.manual_import(files, import_mode=cfg.import_mode)
            status = wait_for_command(client, cmd["id"], cfg.command_timeout, sleep=sleep)
        except (SonarrError, KeyError) as exc:
            log.error("FAILED %s: %s", label, exc)
            summary.failed += 1
            notifier.send("Sonarr auto-import failed", f"{label}\n{exc}", priority="high", tags="x")
            continue

        if status == "completed":
            summary.imported_files += len(files)
            log.info("IMPORTED %d file(s): %s", len(files), label)
            notifier.send("Sonarr auto-import", f"Imported {len(files)} file(s)\n{label}", tags="white_check_mark")
        else:
            summary.failed += 1
            log.error("FAILED %s: import command ended as %s", label, status)
            notifier.send("Sonarr auto-import failed", f"{label}\ncommand {status}", priority="high", tags="x")

    log.info(
        "pass done: blocked=%d eligible=%d imported_files=%d skipped=%d failed=%d%s",
        summary.blocked, summary.eligible, summary.imported_files, summary.skipped, summary.failed,
        "" if cfg.apply else " (dry run)",
    )
    return summary


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="sonarr-autoimport",
        description="Import Sonarr downloads stuck on a known-safe import block. Dry run unless --apply.",
    )
    p.add_argument("--apply", action="store_true", help="actually import (default: dry run, or APPLY=true)")
    p.add_argument("--loop", action="store_true", help="keep running, one pass every --interval seconds")
    p.add_argument("--interval", type=int, default=int(os.environ.get("INTERVAL", "900")), help="seconds between passes (default 900)")
    p.add_argument("--import-mode", choices=["auto", "copy", "move"], default=None, help="default auto: follow the download client setting")
    p.add_argument("--allow-partial", action="store_true", help="import the clean files even if others in the download aren't")
    p.add_argument("--log-level", default=os.environ.get("LOG_LEVEL", "INFO"))
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=args.log_level.upper(),
        format="%(asctime)s %(levelname)-7s %(message)s",
        stream=sys.stdout,
    )
    try:
        cfg = build_config(args)
    except ConfigError as exc:
        log.error("config: %s", exc)
        return 2

    client = SonarrClient(cfg.sonarr_url, cfg.api_key)
    notifier = build_notifier()
    try:
        status = client.system_status()
    except SonarrError as exc:
        log.error("can't reach Sonarr: %s", exc)
        return 1
    log.info(
        "connected to Sonarr %s at %s | mode=%s import_mode=%s allow_partial=%s",
        status.get("version", "?"), cfg.sonarr_url, "APPLY" if cfg.apply else "dry-run",
        cfg.import_mode, cfg.allow_partial,
    )

    if not args.loop:
        try:
            summary = run_once(client, cfg, notifier)
        except SonarrError as exc:
            log.error("pass failed: %s", exc)
            return 1
        return 1 if summary.failed else 0

    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    state = RunState()
    while not stop.is_set():
        try:
            run_once(client, cfg, notifier, state=state)
        except SonarrError as exc:
            log.error("pass failed, will retry: %s", exc)
        else:
            HEARTBEAT_FILE.touch()
        stop.wait(args.interval)
    log.info("stopping")
    return 0
