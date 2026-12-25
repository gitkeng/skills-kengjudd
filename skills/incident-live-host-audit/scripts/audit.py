#!/usr/bin/env python3
"""Keep one audit workspace: intake, recorded answers, stops, visits, and the next step.

  audit.py init --workspace DIR --language th|en --not-synced yes|no|unknown --encrypted yes|no|unknown
                --stated-by NAME --host LABEL (--brief DIR | --no-brief --case-id ID) [--retest-of DIR]
                [--trial --group TEXT --declared-by NAME]
  audit.py init --trial --block --workspace DIR            (the answer to the sheet on standard input)
  audit.py questions --workspace DIR                       (the open intake questions as one form)
  audit.py set --workspace DIR KEY VALUE... --by NAME [--recommended]
  audit.py set --workspace DIR --answers                   (many at once: a JSON list on standard input, entries
                  {"key": KEY, "value": VALUE, "by": NAME} and {"person": ROLE, "name": NAME, "by": NAME};
                  the whole list is recorded or nothing)
  audit.py set --workspace DIR --person ROLE --name NAME [--relation TEXT] --by NAME
  audit.py set --workspace DIR --brief DIR --by NAME       (a new brief revision)
  audit.py set --workspace DIR --approve-items [HASH --words TEXT --by NAME]
  audit.py record --workspace DIR KIND [--package ID] [--bundle ID] [--step ID] [--question ID]
                  [--answer WORD] [--about WORD] [--text TEXT] [--file-systems PATH...] --by NAME
  audit.py status [--workspace DIR]                        (without DIR: the audits of this machine)
  audit.py stop --workspace DIR --cause WORD --what TEXT [--package ID] [--sign-at TIME] --by NAME
  audit.py stop --workspace DIR --close ID --reason WORD --why TEXT --decided-by NAME --by NAME
  audit.py continue --workspace DIR STOP-ID --told NAME --told-at TIME --heard first-hand|relayed --by NAME
  audit.py continue --workspace DIR STOP-ID --block        (the answer to the sheet on standard input)
  audit.py limit --workspace DIR --pending | --ceiling packages|written|fixes | --block
  audit.py handover --workspace DIR --by NAME
  audit.py close-visit --workspace DIR --package ID --moved-off yes|no --kit-removed yes|no
                  --account-rotated yes|no [--moved-off-because TEXT ...]
                  [--not-returned WORD --said-by NAME [--on-host TEXT]] --by NAME

It runs nothing on any host. Exit codes: 0 done, 1 refused, 2 usage or environment error.
"""
from __future__ import annotations

import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

import argparse      # noqa: E402
import json          # noqa: E402
import secrets       # noqa: E402
import shutil        # noqa: E402

import view                                                     # noqa: E402
from lha import brief_in, bundle, core, grammar, intake_keys as keys, sheets     # noqa: E402
from lha.catalogue import LANGUAGES, Catalogue                  # noqa: E402

INDEX = "audits.tsv"
INDEX_COLUMNS = ("audit_id", "host_label", "workspace", "date")
# host-untrusted is stop condition (d), "the host's tools appear to lie"; the others are (c), live activity.
CAUSES = ("live-attack", "gate-line", "failed-line", "analyst-gate", "host-untrusted")
CLOSE_REASONS = ("not-adversary-activity", "other")
NOT_RETURNED = ("never-started", "run-not-returned", "lost")
CLOSING = ("moved_off", "kit_removed", "account_rotated")
HOST_BUSY = "FAILED: host-busy"
MASKED = ("by", "name", "relation", "value", "words", "text", "what", "why", "told", "told_at", "decided_by", "said_by",
          "on_host", "file_systems", "moved_off_because", "kit_removed_because", "account_rotated_because", "brief")


def usage(ok, text: str) -> None:
    if not ok:
        raise core.Environment(text)


def person_name(value, option: str) -> str:
    usage(value, "%s is needed: the name of the person" % option)
    return keys.clean_text(value, option, 120)


def read_block() -> str:
    text = sys.stdin.read(20001)
    if len(text) > 20000:
        raise core.Refused("the block is too long")
    return text


# ------------------------------------------------------------------- init

def index_rows() -> list:
    path = os.path.join(core.state_dir(), INDEX)
    return core.read_tsv(path) if os.path.lexists(path) else []


def cmd_init(args) -> int:
    usage(args.workspace, "--workspace DIR is needed")
    if args.block:
        usage(args.trial, "--block belongs to init --trial")
        return take_trial(args)
    for option in ("language", "not_synced", "encrypted", "stated_by", "host"):
        usage(getattr(args, option), "--%s is needed" % option.replace("_", "-"))
    say = Catalogue(args.language)
    if not args.brief and not args.no_brief:
        raise core.Refused(say("init.brief-or-not"))
    usage(not (args.brief and args.no_brief), "--brief and --no-brief exclude each other")
    stated_by = person_name(args.stated_by, "--stated-by")
    if args.not_synced == "no":
        raise core.Refused("the folder is said to be synced to a cloud service; choose another place")
    if not brief_in.HOST.fullmatch(args.host):
        raise core.Refused("--host: letters, digits, dot, dash, underscore; at most 63 characters")
    trial = None
    if args.trial:
        usage(args.group and args.declared_by, "--trial needs --group and --declared-by")
        trial = {"group": keys.clean_text(args.group, "--group"), "declared_by": person_name(args.declared_by, "--declared-by"),
                 "confirmed": None}
    prepared = brief_in.prepare(args.brief, args.host) if args.brief else None
    earlier = read_earlier(args.retest_of, args.host) if args.retest_of else None
    case_id = prepared["brief"]["case_id"] if prepared else args.case_id
    usage(case_id, "--no-brief needs --case-id")
    if not brief_in.HOST.fullmatch(case_id):
        raise core.Refused("--case-id: letters, digits, dot, dash, underscore; at most 63 characters")
    if earlier and earlier["case_id"] != case_id:
        raise core.Refused("the earlier audit is of another case")
    number = len(index_rows()) + 1
    audit = {"audit_id": "a-" + secrets.token_hex(4), "host_label": args.host, "case_id": case_id, "created_at": core.now(),
             "language": args.language, "labels": {"case": "c%d" % number, "host": "h%d" % number}, "trial": trial,
             "retest_of": {k: earlier[k] for k in ("audit_id", "workspace", "findings")} if earlier else None, "people": {}, "consents": [], "packages": {}, "visits": [], "stops": {}, "handovers": [],
             "fixes": {}, "limits": [], "plan": {"state": "none", "f0_hash": None, "f1_hash": None}, "briefs": []}
    ws = core.Workspace.create(args.workspace, audit, {"answers": {}})
    try:
        ws.record_answer("language", args.language, stated_by)
        ws.record_answer("workspace-not-synced", args.not_synced, stated_by)
        ws.record_answer("workspace-encrypted", args.encrypted, stated_by)
        record = brief_in.import_brief(ws, prepared, stated_by) if prepared else None
        if earlier:
            keep_earlier(ws, earlier)
        ws.save()
    except BaseException:
        shutil.rmtree(ws.path, ignore_errors=True)       # made a moment ago, by this call alone
        raise
    core.append_state(INDEX, INDEX_COLUMNS, {"audit_id": audit["audit_id"], "host_label": args.host, "workspace": ws.path,
                                             "date": core.now()[:10]})
    ws.log("audit.py", "init", [audit["audit_id"]], 0, stated_by=stated_by)
    print("audit %s of host %s: %s" % (audit["audit_id"], core.escape(args.host), core.escape(ws.path)))
    if record:
        print_brief(record, say)
    else:
        print(say("init.no-brief-loses"))
    if earlier:
        print("tests audit %s again: its plan rows, %d results and %d registered source(s) of criteria are copied; what they rest on is collected anew"
              % (earlier["audit_id"], len(earlier["results"]), len(earlier["sources"])))
    if trial:
        print()
        print(write_trial(ws, say))
    open_now = keys.open_questions(ws)
    print(say("init.questions", n=len(open_now), waiting=len(keys.missing_for(ws, "probe"))))
    return 0


