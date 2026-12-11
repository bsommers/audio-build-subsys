"""`audio-build` command line. Parses arguments and calls `audio_build.api`."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from typing import Any, NoReturn

from audio_build import __version__, api
from audio_build.core.build import FAILED_EXIT_CODE
from audio_build.errors import AudioBuildError, ValidationError
from audio_build.models import VALID_FORMATS, VALID_KINDS
from audio_build.secrets import SecretSource

_KINDS = sorted(VALID_KINDS - {"live"})


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:  # so usage errors follow --json too
        raise ValidationError(message, hint=f"Run: {self.prog} --help")


def build_parser() -> argparse.ArgumentParser:
    common = _Parser(add_help=False)
    common.add_argument("--json", action="store_true", help="machine output on stdout")
    common.add_argument("--root", help="output directory (default: the current one)")

    output = _Parser(add_help=False)
    output.add_argument("--out", help="output path, relative to --root")
    output.add_argument("--fmt", choices=sorted(VALID_FORMATS))
    output.add_argument("--lufs", type=float, dest="loudness_lufs", help="e.g. -16")
    output.add_argument("--peak-dbtp", type=float, default=-1.0)
    output.add_argument("--trim", action="store_true", dest="trim_silence")
    output.add_argument("--sample-rate", type=int)
    output.add_argument("--channels", type=int, choices=(1, 2))
    output.add_argument("--loop", action="store_true", dest="loopable")
    output.add_argument("--bpm", type=int)
    output.add_argument("--force", action="store_true", dest="overwrite")

    spec = _Parser(add_help=False)
    spec.add_argument("prompt")
    spec.add_argument("--provider")
    spec.add_argument("--model")
    spec.add_argument("--max-cost", type=float, dest="max_cost_usd")
    spec.add_argument("--duration", type=float, dest="duration_s")
    spec.add_argument("--variations", type=int, default=1)
    spec.add_argument("--lyrics")
    spec.add_argument("--voice")
    spec.add_argument("--script")
    spec.add_argument("--instrumental", action="store_true", default=None)
    spec.add_argument("--key")
    spec.add_argument("--seed", type=int)
    spec.add_argument("--image", action="append", default=[], dest="images")
    spec.add_argument("--provider-opt", action="append", default=[], metavar="NAME=VALUE")

    parser = _Parser(prog="audio-build", description="Generate and process audio assets.")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    gen = commands.add_parser("gen", parents=[common, spec, output], help="generate audio")
    gen.add_argument("--kind", required=True, choices=_KINDS)
    for kind in _KINDS:
        shortcut = commands.add_parser(
            kind, parents=[common, spec, output], help=f"generate {kind}"
        )
        shortcut.set_defaults(kind=kind)

    process = commands.add_parser("process", parents=[common, output], help="process a file")
    process.add_argument("file")
    probe = commands.add_parser("probe", parents=[common], help="measure a file")
    probe.add_argument("file")
    for name, summary in (("plan", "what a build would do (free)"), ("build", "build a manifest")):
        sub = commands.add_parser(name, parents=[common], help=summary)
        sub.add_argument("manifest")
        sub.add_argument("--only", action="append", default=[], metavar="ID")
        sub.add_argument("--force", action="store_true")
        sub.add_argument("--max-cost", type=float, dest="max_cost_usd")
        if name == "build":
            sub.add_argument("--jobs", type=int, default=2)
    draft = commands.add_parser("draft", parents=[common], help="draft a Lyria prompt (paid)")
    draft.add_argument("ask")
    draft.add_argument("--kind", default="song", choices=_KINDS)
    draft.add_argument("--instrumental", action="store_true", default=None)
    review = commands.add_parser("review", parents=[common], help="judge a file (paid)")
    review.add_argument("file")
    review.add_argument("request", help="what the audio was meant to be")
    review.add_argument("--loopable", action="store_true")
    commands.add_parser("providers", parents=[common], help="list providers")
    commands.add_parser("doctor", parents=[common], help="check the local setup")
    usage = commands.add_parser("usage", parents=[common], help="spend this month")
    usage.add_argument("--month", help="YYYY-MM")
    init = commands.add_parser("init", parents=[common], help="write audio.toml and MCP snippet")
    init.add_argument("--force", action="store_true")
    return parser


def run(args: argparse.Namespace, session: api.Session) -> dict[str, Any]:
    command = args.command
    if command == "probe":
        return api.probe(args.file).to_json()
    if command == "plan":
        return api.plan(
            session, args.manifest, only=args.only, force=args.force, max_cost_usd=args.max_cost_usd
        ).to_json()
    if command == "build":
        return api.build(
            session,
            args.manifest,
            only=args.only,
            force=args.force,
            jobs=args.jobs,
            max_cost_usd=args.max_cost_usd,
        ).to_json()
    if command == "draft":
        return api.draft(
            session, args.ask, kind=args.kind, instrumental=args.instrumental
        ).to_json()
    if command == "review":
        return api.review(
            session, args.file, args.request, loopable=args.loopable
        ).to_json()
    if command == "providers":
        return api.providers_json(session)
    if command == "doctor":
        return api.doctor(session)
    if command == "usage":
        return api.usage(session, args.month)
    if command == "init":
        written = api.init(session.root, force=args.force)
        return {"schema": 1, "written": [str(path) for path in written]}

    options = {k: v for k, v in vars(args).items() if k not in ("command", "json", "root")}
    if command == "process":
        return api.post_process(session, options.pop("file"), **options).to_json()
    options["images"] = tuple(options["images"])
    options["provider_opts"] = _provider_opts(options.pop("provider_opt"))
    results = api.generate(session, **options)
    return {"schema": 1, "results": [result.to_json() for result in results]}


def main(argv: Sequence[str] | None = None, *, session: api.Session | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    as_json = "--json" in argv
    secrets = session.ctx.secrets if session else SecretSource()
    try:
        args = build_parser().parse_args(argv)
        if session is None:
            session = api.Session.create(args.root)
            secrets = session.ctx.secrets
        payload = run(args, session)
    except Exception as exc:  # every failure leaves as an error.v1 object
        error = api.error_json(exc, secrets)
        if as_json:
            print(api.dumps(error))
        print(f"error [{error['code']}]: {error['message']}", file=sys.stderr)
        if error["hint"]:
            print(f"hint: {error['hint']}", file=sys.stderr)
        return exc.exit_code if isinstance(exc, AudioBuildError) else 1
    except KeyboardInterrupt:
        print("interrupted", file=sys.stderr)
        return 130
    print(api.dumps(payload) if args.json else _human(args.command, payload))
    return FAILED_EXIT_CODE if args.command == "build" and payload["failed"] else 0


def _provider_opts(pairs: Sequence[str]) -> dict[str, Any]:
    options: dict[str, Any] = {}
    for pair in pairs:
        name, found, value = pair.partition("=")
        if not name or not found:
            raise ValidationError(f"--provider-opt needs NAME=VALUE, got {pair!r}")
        try:
            options[name] = json.loads(value)
        except ValueError:
            options[name] = value
    return options


def _human(command: str, data: dict[str, Any]) -> str:
    if "results" in data:
        return "\n".join(_describe(result) for result in data["results"])
    if command in ("process", "probe"):
        return _describe(data)
    if command in ("providers", "doctor"):
        lines = []
        for item in data["providers"]:
            state = "disabled" if not item["enabled"] else "ok" if item["ok"] else item["reason"]
            lines.append(f"{item['id']}: {state} ({', '.join(item['kinds']) or 'no kinds'})")
        lines += [f"! {problem}" for problem in data.get("problems", [])]
        return "\n".join(lines)
    if command in ("plan", "build"):
        return _describe_build(command, data)
    if command == "draft":
        return _describe_draft(data)
    if command == "review":
        return _describe_review(data)
    if command == "usage":
        head = (
            f"{data['month']}: ${data['usd']:.2f} of ${data['allowance_usd']:.2f}, "
            f"{data['calls']} paid call(s)"
        )
        return "\n".join([head, *(f"! {warning}" for warning in data["warnings"])])
    return "\n".join(f"wrote {path}" for path in data["written"])


def _describe_build(command: str, data: dict[str, Any]) -> str:
    lines = []
    for asset in data["assets"]:
        status = asset.get("status") or asset["action"]
        detail = asset["reason"]
        if command == "plan" and asset["cost"] is not None:
            usd = asset["cost"]["usd"]
            detail += f", {'cost unknown' if usd is None else f'about ${usd:.2f}'}"
        lines.append(f"{status:8} {asset['id']}: {detail}")
    if command == "plan":
        lines.append(
            f"{data['to_build']} to build, {data['up_to_date']} up to date, "
            f"{data['blocked']} blocked; about ${data['estimated_usd']:.2f}"
            + (f" (+{data['unknown_cost_assets']} unknown)" if data["unknown_cost_assets"] else "")
        )
    else:
        lines.append(
            f"{data['built']} built, {data['skipped']} skipped, {data['failed']} failed; "
            f"about ${data['estimated_usd']:.2f}"
        )
    return "\n".join(lines)


def _describe_draft(data: dict[str, Any]) -> str:
    lines = [data["prompt"]]
    facts = [f"{n}: {data[n]}" for n in ("bpm", "key") if data[n]]
    if data["tags"]:
        facts.append("tags: " + ", ".join(data["tags"]))
    lines += [", ".join(facts)] if facts else []
    lines += [f"[{s['time']}] {s['text']}" for s in data["sections"]]
    if data["lyrics"]:
        lines += ["", data["lyrics"]]
    return "\n".join(lines)


def _describe_review(data: dict[str, Any]) -> str:
    verdict = "matches" if data["matches"] else "does not match"
    lines = [f"score {data['score']}/5, {verdict}: {data['summary']}"]
    lines += [f"  - {issue}" for issue in data["issues"]]
    return "\n".join(lines)


def _describe(item: dict[str, Any]) -> str:
    lines = [
        f"{item['path']}  {item['duration_s']:.2f}s {item['sample_rate']} Hz "
        f"{item['channels']}ch" + (" CLIPPED" if item["clipped"] else "")
    ]
    lines += [f"  - {warning}" for warning in item["warnings"]]
    return "\n".join(lines)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
