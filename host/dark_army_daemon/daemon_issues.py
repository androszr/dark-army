"""Agent bug reports and the GitHub issue behind them (`docs/agent-issues.md`).

`BobDaemon` inherits `IssueVerbsMixin`. Three doors, one gate:

* `_handle_board_issue_request` — an agent's `dark_army_report_issue` call.
  It files one **Prep card** titled `Bug: …` (the card is always the first
  step), composes the body in the fixed format with Dark Army's own
  "Found by" and "Cost", takes secrets out, and never awaits GitHub.
* `_handle_board_papercut_request` — an agent's `dark_army_report_papercut`
  call: friction in a skill, brief, hook or tool. One Prep card per subject
  (`Papercut: …`), or a note on the open one; capped, never interrupting
  (`docs/agent-issues.md`, *Papercuts*).
* `open_issue` — the person's press (`board_open_issue`), or the agent route
  where the project switch is on, the request carried the channel's own
  secret and the repository is private.

`gh` is only ever run through `_run_gh` (the test seam), one issue task at a
time machine-wide. Everything that reaches its argv is built by
`issue_report`'s checked builders.
"""
import asyncio
import base64
import datetime
import hmac
import logging
import os
import re
import shutil
import subprocess
import tempfile

from . import analytics
from . import analytics_review
from . import card_source
from . import devices
from . import dispatch
from . import enrollment
from . import issue_report
from . import merges
from . import papercut
from . import paths
from . import relay
from . import run_figures as run_figures_mod
from . import work_record
from . import worktrees
from .paths import ISSUE_DRAFTS_DIR
from .subprocess_env import clean_env

logger = logging.getLogger("dark-army.issues")

NOT_ATTRIBUTED_REFUSAL = "Dark Army could not tell which session asked"
BUSY_REFUSAL = ("Dark Army is already opening another GitHub issue — try "
                "again in a moment")
NO_GH_NOTE = "GitHub's command-line tool is not installed on this Mac"
NO_AUTH_NOTE = "not signed in to GitHub on this Mac"
NO_REPO_NOTE = "this project has no GitHub repository with issues"
PUBLIC_NOTE = "public repository — waiting for you to open it"
PRIVATE_VISIBILITIES = ("PRIVATE", "INTERNAL")
GIT_TIMEOUT_SECONDS = 5
#: The `card_messages` author word for Dark Army's own notes (a stored token
#: on the closed list in `CLAUDE.md`, never drawn).
_AUTHOR = "bob"


def _first_sentence(text: str, limit: int = 400) -> str:
    text = " ".join(str(text or "").split())
    for i, ch in enumerate(text):
        if ch in ".!?" and (i + 1 == len(text) or text[i + 1] == " "):
            return text[:i + 1][:limit]
    return text[:limit]


# --- secrets kept on disk, for redaction only -------------------------------
# Read fresh for each report, on an executor. Never cached, never logged.

def _key_bytes(text: str) -> bytes:
    """The 32 bytes `text` spells in base64 (either alphabet, padded or not)
    or in hex, or `b""`."""
    bare = text.rstrip("=")
    if re.fullmatch(r"[0-9A-Fa-f]{64}", bare):
        return bytes.fromhex(bare)
    if re.fullmatch(r"[A-Za-z0-9+/_-]{43}", bare):
        return base64.urlsafe_b64decode(
            bare.replace("+", "-").replace("/", "_") + "=")
    return b""


def _key_forms(key) -> list:
    """Every spelling a stored key is pasted in: the text it is stored as, then
    base64 with either alphabet, with JSON's `\\/`, and hex in either case.
    Unpadded base64 also takes out a padded paste, leaving its `=`. Text that
    does not spell 32 bytes has its own spelling only."""
    if not key:
        return []
    text = [key] if isinstance(key, str) else []
    raw = _key_bytes(key) if text else key
    if not raw:
        return text
    plain = base64.b64encode(raw).decode("ascii").rstrip("=")
    return list(dict.fromkeys(text + [
        plain, plain.replace("+", "-").replace("/", "_"),
        plain.replace("/", "\\/"), raw.hex(), raw.hex().upper()]))