def read_earlier(path: str, host: str) -> dict:
    """What a re-test takes from the audit it repeats: the plan in force, each result word, the sources of the criteria. Nothing is written there."""
    import plan as plans
    from lha import checks
    old = core.Workspace(path)
    try:
        if old.audit["host_label"] != host:
            raise core.Refused("the earlier audit is of another host")
        plan, have = plans.in_force(old), checks.stored(old)
        if not have:
            raise core.Refused("the earlier audit has no results; there is nothing to test again")
        folder = old.at("60_findings")
        numbers = sorted((int(n) for n in (os.listdir(folder) if os.path.isdir(folder) else []) if n.isdigit()), reverse=True)
        sums = old.at("60_findings", str(numbers[0]), "SHA256SUMS") if numbers else ""
        sources = {i: (r, core.read_bytes(old.at(r["file"]), 512 * 1024 * 1024)) for i, r in old.audit.get("offhost", {}).items() if r["kind"] == "criterion-source"}
        if any(core.sha256_bytes(data) != r["sha256"] for r, data in sources.values()):
            raise core.Refused("a source of a criterion in the earlier audit was changed after it was registered")
        return {"audit_id": old.audit["audit_id"], "case_id": old.audit["case_id"], "workspace": old.path, "plan": plan, "sources": sources,
                "findings": core.sha256_bytes(core.read_bytes(sums)) if sums else None,
                "results": {i: {k: r["record"][k] for k in ("result", "as_of")} for i, r in have.items()}}
    finally:
        old.close()


def keep_earlier(ws, earlier: dict) -> None:
    folder = core.make_dir(ws.at("01_plan", "earlier"))
    core.write_file(os.path.join(folder, "plan.json"), core.dump_json(earlier["plan"]), read_only=True)
    core.write_file(ws.at("01_plan", "earlier-results.json"), core.dump_json(earlier["results"]), read_only=True)
    for ident, (row, data) in earlier["sources"].items():
        core.make_dir(os.path.dirname(ws.at(row["file"])))
        core.write_file(ws.at(row["file"]), data, read_only=True)
        ws.audit.setdefault("offhost", {})[ident] = dict(row, from_audit=earlier["audit_id"])
    # The design, the parameters and the threshold of each item are those of the earlier plan until somebody changes them.
    core.write_file(ws.at("01_plan", "draft.json"), core.dump_json({"inputs": earlier["plan"]["inputs"], "hash": None, "at": core.now()}))


def print_brief(record: dict, say) -> None:
    print("brief revision %d: %d items; checked: %s" % (record["revision"], record["items"], record["checked"]))
    print(say("brief.approved", who=record["approval"]["by"], at=record["approval"]["at"]) if record["approval"]
          else say("brief.not-approved"))


def write_trial(ws, say) -> str:
    a = ws.audit
    lines = [say("trial.title", audit=a["audit_id"], host=a["host_label"], case=a["case_id"]), "",
             say("trial.not-production", host=a["host_label"]), say("trial.group", group=a["trial"]["group"]),
             say("trial.declared-by", who=a["trial"]["declared_by"]), "", say("trial.effect"), say("trial.option")]
    return sheets.write_sheet(ws, "", "TRIAL", a["audit_id"], lines, say=say)


def take_trial(args) -> int:
    ws = core.Workspace(args.workspace)
    trial, ident = ws.audit["trial"], ws.audit["audit_id"]
    rc = 1
    try:
        if not trial:
            raise core.Refused("this audit was not created with init --trial")
        taken = sheets.take_block(ws, "TRIAL", ident, read_block())
        trial["confirmed"] = {"at": taken["taken_at"], "sheet_serial": taken["serial"]}
        ws.save()
        rc = 0
    finally:
        ws.log("audit.py", "init --trial --block", [ident], rc)
    print("trial of audit %s confirmed" % ident)
    return 0


# -------------------------------------------------------------------- set

def allowed_text(row, say) -> list:
    """What may be answered, as lines: one line, or one for each value that needs a word of explanation."""
    if row.kind == "choice":
        if keys.value_text(row.key, row.allowed[0]):
            return [""] + ["    %s = %s" % (v, say(keys.value_text(row.key, v))) for v in row.allowed]
        first = " | ".join(row.allowed)
    elif row.kind == "uint":
        first = say("kind.uint", low=row.allowed[0], high=row.allowed[1])
    else:
        first = say("kind." + row.kind)
    return [" | ".join((first,) + tuple(row.words))]


def cmd_questions(ws, args, ids: list) -> None:
    say, group = Catalogue(ws.audit["language"]), None
    open_now, missing = keys.open_questions(ws), keys.missing_for(ws, "probe")
    waiting = {i for i, _k in missing}
    print(say("form.title", n=len(open_now), host=ws.audit["host_label"]))
    if open_now:
        print(say("form.first", n=sum(ident in waiting for _g, ident, _t in open_now)))
        for line in ("how", "words", "mark", "secret", "more"):
            print(say("form." + line))
    for n, (part, ident, text) in enumerate(open_now, 1):
        if part != group:
            group = part
            print("\n== %s" % say("group." + part))
        row = keys.KEYS.get(ident)
        print("\n%2d%s %s%s" % (n, "*" if ident in waiting else " ", "" if row is None or row.recommend else "[!] ", say(text)))
        lines = allowed_text(row, say) if row else [""]
        default = ", ".join("%s %d" % (k, v[0]) for k, v in keys.LOAD_WAIT.items()) if ident == "max-load-wait" else row and (keys.value(ws, ident) if row.key == "work-directory" else row.default)
        print("    (%s)%s%s" % (ident, lines[0] and "  " + lines[0],
                                "" if default is None else "   %s: %s" % (say("form.default"), default)))
        for line in lines[1:]:
            print("    " + line)
    todo = [(i, t) for i, t in missing if t.startswith("need.")]
    if todo:
        print("\n== %s" % say("form.also"))
        for ident, text in todo:
            print("  * %s (%s)" % (say(text), ident))


def cmd_set(ws, args, ids: list) -> None:
    say = Catalogue(ws.audit["language"])
    chosen = [bool(args.key), bool(args.person), bool(args.brief), args.approve_items is not None, args.answers]
    usage(sum(chosen) == 1, "one of these: KEY VALUE, --answers, --person, --brief or --approve-items; "
                            "'audit.py questions' lists the keys that are still open")
    if args.approve_items == "":
        ids.append("items")
        return show_items(ws, say)
    if args.answers:
        return set_answers(ws, say, ids)
    by = person_name(args.by, "--by")
    if args.person:
        done = take_person(ws, args.person, args.name, by, args.relation)
        ids.append(args.person)
        ws.save()
        print("recorded: " + done)
    elif args.brief:
        record = brief_in.import_brief(ws, brief_in.prepare(args.brief, ws.audit["host_label"]), by)
        ids.append("brief r%d" % record["revision"])
        ws.save()
        print_brief(record, say)
        if ws.audit["plan"].get("f0_hash"):
            print(say("brief.amend"))
    elif args.approve_items:
        usage(args.words, "--words: the approval in the user's own words")
        record = brief_in.approve_items(ws, args.approve_items, by, keys.clean_text(args.words, "--words"))
        ids.append("items r%d" % record["revision"])
        ws.save()
        print("item list of revision %d: approval recorded" % record["revision"])
    else:
        done = take_answer(ws, args.key, args.value, by, args.recommended)
        keys.check_relations(ws)
        ids.append(args.key)
        ws.save()
        print("recorded: " + done)


def show_items(ws, say) -> None:
    if not ws.audit["briefs"]:
        raise core.Refused("this audit has no brief")
    record = ws.audit["briefs"][-1]
    brief_in.print_items(ws)
    if record["approval"]:
        print(say("brief.approved", who=record["approval"]["by"], at=record["approval"]["at"]))
    else:
        print(say("brief.ask-approval", hash=record["items_sha256"][:12]))


def take_person(ws, role: str, name: str, by: str, relation=None) -> str:
    """Put a name in force, in memory; returns the line that says so."""
    name = person_name(name, "--name")
    relation = keys.clean_text(relation, "--relation") if relation else None
    ws.audit["people"][role] = {"name": name, "relation": relation, "by": by, "at": core.now()}
    ws.record_answer("person:" + role, name, by, relation=relation)
    return "%s = %s" % (role, core.escape(name))


def take_answer(ws, key: str, values: list, by: str, recommended=False) -> str:
    """Check one intake answer and put it in force, in memory; returns the line that says so."""
    new, row = keys.check(key, values), keys.KEYS[key]
    if recommended and not row.recommend:
        raise core.Refused("%s is never answered on the agent's recommendation; ask for the person's own value" % key)
    if row.owner_only and new != row.default and by != keys.person(ws, "owner").get("name"):
        raise core.Refused("%s is set only on the owner's word: record the owner first and name them as the one who said it" % key)
    if key == "language":
        ws.audit["language"] = new
    ws.record_answer(key, new, by, **({"recommended": True} if recommended else {}))
    if key == "os-family":
        ws.use_os()                                    # what follows in the same call is checked by the rules of that system
    shown = "; ".join(new) or "none" if row.kind == "preload" else new
    return "%s = %s" % (key, core.escape(str(shown)))


def take_heavy_step(ws, step: str, answer: str, by: str, text=None, file_systems=None) -> str:
    """The opt-in to one heavy step, in memory. The block of its package confirms it."""
    if not grammar.is_type("base", step or ""):
        raise core.Refused("the id of one step is needed, without the number of a slice; an answer covers its slices")
    if answer not in keys.YES_NO:
        raise core.Refused("heavy-steps takes yes or no")
    more = {"file_systems": [p if p == "/" else keys.clean_path(p, "a file system") for p in file_systems]} if file_systems else {}
    ws.record_answer("heavy-steps:" + step, answer, by, **dict(more, **({"text": text} if text else {})))
    return "heavy-steps:%s = %s" % (step, answer)


# The fields of an entry of --answers: needed, and allowed beside them.
ANSWER = ({"key", "value", "by"}, {"recommended", "file_systems"})
PERSON = ({"person", "name", "by"}, {"relation"})
MAX_ANSWERS = 256 * 1024


def take_entry(ws, entry) -> tuple:
    """(what it is about, the line that says so) of one entry, checked as a single 'set' would be."""
    if not isinstance(entry, dict):
        raise core.Refused("not an entry with key, value and by")
    needed, allowed = PERSON if "person" in entry else ANSWER
    if not needed <= set(entry) <= needed | allowed:
        raise core.Refused("an entry has %s, and may have %s; it has something else or lacks one"
                           % (", ".join(sorted(needed)), ", ".join(sorted(allowed))))
    texts = {k: v for k, v in entry.items() if k not in ("value", "recommended", "file_systems")}
    if any(not isinstance(v, str) for v in texts.values()):
        raise core.Refused("%s must be text" % ", ".join(sorted(texts)))
    by = person_name(entry["by"], "by")
    if "person" in entry:
        if entry["person"] not in keys.ROLES:
            raise core.Refused("person is one of: %s" % ", ".join(keys.ROLES))
        return "person " + entry["person"], take_person(ws, entry["person"], entry["name"], by, entry.get("relation"))
    key, value = entry["key"], entry["value"]
    values = [str(value)] if isinstance(value, (str, int)) and not isinstance(value, bool) else value
    if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
        raise core.Refused("the value is a text, a whole number or a list of texts; yes and no are texts")
    recommended, systems = entry.get("recommended", False), entry.get("file_systems")
    if not isinstance(recommended, bool):
        raise core.Refused("recommended is true or false")
    if not key.startswith("heavy-steps:"):
        if systems is not None:
            raise core.Refused("file_systems belongs to an entry about a heavy step")
        return key, take_answer(ws, key, values, by, recommended)
    if recommended:
        raise core.Refused("heavy-steps is never answered on the agent's recommendation; ask for the person's own answer")
    if systems is not None and (not isinstance(systems, list) or any(not isinstance(p, str) for p in systems)):
        raise core.Refused("file_systems is a list of paths")
    return key, take_heavy_step(ws, key[len("heavy-steps:"):], values[0] if len(values) == 1 else "", by, file_systems=systems)