def _enrolment_keys() -> list:
    return [form for root in enrollment.enrolled_roots()
            for key in enrollment.keys_at(root) for form in _key_forms(key)]


def _relay_keys() -> list:
    found = [relay.get_push_secret()]
    for device_id in list(relay.load().get("channels") or {}):
        found += [relay.channel_key(device_id), relay.push_token(device_id),
                  relay.activity_token(device_id),
                  relay.pass_for_device(device_id)]
    return [form for key in found for form in _key_forms(key)]


def _device_keys() -> list:
    return [form for entry in devices.paired()
            for form in _key_forms(devices.home_key(entry.get("id")))]


def _analytics_keys() -> list:
    """The personal key, which reads data back; the project key is public."""
    key = analytics.read_config(paths.ANALYTICS_PATH).get("personal_api_key")
    return [key] if isinstance(key, str) else []


_STORED_SECRETS = (
    ("enrolment", _enrolment_keys),
    ("relay", _relay_keys),
    ("devices", _device_keys),
    ("analytics", _analytics_keys),
)


def _stored_secrets() -> list:
    """Every reader's secrets. One that fails is skipped: a report is never
    stopped, and only the source and the error's class are logged."""
    found = []
    for word, reader in _STORED_SECRETS:
        try:
            found += reader()
        except Exception as exc:  # noqa: BLE001 - redaction is best effort
            logger.debug("issue redaction: %s unreadable (%s)",
                         word, type(exc).__name__)
    return found