def set_answers(ws, say, ids: list) -> None:
    """Record a whole list of answers or nothing: ws is saved only after the last check."""
    data = sys.stdin.buffer.read(MAX_ANSWERS + 1)
    if len(data) > MAX_ANSWERS:
        raise core.Refused("the list of answers is larger than %d bytes" % MAX_ANSWERS)
    entries = core.parse_json(data, "the list of answers")
    if not isinstance(entries, list) or not entries:
        raise core.Refused("--answers takes a JSON list of entries")
    done = {}
    # People first: some answers count only from the recorded owner.
    for n, entry in sorted(enumerate(entries, 1), key=lambda e: not (isinstance(e[1], dict) and "person" in e[1])):
        try:
            ident, line = take_entry(ws, entry)
            if ident in done:
                raise core.Refused("%s stands twice in the list" % ident)
        except (core.Refused, core.Environment) as exc:
            raise core.Refused("entry %d: %s - nothing of the list was recorded" % (n, exc))
        done[ident] = line
    try:
        keys.check_relations(ws)
    except core.Refused as exc:
        raise core.Refused("%s - nothing of the list was recorded" % exc)
    ids += done
    ws.save()
    print("recorded: %d\n  %s" % (len(done), "\n  ".join(done.values())))
    print(say("init.questions", n=len(keys.open_questions(ws)), waiting=len(keys.missing_for(ws, "probe"))))


# ----------------------------------------------------------------- record

def issued_package(ws, ident) -> dict:
    usage(ident, "--package ID is needed")
    if ident not in ws.audit["packages"]:
        raise core.Refused("this workspace issued no package %s" % core.escape(ident[:40]))
    return ws.audit["packages"][ident]


def reported_line(text: str, start: str) -> str:
    """A line the runner printed, as a person reported it: host text, stored escaped and masked."""
    usage(text, "--text: the line as it was reported")
    text = view.cut(core.escape(view.mask(text.strip())[0]), keys.TEXT)
    if not text.startswith(start):
        raise core.Refused("the line does not begin with %s" % start.strip())
    return text


def cmd_record(ws, args, ids: list) -> None:
    say = Catalogue(ws.audit["language"])
    by, kind = person_name(args.by, "--by"), args.kind
    answers = keys.RECORDS[kind].answers
    if answers and args.answer not in answers:
        raise core.Refused("%s takes --answer %s" % (kind, " or ".join(answers)))
    text = more = None
    if args.text and kind not in ("failed-line", "gate-line"):
        text = keys.clean_text(args.text, "--text")
    after = ""
    if kind in ("host-changes", "load-thresholds"):
        newest = keys.newest_bundle(ws)
        ident = args.bundle or newest
        if not newest or ident != newest:
            raise core.Refused("the answer is about the newest received bundle, and this workspace has none of that id")
        usage(args.answer != "yes" or text, "--text: what was changed, when and by whom")
        value, more = args.answer, {"text": text}
        after = "record.thresholds-changed" if value == "changed" else ""
    elif kind == "heavy-steps":
        print("recorded: " + take_heavy_step(ws, args.step, args.answer, by, text, args.file_systems))
        ids.append("heavy-steps:" + args.step)
        return ws.save()
    elif kind == "step-state-of-host":
        ident = args.step
        if not grammar.is_type("base", ident or ""):
            raise core.Refused("--step: the id of one step, without the number of a slice")
        value, more = args.answer, {"text": text}
    elif kind in ("failed-line", "gate-line"):
        ident, package = args.package, issued_package(ws, args.package)
        if kind == "failed-line" and package.get("state") == "received":
            raise core.Refused("a bundle of this package was received; its own record of the line is what counts")
        value = reported_line(args.text, "FAILED:" if kind == "failed-line" else "GATE ")
        if value.startswith("GATE load"):
            raise core.Refused("GATE load is a line to report and never one that differs")
        after = "record.host-busy" if value.startswith(HOST_BUSY) else "record.stop-next"
    elif kind == "workdir":
        issued_package(ws, args.package)
        ident, value = args.package, args.answer
    elif kind == "owner-question":
        if args.about not in keys.OWNER_QUESTIONS:
            raise core.Refused("--about is one of: %s" % ", ".join(keys.OWNER_QUESTIONS))
        usage(text, "--text: where it stands in the bundle - file and line")
        ident, value, more = None, args.about, {"text": text}
        after = "record.owner-question"
    elif kind == "owner-answer":
        ident = args.question
        if ident not in keys.owner_questions_waiting(ws):
            raise core.Refused("no question of that id waits for an answer; waiting: %s"
                               % (", ".join(keys.owner_questions_waiting(ws)) or "none"))
        usage(text, "--text: the owner's answer")
        value = text
    else:                                                   # outside-chain, template-request
        usage(text, "--text: what was seen, or what is needed and on which system")
        ident, value = None, text
        more = {"brief": len(ws.audit["briefs"])} if kind == "outside-chain" else None
        after = "record.outside-chain" if kind == "outside-chain" else ""
    key = "%s:%s" % (kind, ident) if ident else kind
    ws.record_answer(key, value, by, **{k: v for k, v in (more or {}).items() if v is not None})
    if kind == "owner-question":
        key = "Q-%d" % len(ws.intake["answers"][kind])
    ids.append(key)
    ws.save()
    print("recorded: %s" % key)
    if after:
        print(say(after))


# ------------------------------------------------------------- stop, continue

def open_stop(ws, source: str, cause: str, what: str, by: str, package=None, sign_at=None) -> str:
    """Write a stop record and return its id. The scripts that find a trigger call this too.

    what is shown on a sheet and in the hand-over file: a caller passes ids, counts and
    places, and escapes and cuts what a host chose. The caller saves the workspace.
    """
    stops = ws.audit["stops"]
    ident = "S-%d" % (len(stops) + 1)
    record = {"id": ident, "state": "open", "condition": "d" if cause == "host-untrusted" else "c", "cause": cause,
              "what": view.cut(core.escape(what), 1000), "package": package, "sign_at": sign_at or core.now(),
              "source": source, "by": by, "opened_at": core.now(), "continued": None, "closed": None}
    core.write_file(ws.at("09_stops", ident + ".json"), core.dump_json(record), read_only=True, replace=False)
    stops[ident] = record
    return ident


def open_stops(ws) -> list:
    return [s for s, r in ws.audit["stops"].items() if not r.get("closed") and r.get("state") != "closed"]


def stop_record(ws, ident: str) -> dict:
    if ident not in ws.audit["stops"]:
        raise core.Refused("no stop record %s" % core.escape(str(ident)[:20]))
    if ident not in open_stops(ws):
        raise core.Refused("stop record %s is closed" % ident)
    return ws.audit["stops"][ident]


def cmd_stop(ws, args, ids: list) -> None:
    say = Catalogue(ws.audit["language"])
    by = person_name(args.by, "--by")
    if args.close:
        record = stop_record(ws, args.close)
        ids.append(args.close)
        usage(args.reason and args.why, "--close needs --reason %s and --why" % "|".join(CLOSE_REASONS))
        record["closed"] = {"at": core.now(), "reason": args.reason, "why": keys.clean_text(args.why, "--why"),
                            "decided_by": person_name(args.decided_by, "--decided-by"), "by": by}
        record["state"] = "closed"
        core.write_file(ws.at("09_stops", args.close + ".closed.json"), core.dump_json(record), read_only=True, replace=False)
        ws.save()
        print("stop record %s closed: %s" % (args.close, args.reason))
        return
    usage(args.cause and args.what, "a stop needs --cause and --what")
    if args.package:
        issued_package(ws, args.package)
    what = keys.clean_text(args.what, "--what", 1000)
    lines = [ln for ln in reported_lines(ws) if not args.package or ln["package"] == args.package]
    if what.startswith(HOST_BUSY) or (args.cause == "failed-line" and lines and all(ln["line"].startswith(HOST_BUSY) for ln in lines)):
        raise core.Refused(say("record.host-busy"))
    if args.sign_at and core.parse_time(args.sign_at) > core.utcnow():
        raise core.Refused("--sign-at lies in the future")
    ident = open_stop(ws, "audit.py", args.cause, what, by, args.package, args.sign_at)
    ids.append(ident)
    ws.save()
    print("stop record %s opened" % ident)
    print(say("stop.opened"))


def cmd_continue(ws, args, ids: list) -> None:
    say = Catalogue(ws.audit["language"])
    ident = args.stop
    record = stop_record(ws, ident)
    ids.append(ident)
    if record.get("continued"):
        raise core.Refused("consent C13 was given for stop record %s already" % ident)
    if args.block:
        taken = sheets.take_block(ws, "CONTINUE", ident, read_block())
        fields = dict(ws.answer("continue:" + ident))
        ws.audit["consents"].append({"id": "C13", "scope": "stop record", "object": ident, "sheet_serial": taken["serial"],
                                     "taken_at": taken["taken_at"], "fields": fields})
        record["continued"] = {"at": taken["taken_at"], "sheet_serial": taken["serial"]}
        ws.save()
        print(say("continue.taken", stop=ident))
        return
    by = person_name(args.by, "--by")
    told = person_name(args.told, "--told")
    usage(args.told_at and args.heard, "--told-at and --heard are needed: when, and whether the user knows it first-hand or relays it")
    if core.parse_time(args.told_at) > core.utcnow():
        raise core.Refused("--told-at lies in the future")
    # The free text is an answer first; the block below confirms the sheet that prints it.
    ws.record_answer("continue:" + ident, {"told": told, "told_at": args.told_at, "heard": args.heard}, by)
    a = ws.audit
    lines = [say("continue.title", stop=ident, audit=a["audit_id"], host=a["host_label"], case=a["case_id"]), "",
             say("continue.record", cause=record.get("cause", "-"), condition=record.get("condition", "-"), at=record.get("opened_at", "-")),
             "  \"%s\"" % record.get("what", ""), "",
             "C13  " + say("continue.c13", stop=ident),
             "     " + say("continue.told", who=told, at=args.told_at),
             "     " + say("continue." + args.heard, who=by),
             "", say("continue.stays-open")]
    print(sheets.write_sheet(ws, "09_stops", "CONTINUE", ident, lines, line_ids=("C13",), say=say))


# --------------------------------------------------------------- hand-over

def bundle_record(ws, ident: str) -> dict:
    path = ws.at("10_bundles", ident, "intake.json")
    return core.read_json(path) if ident and os.path.lexists(path) else {}


def bundle_of(package: dict) -> str:
    back = package.get("returned")
    if package.get("state") != "received" or not back:
        return ""
    return str(back.get("bundle") or back.get("id") or "") if isinstance(back, dict) else str(back)