class IssueVerbsMixin:
    # --- the agent's door ---------------------------------------------------

    def _issue_known_secrets(self) -> list:
        api = getattr(self, "_api", None)
        found = [form for name in ("token", "session_token")
                 for form in _key_forms(str(getattr(api, name, "") or ""))]
        for entry in list((getattr(self, "_channels", None) or {}).values()):
            if isinstance(entry, dict):
                found.append(entry.get("secret"))
        return [str(s) for s in found if s]

    async def _issue_secrets(self) -> list:
        """The tokens in memory (read on the loop, which owns them) plus the
        keys on disk (read on the executor)."""
        held = self._issue_known_secrets()
        stored = await asyncio.get_running_loop().run_in_executor(
            None, _stored_secrets)
        return list(dict.fromkeys(held + stored))

    @staticmethod
    def _short_commit(root: str) -> str:
        try:
            # The one git argv in `merges` that names a commit; every git call
            # in the daemon is built there (`test_merge_card`).
            out = subprocess.run(
                merges.argv_tip(root, "HEAD"),
                capture_output=True, text=True, timeout=GIT_TIMEOUT_SECONDS,
                env=work_record.git_env())
            word = out.stdout.strip()
            return (word[:7] if out.returncode == 0 and merges.is_sha(word)
                    else "unknown")
        except (OSError, subprocess.SubprocessError):
            return "unknown"

    async def _issue_run_key(self, session_id: str) -> tuple:
        """`(bound_card_or_None, from_card, from_run_at, from_session)`.
        The run is the session's open bound card and its `dispatched_at`;
        with no such card, the session itself."""
        cards = await self._board_call("by_session", session_id) or []
        open_cards = self._narrow_batch_open(
            [c for c in cards if c.get("column_name") != "done"])
        if len(open_cards) == 1:
            card = open_cards[0]
            return (card, str(card["id"]), str(card.get("dispatched_at") or ""),
                    session_id)
        return None, "", "", session_id

    async def _issue_cost_block(self, bound) -> str:
        if not bound:
            return "Not measured: this run has no card."
        parts = await self._board_call("run_figures") or {}
        mine = parts.get(str(bound.get("id") or ""))
        if not isinstance(mine, dict):
            return "Not measured yet."
        figures = run_figures_mod.compose(
            cost=mine.get("cost") or {}, seconds=mine.get("seconds"),
            ticking=bool(mine.get("ticking")), ctx=None,
            attempts=int(mine.get("attempts") or 0))
        bits = []
        if figures.get("cost_usd") is not None:
            bits.append("$%.2f so far" % figures["cost_usd"])
        if figures.get("active_seconds") is not None:
            bits.append("%d min working" % (figures["active_seconds"] // 60))
        bits.append("%d attempt%s" % (figures["attempts"],
                                      "" if figures["attempts"] == 1 else "s"))
        return "This run: " + ", ".join(bits) + "."

    async def _handle_board_issue_request(self, msg: dict) -> dict:
        """`dark_army_report_issue`. See `docs/agent-issues.md`."""
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        if not session_id:
            return {"ok": False, "detail": NOT_ATTRIBUTED_REFUSAL}
        if self._board is None:
            return {"ok": False, "detail": "the board is not open"}
        fields = issue_report.clean_fields(msg)
        if fields["refusal"]:
            return {"ok": False, "detail": fields["refusal"]}
        lock = self.__dict__.setdefault("_issue_file_lock", asyncio.Lock())
        async with lock:
            return await self._file_issue_report(msg, fields, port, session_id)

    async def _file_issue_report(self, msg, fields, port, session_id) -> dict:
        loop = asyncio.get_running_loop()
        bound, from_card, from_run_at, from_session = \
            await self._issue_run_key(session_id)
        used = await self._board_call(
            "issues_from_run", from_card, from_run_at,
            "" if from_card else session_id)
        if (used or 0) >= issue_report.MAX_ISSUES_PER_RUN:
            return {"ok": False, "detail": issue_report.ISSUE_CAP_REFUSAL}

        own_cwd, own_project = self._session_place(session_id)
        if not own_cwd:
            own_cwd = str((self._channels.get(port) or {}).get("cwd") or "")
        known = await loop.run_in_executor(None, self._known_project_roots)
        root = dispatch.normalise_root(
            worktrees.checkout_root(dispatch.normalise_root(own_cwd))) \
            if own_cwd else ""
        if root not in known:
            root = ""
        if not root:
            return {"ok": False, "detail": (
                "Dark Army could not tell which project this session is in")}
        labels = await loop.run_in_executor(None, self._board_projects)
        project = {p["root"]: p["name"] for p in labels
                   if p.get("root")}.get(root, own_project or os.path.basename(root))

        home = str(os.path.expanduser("~"))
        secrets_known = await self._issue_secrets()
        removed = 0
        clean = dict(fields)
        for key in issue_report.FIELD_LIMITS:
            clean[key], n = issue_report.redact(
                fields[key], root=root, home=home, known_secrets=secrets_known)
            removed += n
        # Redaction can lengthen a title ("[secret removed]"); re-clamp so the
        # `Bug: ` title always passes `argv_issue_create`'s length check.
        clean["title"] = " ".join(clean["title"].split())[
            :issue_report.FIELD_LIMITS["title"]]
        title = issue_report.TITLE_PREFIX + clean["title"]

        # A repeat sighting adds a line to the card already there.
        cards = await self._board_call("cards") or []
        filed = await self._board_call("issue_card_ids") or set()
        for card in cards:
            # A Done card is nobody's watch: a regression of a fixed bug
            # files a new card instead of a note on one that is closed.
            if card.get("column_name") == "done":
                continue
            if (dispatch.normalise_root(str(card.get("root") or "")) != root
                    or not (card.get("id") in filed
                            or str(card.get("title") or "").startswith(
                                issue_report.TITLE_PREFIX))):
                continue
            if issue_report.similar(card.get("title"), title):
                who = (bound or {}).get("title") or "a run with no card"
                day = datetime.date.today().isoformat()
                await self._board_call(
                    "add_message", card["id"], _AUTHOR,
                    "Seen again: %s on %s" % (str(who)[:120], day), "note")
                await self._publish_board()
                return {"ok": True, "duplicate": True,
                        "detail": "already on the board as %s"
                                  % card.get("title")}

        commit = await loop.run_in_executor(None, self._short_commit, root)
        found_block, n1 = issue_report.redact(
            "- Project: %s\n- Card: %s\n- Commit: %s\n- Found by: %s" % (
                project, (bound or {}).get("title") or "none", commit,
                clean["found_by"]),
            root=root, home=home, known_secrets=secrets_known)
        cost_block = await self._issue_cost_block(bound)
        removed += n1
        body = issue_report.compose_body(clean, found_block, cost_block, removed)

        held = self._channels.get(port) or {}
        secret_ok = bool(held.get("secret") and hmac.compare_digest(
            str(msg.get("secret") or ""), str(held["secret"])))
        provider = self._session_provider(session_id) or ""
        reply = await self._handle_board_card_request({
            "port": port, "secret": msg.get("secret"), "pid": msg.get("pid"),
            "title": title,
            "summary": _first_sentence(clean["what_happened"]),
            "notes": body, "stages": ["bc-planner"],
            "tool": provider if provider in ("claude", "codex") else ""})
        if not reply.get("ok"):
            return reply
        card_id = str(reply.get("card_id") or "")
        await self._board_call(
            "create_issue_row", card_id, clean["severity"],
            issue_report.labels_for(clean["severity"], clean["reproducible"]),
            from_card, from_run_at, session_id)
        await self._board_call(
            "add_message", card_id, _AUTHOR,
            "Bug report filed by %s; %d thing%s removed before filing" % (
                clean["found_by"], removed, " was" if removed == 1 else "s were"),
            "note")
        await self._publish_board()
        auto = root in getattr(self, "agent_issue_roots", frozenset()) and secret_ok
        started = False
        if auto:
            started, _why = await self._start_issue(card_id, "agent", True)
        words = ("Dark Army will try to open it on GitHub" if started
                 else "it waits on the board for the person to open it on GitHub")
        return {"ok": True, "card_id": card_id, "title": title,
                "detail": "filed as “%s”; %s" % (title, words)}

    # --- the papercut door ---------------------------------------------------

    @staticmethod
    def _papercut_mirror_target(root: str, kind: str, subject: str,
                                known) -> tuple:
        """`(own_root, mirror_key)` when the subject is something Dark Army's
        pack ships and a copy belongs on Dark Army's own board, else
        `("", "")`. BLOCKING (file reads, a glob): executor only, never under
        the board write lock. A failure here never costs the project's card."""
        try:
            from .daemon_board import _find_own_checkout
            own = dispatch.normalise_root(str(_find_own_checkout() or ""))
            if not own or own == root or own not in known:
                return "", ""
            from dark_army_menubar import pack_install, pack_ledger, pack_render
            entry = pack_ledger.entry(root)
            if entry is None:
                return "", ""
            source = pack_install.pack_root()
            if source is None:
                return "", ""
            key = papercut.mirror_key(
                kind, subject, pack_render.shipped_manifest(source),
                str(entry.get("prefix") or ""))
            return (own, key) if key else ("", "")
        except Exception:
            logger.debug("papercut mirror lookup failed", exc_info=True)
            return "", ""

    async def _papercut_leg(self, *, root, project_label, reported_from, key,
                            clean, card_title, removed, who, day, session_id,
                            mirrored, ledger, author) -> dict:
        """One root's file-or-fold. Called with `_board_write_lock` ALREADY
        held (an `asyncio.Lock` is not re-entrant); never touches the session
        ledger's per-session count. `card_title` arrives already redacted. Returns `{"status": "filed" | "folded" |
        "note_capped" | "day_capped" | "failed", "card_id", "title",
        "detail"}`."""
        cards = await self._board_call("cards") or []
        mine = [c for c in cards
                if c.get("filed_by") == card_source.FILED_BY_PAPERCUT
                and dispatch.normalise_root(str(c.get("root") or "")) == root]
        for card in mine:
            if (card.get("finding_key") == key
                    and card.get("column_name") != "done"):
                cid = str(card["id"])
                title = str(card.get("title") or "")
                if ledger.notes_today(cid, day) >= \
                        papercut.MAX_NOTES_PER_CARD_PER_DAY:
                    return {"status": "note_capped", "card_id": cid,
                            "title": title, "detail": (
                                "already on the board as «%s»; it has enough "
                                "notes today" % title)}
                await self._board_call(
                    "add_message", cid, _AUTHOR,
                    papercut.fold_note(clean, who, day), "note")
                ledger.spend_note(cid, day)
                return {"status": "folded", "card_id": cid, "title": title,
                        "detail": "added to «%s»" % title}
        today = sum(
            1 for c in mine
            if analytics_review.local_day(
                float(c.get("created_at") or 0)) == day)
        if today >= papercut.MAX_CARDS_PER_PROJECT_PER_DAY:
            return {"status": "day_capped", "card_id": "", "title": "",
                    "detail": papercut.DAY_CAP_REFUSAL}
        provider = self._session_provider(session_id) or ""
        title = papercut.compose_title(clean)
        card, detail = await self.create_card({
            "title": title,
            "summary": papercut.first_sentence(clean["happened"]),
            "prompt": papercut.compose_notes(clean, reported_from, card_title,
                                             removed, mirrored=mirrored),
            "project": project_label,
            "root": root,
            "column_name": "prep",
            "author": author,
            "filed_by": card_source.FILED_BY_PAPERCUT,
            "finding_key": key,
            "tool": provider if provider in ("claude", "codex") else "",
        })
        if card is None:
            return {"status": "failed", "card_id": "", "title": "",
                    "detail": detail}
        return {"status": "filed", "card_id": card.get("id"), "title": title,
                "detail": "filed as «%s» in Prep" % title}

    async def _handle_board_papercut_request(self, msg: dict) -> dict:
        """`dark_army_report_papercut`. See `docs/agent-issues.md`. Files a
        Prep card or adds a note; interrupts nobody and starts nothing."""
        port = int(msg.get("port") or 0)
        session_id = (await self._board_request_session_fresh(port) or "") if port else ""
        fields = papercut.clean_fields(msg)
        kind = fields["subject_kind"] if fields["subject_kind"] in \
            papercut.SUBJECT_KINDS else ""

        def done(status: str, reply: dict, mirror: str = "") -> dict:
            detail = {"status": status}
            if kind:
                detail["kind"] = kind
            if mirror:
                detail["mirror"] = mirror
            self._log_event("papercut_report", detail=detail)
            return reply

        if not session_id:
            return done("refused", {"ok": False,
                                    "detail": NOT_ATTRIBUTED_REFUSAL})
        if self._board is None:
            return done("refused", {"ok": False,
                                    "detail": "the board is not open"})
        refusal, chore = self._maintenance_card_rung(session_id, {})
        if refusal or chore:
            return done("refused", {"ok": False,
                                    "detail": papercut.MAINTENANCE_REFUSAL})
        if fields["refusal"]:
            return done("refused", {"ok": False, "detail": fields["refusal"]})
        ledger = self.__dict__.setdefault("_papercut_ledger", papercut.Ledger())
        if ledger.session_used(session_id) >= papercut.MAX_PER_SESSION:
            return done("capped", {"ok": False,
                                   "detail": papercut.SESSION_CAP_REFUSAL})

        loop = asyncio.get_running_loop()
        own_cwd, own_project = self._session_place(session_id)
        if not own_cwd:
            own_cwd = str((self._channels.get(port) or {}).get("cwd") or "")
        known = await loop.run_in_executor(None, self._known_project_roots)
        root = dispatch.normalise_root(
            worktrees.checkout_root(dispatch.normalise_root(own_cwd))) \
            if own_cwd else ""
        if root not in known:
            root = ""
        if not root:
            return done("refused", {"ok": False,
                                    "detail": papercut.NO_PROJECT_REFUSAL})
        labels = await loop.run_in_executor(None, self._board_projects)
        project = {p["root"]: p["name"] for p in labels
                   if p.get("root")}.get(root, own_project or os.path.basename(root))

        home = str(os.path.expanduser("~"))
        secrets_known = await self._issue_secrets()
        removed = 0
        clean = dict(fields)
        for key in papercut.FIELD_LIMITS:
            clean[key], n = issue_report.redact(
                fields[key], root=root, home=home, known_secrets=secrets_known)
            removed += n
        subject, n_subject = issue_report.redact(
            fields["subject"], root=root, home=home,
            known_secrets=secrets_known)
        if n_subject or subject != fields["subject"]:
            return done("refused", {"ok": False, "detail": (
                "the subject looks like a secret or a private path; name the "
                "skill, brief, hook or tool plainly, e.g. buildidea")})
        key = papercut.subject_key(fields["subject_kind"], subject)
        day = analytics_review.local_day()
        who = "a session in %s" % project

        # Dark Army ships this? The blocking lookup runs here, before the lock.
        own_root, mkey = await loop.run_in_executor(
            None, self._papercut_mirror_target, root, fields["subject_kind"],
            subject, known)
        mirror_clean, mirror_removed, mirror_label = clean, 0, ""
        if mkey:
            mirror_clean = dict(clean)
            for field in papercut.FIELD_LIMITS:
                mirror_clean[field], n = issue_report.redact(
                    clean[field], root=own_root, home=home,
                    known_secrets=secrets_known)
                mirror_removed += n
            mirror_clean["subject"] = mkey.split(":", 2)[2]
            mirror_clean["subject_kind"] = mkey.split(":", 2)[1]
            mirror_removed += removed
            mirror_label = ({p["root"]: p["name"] for p in labels
                             if p.get("root")}.get(own_root)
                            or os.path.basename(own_root))

        async with self._board_write_lock:
            if ledger.session_used(session_id) >= papercut.MAX_PER_SESSION:
                return done("capped", {"ok": False,
                                       "detail": papercut.SESSION_CAP_REFUSAL})
            bound = await self._board_call("by_session", session_id) or []
            open_bound = [c for c in bound if c.get("column_name") != "done"]
            card_title = (str(open_bound[0].get("title") or "")
                          if len(open_bound) == 1 else "")
            title_home, n_home = issue_report.redact(
                card_title, root=root, home=home, known_secrets=secrets_known)
            removed += n_home
            leg = await self._papercut_leg(
                root=root, project_label=project, reported_from=project,
                key=key, clean=clean, card_title=title_home, removed=removed,
                who=who, day=day, session_id=session_id, mirrored=False,
                ledger=ledger, author=session_id)
            mleg = None
            if mkey:
                try:
                    title_own, n = issue_report.redact(
                        title_home, root=own_root, home=home,
                        known_secrets=secrets_known)
                    mleg = await self._papercut_leg(
                        root=own_root, project_label=mirror_label,
                        reported_from=project, key=mkey, clean=mirror_clean,
                        card_title=title_own,
                        removed=mirror_removed + n_home + n,
                        who=who, day=day, session_id=session_id,
                        mirrored=True, ledger=ledger,
                        author=_AUTHOR)
                except Exception:
                    logger.warning("papercut mirror leg failed",
                                   exc_info=True)
                    mleg = {"status": "failed", "detail": ""}
            status = leg["status"]
            mstatus = mleg["status"] if mleg else ""
            mirror = ("none" if mleg is None else
                      mstatus if mstatus in ("filed", "folded") else
                      "failed" if mstatus == "failed" else "capped")
            if (status in ("filed", "folded", "note_capped")
                    or mstatus in ("filed", "folded")):
                ledger.spend_session(session_id)
            if status in ("filed", "folded") or mstatus in ("filed", "folded"):
                await self._publish_board()
            detail = str(leg["detail"])
            if mirror == "filed":
                detail += papercut.MIRROR_FILED_WORDS
            elif mirror == "folded":
                detail += papercut.MIRROR_FOLDED_WORDS
            if status == "filed":
                reply = {"ok": True, "card_id": leg["card_id"],
                         "title": leg["title"], "detail": detail}
            elif status == "folded":
                reply = {"ok": True, "card_id": leg["card_id"],
                         "detail": detail}
            elif status == "note_capped":
                reply = {"ok": True, "detail": detail}
            else:
                reply = {"ok": False, "detail": detail}
            return done({"filed": "filed", "folded": "folded",
                         "note_capped": "capped", "day_capped": "capped"
                         }.get(status, "refused"), reply, mirror)

    # --- opening on GitHub ---------------------------------------------------

    def _gh_binary(self) -> str:
        for path in issue_report.GH_CANDIDATES:
            if os.path.isfile(path) and os.access(path, os.X_OK):
                return path
        found = shutil.which("gh", path=clean_env().get("PATH", ""))
        return found if found and os.path.isabs(found) else ""

    async def _run_gh(self, argv, cwd: str) -> tuple:
        """`(exit code, stdout bytes, stderr bytes)`; the one place `gh` runs.
        A timeout kills it and reads as exit 124."""
        proc = await asyncio.create_subprocess_exec(
            *argv, cwd=cwd, env=issue_report.gh_env(clean_env()),
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(
                proc.communicate(), issue_report.GH_TIMEOUT_SECONDS)
        except asyncio.TimeoutError:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()
            return 124, b"", b"gh timed out"
        return int(proc.returncode or 0), out, err

    async def open_issue(self, card_id: str, by: str = "person") -> tuple:
        """The person's press: `(ok, detail)`. Claims the card's row and starts
        the task; the answer comes at once, the result on the card."""
        return await self._start_issue(str(card_id or ""), by, False)

    async def _start_issue(self, card_id: str, by: str, secret_ok: bool) -> tuple:
        if self._board is None:
            return False, "the board is not open"
        if self.__dict__.get("_issue_inflight"):
            return False, BUSY_REFUSAL
        # Taken before the first await: two presses must not both pass.
        self._issue_inflight = True
        try:
            row = await self._board_call("issue_row", card_id)
            if not row:
                self._issue_inflight = False
                return False, "that card is not a bug report"
            claimed = await self._board_call("claim_issue", card_id)
        except BaseException:
            self._issue_inflight = False
            raise
        if not claimed:
            self._issue_inflight = False
            return False, "this report is already being opened or is open"
        task = asyncio.ensure_future(
            self._open_issue_task(card_id, by, secret_ok))
        tasks = self.__dict__.setdefault("_issue_tasks", set())
        tasks.add(task)
        task.add_done_callback(tasks.discard)
        await self._publish_board()
        return True, "opening"

    async def _cancel_issue_tasks(self) -> None:
        for task in list(self.__dict__.get("_issue_tasks") or ()):
            try:
                await self._cancel_and_wait(task)
            except Exception:
                logger.debug("issue task ended badly at shutdown", exc_info=True)

    async def _record_issue(self, card_id, state, url="", number="", note=""):
        await self._board_call("record_issue", card_id, state, url, number, note)

    async def _open_issue_task(self, card_id: str, by: str, secret_ok: bool):
        body_path = ""
        try:
            body_path = await self._open_issue_steps(card_id, by, secret_ok)
        except asyncio.CancelledError:
            raise
        except ValueError as exc:
            await self._record_issue(card_id, "failed", note=str(exc)[:200])
        except Exception:  # noqa: BLE001 - the press must end on the card
            logger.warning("opening an issue failed", exc_info=True)
            await self._record_issue(
                card_id, "failed", note="something went wrong inside Dark Army")
        finally:
            self._issue_inflight = False
            if body_path:
                loop = asyncio.get_running_loop()
                await loop.run_in_executor(None, self._drop_draft, body_path)
            try:
                await self._publish_board()
            except Exception:
                logger.debug("board not published after an issue", exc_info=True)

    @staticmethod
    def _drop_draft(path: str) -> None:
        try:
            os.unlink(path)
        except OSError:
            pass

    @staticmethod
    def _sweep_issue_drafts() -> int:
        """Delete drafts a hard kill left in the drafts folder; at daemon
        start, before any press can write one. Returns how many went."""
        gone = 0
        try:
            names = os.listdir(ISSUE_DRAFTS_DIR)
        except OSError:
            return 0
        for name in names:
            if name.startswith("issue-"):
                try:
                    os.unlink(os.path.join(ISSUE_DRAFTS_DIR, name))
                    gone += 1
                except OSError:
                    pass
        return gone

    @staticmethod
    def _write_draft(text: str) -> str:
        ISSUE_DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(ISSUE_DRAFTS_DIR, 0o700)
        fd, path = tempfile.mkstemp(prefix="issue-", suffix=".md",
                                    dir=str(ISSUE_DRAFTS_DIR))
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
        os.chmod(path, 0o600)
        return path

    async def _open_issue_steps(self, card_id: str, by: str,
                                secret_ok: bool) -> str:
        """Steps 2–10 of a press. Returns the body file's path (the caller
        deletes it in its `finally`), or `""`."""
        loop = asyncio.get_running_loop()
        card = await self._board_call("get", card_id)
        if not card:
            await self._record_issue(card_id, "failed", note="the card is gone")
            return ""
        root = dispatch.normalise_root(str(card.get("root") or ""))
        enrolled = await loop.run_in_executor(
            None, enrollment.root_enrolled, root) if root else ""
        if not enrolled:
            await self._record_issue(
                card_id, "failed", note="this project is not enrolled")
            return ""
        cwd = os.path.realpath(root)
        gh = self._gh_binary()
        if not gh:
            await self._record_issue(card_id, "failed", note=NO_GH_NOTE)
            return ""
        rc, _out, _err = await self._run_gh(issue_report.argv_auth_status(gh), cwd)
        if rc != 0:
            await self._record_issue(card_id, "failed", note=NO_AUTH_NOTE)
            return ""
        rc, out, _err = await self._run_gh(issue_report.argv_repo_view(gh), cwd)
        repo = issue_report.parse_repo(out) if rc == 0 else None
        if repo is None or not repo["issues_enabled"]:
            await self._record_issue(card_id, "failed", note=NO_REPO_NOTE)
            return ""
        if by == "agent" and not (
                repo["visibility"] in PRIVATE_VISIBILITIES
                and root in getattr(self, "agent_issue_roots", frozenset())
                and secret_ok):
            await self._record_issue(card_id, "held", note=PUBLIC_NOTE)
            return ""
        title = str(card.get("title") or "")
        words = " ".join(issue_report.normalise_title(title))
        if words:
            rc, out, _err = await self._run_gh(
                issue_report.argv_issue_search(gh, words), cwd)
            if rc == 0:
                for found in issue_report.parse_issue_list(out):
                    if (issue_report.similar(found["title"], title)
                            and issue_report.parse_created_url(
                                found["url"], repo["url"])):
                        await self._record_issue(
                            card_id, "duplicate", found["url"], found["number"])
                        await self._board_call(
                            "add_message", card_id, _AUTHOR,
                            "Already open on GitHub as #%d" % found["number"],
                            "note")
                        return ""
        row = await self._board_call("issue_row", card_id) or {}
        wanted = [x for x in str(row.get("labels") or "").split(",") if x]
        rc, out, _err = await self._run_gh(issue_report.argv_label_list(gh), cwd)
        have = set()
        if rc == 0:
            have = {str(x.get("name") or "") for x in
                    (issue_report._load(out) or []) if isinstance(x, dict)}
        for name in wanted:
            if name not in have:
                await self._run_gh(issue_report.argv_label_create(gh, name), cwd)
        secrets_known = await self._issue_secrets()
        text, _n = issue_report.redact(
            str(card.get("prompt") or ""), root=root,
            home=str(os.path.expanduser("~")),
            known_secrets=secrets_known)
        body_path = await loop.run_in_executor(None, self._write_draft, text)
        try:
            argv = issue_report.argv_issue_create(gh, title, body_path, wanted)
            rc, out, err = await self._run_gh(argv, cwd)
        finally:
            # Here, not only in the task's `finally`: a raise above must not
            # leave the draft behind.
            await loop.run_in_executor(None, self._drop_draft, body_path)
        created = issue_report.parse_created_url(out, repo["url"]) if rc == 0 else None
        if created:
            url, number = created
            await self._record_issue(card_id, "opened", url, number)
            await self._board_call(
                "add_message", card_id, _AUTHOR,
                "Opened as GitHub issue #%d" % number, "note")
        else:
            first = (err.decode("utf-8", "replace").strip().splitlines() or [
                "GitHub did not accept the issue"])[0]
            if rc == 0:
                first = "GitHub's answer was not an issue address"
            first, _n = issue_report.redact(
                first, root=root, home=str(os.path.expanduser("~")),
                known_secrets=secrets_known)
            await self._record_issue(card_id, "failed", note=first[:200])
        return ""