def flat(value) -> str:
    """One host-reported or recorded value for a line of a text file."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return view.cut(core.escape(view.mask(text)[0]), 400).replace("`", "<U+0060>")


def handover_text(ws, say, by: str) -> str:
    a, out, unknown = ws.audit, [], say("handover.not-recorded")
    add = lambda key, **kw: out.append(say("handover." + key, **kw))       # noqa: E731
    item = lambda key, **kw: out.append("- " + say("handover." + key, **kw))   # noqa: E731
    add("title", host=a["host_label"], case=a["case_id"])
    out.append("")
    item("made", at=core.now(), by=by, audit=a["audit_id"])
    item("language", workspace=ws.path)
    item("contacts", ir=keys.person(ws, "ir-contact").get("name", unknown), owner=keys.person(ws, "owner").get("name", unknown),
         channel=keys.value(ws, "out-of-band-channel") or unknown)
    out.append("")
    add("h-stops")
    for ident, r in a["stops"].items():
        item("stop", id=ident, state=r.get("state", "open"), cause=r.get("cause", "-"), at=r.get("opened_at", "-"), by=r.get("by", "-"))
        out.append("  `%s`" % flat(r.get("what", "")))
        if r.get("continued"):
            item("stop-continued", id=ident, at=r["continued"]["at"])
    if not a["stops"]:
        item("none")
    out.append("")
    add("h-ran")
    for ident, p in a["packages"].items():
        item("package", id=ident, stage=p.get("stage", "-"), kind=p.get("kind", "-"), at=p.get("built_at", "-"), state=p.get("state", "-"))
        b = bundle_of(p)
        if b:
            item("bundle", id=b, folder=os.path.join("10_bundles", b))
            out += run_lines(ws, b)
        item("declaration", file=os.path.join("02_packages", ident, "declaration.%s.md" % a["language"]))
    if not a["packages"]:
        item("nothing-ran")
    out.append("")
    add("h-left")
    for ident in a["packages"]:
        closing = visit_closing(ws, ident)
        for what in CLOSING:
            c = closing.get(what)
            if not c or not c["done"]:
                item("left-" + what.replace("_", "-"), package=ident, why=(c or {}).get("reason") or unknown)
    if a["packages"]:
        item("work-directory", path=keys.value(ws, "work-directory"))
    else:
        item("nothing-left")
    out.append("")
    add("h-pending")
    pending = [say(k, **v) for k, v in duties(ws)]
    out += ["- " + p for p in pending] or ["- " + say("handover.none")]
    out.append("")
    add("h-not-done")
    item("not-done")
    return "\n".join(out) + "\n"


def run_lines(ws, ident: str) -> list:
    """Account, process id and times of a run and what its intake record says, every value as the host reported it."""
    rows, path = [], ws.at("10_bundles", ident, "raw", "RUNINFO.txt")
    if os.path.lexists(path):
        try:
            run = bundle.parse_runinfo(core.read_bytes(path, bundle.MAX_CONTROL))
            rows += [(k, run["one"][k]) for k in ("account", "loginuid", "pid", "tty", "start-line") if k in run["one"]]
            rows += [("HOSTCLOCK utc", h["utc"]) for h in run["hostclock"]]
            rows += [("screen", s) for s in run["screen"] if s.startswith(("FAILED: ", "INCOMPLETE: ", "LEFT RUNNING: ", "MANIFEST"))]
        except core.Refused as exc:                          # the hand-over is written all the same
            rows.append(("RUNINFO.txt", str(exc)))
    rows += [(k, v) for k, v in bundle_record(ws, ident).items()
             if v not in (None, "", [], {}) and (not isinstance(v, (dict, list)) or len(json.dumps(v)) < 400)]
    return ["  - %s: `%s`" % (core.escape(str(k)[:60]), flat(v)) for k, v in rows]


def cmd_handover(ws, args, ids: list) -> None:
    say = Catalogue(ws.audit["language"])
    by = person_name(args.by, "--by")
    n = len(ws.audit["handovers"]) + 1
    rel = os.path.join("09_stops", "handover-%d.md" % n)
    core.write_file(ws.at(rel), handover_text(ws, say, by), read_only=True, replace=False)
    ws.audit["handovers"].append({"file": rel, "at": core.now(), "by": by, "stops": open_stops(ws)})
    ids.append("handover-%d" % n)
    ws.save()
    print("written: %s" % core.escape(ws.at(rel)))
    unknown = say("handover.not-recorded")
    print(say("handover.next", ir=keys.person(ws, "ir-contact").get("name", unknown),
              channel=keys.value(ws, "out-of-band-channel") or unknown))


# ------------------------------------------------------------------ limit

CEILINGS = ("packages", "written", "fixes")


def cmd_limit(ws, args, ids: list) -> None:
    """Consent C11: stopping with parts not collected, or one more round past a ceiling. Bound to the exact list."""
    say = Catalogue(ws.audit["language"])
    waiting = ws.audit.get("limit_asked") or {}
    if args.block:
        if not waiting:
            raise core.Refused("no sheet was written for a limit")
        taken = sheets.take_block(ws, "LIMIT", waiting["hash"], read_block())
        ids.append(waiting["hash"])
        ws.audit["limits"].append(dict(waiting, at=taken["taken_at"], sheet_serial=taken["serial"]))
        ws.audit["consents"].append({"id": "C11", "scope": "list", "object": waiting["hash"], "sheet_serial": taken["serial"], "taken_at": taken["taken_at"], "fields": {"kind": waiting["kind"]}})
        ws.audit["limit_asked"] = None
        ws.save()
        print("recorded: %s" % waiting["kind"])
        return
    usage(args.pending != bool(args.ceiling), "--pending, or --ceiling %s" % "|".join(CEILINGS))
    if args.pending:
        import plan as plans
        items = [r["row"] for r in plans.coverage(ws) if r["pending"]]
        if not items:
            raise core.Refused("nothing is pending")
        kind, lines = "pending", [say("vd.limit.pending"), ""]
        lines += ["  %s  %s" % (r["row"], say("plan.cat." + r["row"]) if r["row"].startswith("B-") else r["why"]) for r in plans.coverage(ws) if r["pending"]]
    else:
        # One more round, not a new ceiling: the next one asks again.
        kind, items = args.ceiling, ["%s %d" % (args.ceiling, 1 + sum(1 for x in ws.audit["limits"] if x["kind"] == args.ceiling))]
        lines = [say("vd.limit.ceiling", what=args.ceiling)]
    digest = core.canonical_hash({"kind": kind, "items": items})[:16]
    ids.append(digest)
    ws.audit["limit_asked"] = {"hash": digest, "kind": kind, "items": items}
    print(sheets.write_sheet(ws, "40_verdicts", "LIMIT", digest, [say("vd.limit.title", host=ws.audit["host_label"]), ""] + lines, line_ids=("C11",), say=say), end="")


# ------------------------------------------------------------- close-visit

def visit_closing(ws, package: str) -> dict:
    """The closing actions in force for a package's visit, or {}."""
    rows = [v for v in ws.audit["visits"] if v["package"] == package]
    return rows[-1]["closing"] if rows else {}


def cmd_close_visit(ws, args, ids: list) -> None:
    say = Catalogue(ws.audit["language"])
    by, package = person_name(args.by, "--by"), issued_package(ws, args.package)
    ids.append(args.package)
    if args.not_returned:
        if package.get("state") == "received":
            raise core.Refused("a bundle of package %s was received" % args.package)
        record = {"reason": args.not_returned, "said_by": person_name(args.said_by, "--said-by"), "by": by, "at": core.now(),
                  "on_host": keys.clean_text(args.on_host, "--on-host") if args.on_host else "unknown"}
    given = [getattr(args, what) for what in CLOSING]
    if any(given) or not visit_closing(ws, args.package):
        usage(all(given), "all three are needed: --moved-off, --kit-removed, --account-rotated")
        closing = {}
        for what in CLOSING:
            done, reason = getattr(args, what) == "yes", getattr(args, what + "_because")
            option = "--%s-because" % what.replace("_", "-")
            if not done and not reason:
                raise core.Refused("%s: an action that was not done needs a reason; it becomes a limit in the findings" % option)
            closing[what] = {"done": done, "reason": keys.clean_text(reason, option) if reason else None, "by": by}
        ws.audit["visits"].append({"package": args.package, "closing": closing, "closed_at": core.now()})
    elif not args.not_returned:
        raise core.Environment("nothing to record: give the three closing actions, or --not-returned")
    if args.not_returned:
        package["state"], package["returned"] = "not-returned", record
    ws.save()
    print("visit of package %s: recorded" % args.package)
    if package.get("state") in ("built", "expected"):
        print(say("close.still-out", package=args.package))


# ----------------------------------------------------------------- status

def reported_lines(ws) -> list:
    """The runner's lines that a person reported, oldest first."""
    out = []
    for key, rows in ws.intake["answers"].items():
        kind, _, package = key.partition(":")
        if kind in ("gate-line", "failed-line"):
            out += [{"package": package, "line": r["value"], "at": r["at"]} for r in rows]
    return sorted(out, key=lambda r: r["at"])


def lines_without_stop(ws) -> list:
    stops = [s.get("opened_at", "") for s in ws.audit["stops"].values()]
    return [ln for ln in reported_lines(ws) if not ln["line"].startswith(HOST_BUSY) and not any(at >= ln["at"] for at in stops)]


def waiting_blocks(ws) -> list:
    """The newest sheet of each decision whose block was not typed yet."""
    newest = {}
    for serial, rec in ws.audit["sheets"].items():
        at = (rec["verb"], rec["id"] if rec["verb"] == "CONTINUE" else "")
        if at not in newest or int(serial) > newest[at][0]:
            newest[at] = (int(serial), rec)
    return [rec for _n, rec in sorted(newest.values(), key=lambda x: x[0])
            if not rec["taken_at"] and (rec["verb"] != "CONTINUE" or rec["id"] in open_stops(ws))]


def plan_state(ws) -> str:
    plan = ws.audit.get("plan") or {}
    if plan.get("f1_hash"):
        return "resolved"
    if plan.get("f0_hash"):
        return "frozen"
    return "draft" if plan.get("state") not in (None, "", "none") or os.listdir(ws.at("01_plan")) else "none"


def brief_after_freeze(ws) -> bool:
    taken = [r["taken_at"] for r in ws.audit["sheets"].values() if r["verb"] in ("FREEZE", "AMEND") and r["taken_at"]]
    briefs = ws.audit.get("briefs") or []
    return bool(taken and briefs and briefs[-1]["at"] > max(taken))


def by_state(ws, *states) -> list:
    return [(i, p) for i, p in ws.audit["packages"].items() if p.get("state") in states]


def skipped_for_load(ws, bundle: str) -> int:
    """How many steps of a bundle ended skipped (load), by its intake record; 0 where it does not say."""
    got = bundle_record(ws, bundle).get("skipped_load")
    return len(got) if isinstance(got, (list, dict)) else got if isinstance(got, int) else 0


def next_step(ws) -> tuple:
    """(catalogue key, values): the one next step of the workflow, read from the state of the workspace."""
    a, stops = ws.audit, [s for s in open_stops(ws) if not ws.audit["stops"][s].get("continued")]
    lines = lines_without_stop(ws)
    if lines:
        return "next.stop", {"package": lines[-1]["package"]}
    if stops:
        handed = {s for h in a["handovers"] for s in h["stops"]}
        if not set(stops) <= handed:
            return "next.handover", {"stops": ", ".join(stops)}
        return "next.stopped", {"stops": ", ".join(stops)}
    if keys.outside_chain_open(ws):
        return "next.revise-brief", {}
    if keys.value(ws, "os-family") == "other":
        return "next.no-collector", {}
    built, expected = by_state(ws, "built"), by_state(ws, "expected")
    if expected:
        return "next.ingest", {"package": expected[-1][0]}
    if built:
        return "next.expect", {"package": built[-1][0]}
    for ident in a["packages"]:
        if not visit_closing(ws, ident):
            return "next.close-visit", {"package": ident}
    probe_back = any(p.get("kind") == "probe" for _i, p in by_state(ws, "received"))
    missing = keys.missing_for(ws, "s1" if probe_back else "s0")
    if missing:
        ident, text = missing[0]
        return "next.answer", {"n": len(missing), "first": ident, "question": Catalogue(a["language"])(text)}
    if a["trial"] and not a["trial"]["confirmed"]:
        return "next.trial", {}
    if brief_after_freeze(ws):
        return "next.amend", {}
    plan = plan_state(ws)
    if plan in ("none", "draft"):
        return "next.plan-" + ("draft" if plan == "none" else "freeze"), {}
    build = [r for r in waiting_blocks(ws) if r["verb"] == "BUILD" and r["id"] not in a["packages"]]
    if build:
        return "next.build", {"package": build[-1]["id"], "file": ws.at(build[-1]["file"])}
    if not probe_back:
        return "next.probe", {}
    bundle = keys.newest_bundle(ws)
    if skipped_for_load(ws, bundle) and ws.answer("load-thresholds:" + bundle) is None:
        return "next.thresholds", {"n": skipped_for_load(ws, bundle), "bundle": bundle}
    if plan != "resolved":
        return "next.resolve", {}
    if not any(p.get("kind") in ("quick", "full") for _i, p in by_state(ws, "received")):
        return "next.baseline", {}
    return ("next.judge" if any(n.startswith("coverage") for n in os.listdir(ws.at("40_verdicts"))) else "next.coverage"), {}


def duties(ws) -> list:
    """[(catalogue key, values)]: what is open and no script can enforce."""
    a, out = ws.audit, []
    out += [("duty.reported-line", {"package": ln["package"]}) for ln in lines_without_stop(ws)]
    for ident in open_stops(ws):
        r = a["stops"][ident]
        out.append(("duty.stop-continued" if r.get("continued") else "duty.stop",
                    {"id": ident, "cause": r.get("cause", "-"), "at": r.get("opened_at", "-")}))
    if keys.outside_chain_open(ws):
        out.append(("duty.outside-chain", {"at": keys.outside_chain_open(ws)["at"]}))
    for rec in waiting_blocks(ws):
        out.append(("duty.acknowledge" if rec["verb"] == "ACK" else "duty.block",
                    {"first": "%s %s" % (rec["verb"], rec["id"]), "lines": ", ".join(rec["line_ids"]), "file": ws.at(rec["file"])}))
    for ident, p in by_state(ws, "built", "expected"):
        out.append(("duty.issued", {"id": ident, "stage": p.get("stage", "-"), "at": p.get("built_at", "-")}))
    for ident, _p in by_state(ws, "expected", "received", "not-returned"):
        if not visit_closing(ws, ident):
            out.append(("duty.closing", {"id": ident}))
        out += [("duty.not-done", {"id": ident, "what": what.replace("_", "-")})
                for what, c in visit_closing(ws, ident).items() if not c["done"]]
    for q in keys.owner_questions_waiting(ws):
        row = ws.intake["answers"]["owner-question"][int(q[2:]) - 1]
        out.append(("duty.owner-question", {"id": q, "about": row["value"], "at": row["at"]}))
    if brief_after_freeze(ws):
        out.append(("duty.amend", {}))
    used, most = keys.packages_counted(ws), keys.CEILINGS["packages"]
    out.append(("duty.ceiling" if used >= most else "duty.packages", {"n": used, "most": most}))
    fixes = sum(1 for f in a.get("fixes", {}).values() if isinstance(f, dict) and f.get("sheet_serial"))
    if fixes:
        out.append(("duty.fixes", {"n": fixes, "most": keys.CEILINGS["fixes"]}))
    end = keys.value(ws, "authorisation-end")
    if end:
        out.append(("duty.ended" if core.parse_time(end) <= core.utcnow() else "duty.ends", {"end": end}))
    given = {}
    for c in a["consents"]:
        if c.get("scope") == "audit":
            given[c["id"]] = c["taken_at"]
    if given:
        out.append(("duty.consents", {"list": ", ".join("%s %s" % (k, v) for k, v in given.items())}))
    advice = brief_in.snapshot_advice(ws)
    if advice["recommend"] and "C4" not in given and ws.answer("snapshot-state") != "taken":
        out.append(("duty.snapshot", {"kind": advice["kind"]}))
        out += [(w, {}) for w in advice["why"]]
    names = {r: keys.person(ws, r).get("name") for r in ("remediator", "analyst", "assessor")}
    if names["remediator"] not in (None, "unknown") and names["remediator"] in (names["analyst"], names["assessor"]):
        out.append(("duty.self-assessment", {}))
    asked = len(keys.open_questions(ws))
    if asked:
        out.append(("duty.questions", {"n": asked}))
    return out


def print_index() -> int:
    rows = index_rows()
    print("state directory: %s" % core.escape(core.state_dir()))
    for r in rows:
        print("%s  %s  %s  %s%s" % (r["audit_id"], r["date"], r["host_label"], r["workspace"],
                                    "" if os.path.isdir(r["workspace"]) else "  (no folder there now)"))
    print("%d audit(s) in the index; go on with: audit.py status --workspace DIR" % len(rows))
    return 0


def cmd_status(ws, args, ids: list) -> None:
    a = ws.audit
    say = Catalogue(a["language"])
    ids.append(a["audit_id"])
    print("audit      %s   host %s   case %s   created %s" % (a["audit_id"], a["host_label"], a["case_id"], a["created_at"]))
    print("workspace  %s" % core.escape(ws.path))
    print("state      %s" % core.escape(core.state_dir()))
    if a["trial"]:
        print("trial      %s" % ("confirmed %s" % a["trial"]["confirmed"]["at"] if a["trial"]["confirmed"] else "declared, not confirmed"))
    b = (a["briefs"] or [None])[-1]
    print("brief      %s" % ("revision %d, %d items, %s" % (b["revision"], b["items"], "approved" if b["approval"] else "NOT APPROVED")
                             if b else "none"))
    print("plan       %s" % plan_state(ws))
    for ident, p in a["packages"].items():
        print("package    %s   %s %s   %s   %s" % (ident, p.get("stage", "-"), p.get("kind", "-"), p.get("state", "-"), bundle_of(p) or "-"))
    key, values = next_step(ws)
    print("\n%s\n  %s" % (say("status.next"), say(key, **values)))
    open_now = duties(ws)
    print("\n%s" % say("status.duties", n=len(open_now)))
    for key, values in open_now:
        print("  - " + say(key, **values))
    print("\n" + say("status.language"))


# ----------------------------------------------------------- command line

def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="audit.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="COMMAND")

    def command(name, text, func, *options):
        p = sub.add_parser(name, help=text)
        p.set_defaults(func=func)
        p.add_argument("--workspace", metavar="DIR", required=name not in ("status", "init"))
        for o in options:
            p.add_argument(o, metavar="TEXT")
        return p

    p = command("init", "create a workspace and import the brief", cmd_init,
                "--stated-by", "--host", "--case-id", "--group", "--declared-by")
    p.add_argument("--language", choices=LANGUAGES)
    p.add_argument("--not-synced", choices=keys.YES_NO_UNKNOWN)
    p.add_argument("--encrypted", choices=keys.YES_NO_UNKNOWN)
    p.add_argument("--brief", metavar="DIR")
    p.add_argument("--no-brief", action="store_true")
    p.add_argument("--trial", action="store_true")
    p.add_argument("--retest-of", metavar="DIR", help="the workspace of the audit that this one tests again")
    p.add_argument("--block", action="store_true")
    command("questions", "print the intake questions that are still open as one numbered form", cmd_questions)
    p = command("set", "record intake answers, a person or a brief revision", cmd_set,
                "--by", "--name", "--relation", "--words")
    p.add_argument("key", nargs="?", metavar="KEY")
    p.add_argument("value", nargs="*", metavar="VALUE")
    p.add_argument("--answers", action="store_true", help="read a JSON list of answers from standard input; all or none is recorded")
    p.add_argument("--recommended", action="store_true", help="the person accepted a value the agent proposed")
    p.add_argument("--person", choices=tuple(keys.ROLES))
    p.add_argument("--brief", metavar="DIR")
    p.add_argument("--approve-items", nargs="?", const="", metavar="HASH")
    p = command("record", "record an answer given during the audit", cmd_record, "--by", "--package", "--bundle", "--step",
                "--question", "--answer", "--about", "--text")
    p.add_argument("kind", choices=tuple(keys.RECORDS))
    p.add_argument("--file-systems", nargs="+", metavar="PATH")
    command("status", "the next step and what is open; the first call of every session", cmd_status)
    p = command("stop", "open or close a stop record", cmd_stop, "--by", "--what", "--package", "--sign-at", "--why", "--decided-by")
    p.add_argument("--cause", choices=CAUSES)
    p.add_argument("--close", metavar="ID")
    p.add_argument("--reason", choices=CLOSE_REASONS)
    p = command("continue", "ask for consent C13 for an open stop record, or take its block", cmd_continue, "--by", "--told", "--told-at")
    p.add_argument("stop", metavar="STOP-ID")
    p.add_argument("--heard", choices=("first-hand", "relayed"))
    p.add_argument("--block", action="store_true")
    p = command("limit", "ask for consent C11: stop with parts not collected, or pass a ceiling once", cmd_limit)
    p.add_argument("--pending", action="store_true")
    p.add_argument("--ceiling", choices=CEILINGS)
    p.add_argument("--block", action="store_true")
    command("handover", "write the hand-over file for incident response", cmd_handover, "--by")
    p = command("close-visit", "record the closing actions of a visit and a package that did not come back", cmd_close_visit,
                "--by", "--package", "--said-by", "--on-host", *["--%s-because" % c.replace("_", "-") for c in CLOSING])
    for c in CLOSING:
        p.add_argument("--" + c.replace("_", "-"), choices=keys.YES_NO)
    p.add_argument("--not-returned", choices=NOT_RETURNED)
    return ap


def main(argv=None) -> int:
    args = parser().parse_args(argv)
    if args.cmd == "init":
        return cmd_init(args)
    if args.cmd == "status" and not args.workspace:
        return print_index()
    ws = core.Workspace(args.workspace)
    ids, rc = [], 2
    try:
        args.func(ws, args, ids)
        rc = 0
    except core.Refused:
        rc = 1
        raise
    finally:
        ws.log("audit.py", args.cmd + (" --block" if getattr(args, "block", False) else ""), ids, rc,
               **{k: v for k, v in vars(args).items() if k in MASKED and v})
    return 0


if __name__ == "__main__":
    sys.exit(core.run_main(main))
