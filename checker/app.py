"""`wbcheck`: subcommand CLI built around a results file (issue #24).

    wbcheck check  <lesson>        fast mechanical checks -> <lesson>/.wbcheck/results.json
    wbcheck review <lesson>        add the AI narrative review to the same results file
    wbcheck report [<lesson>]      render saved results: terminal, --md, --html, --pdf, --json

Each step reads or writes the results file, so the slow AI pass runs
separately from the fast checks, and reports can be re-rendered without
re-checking. The older flag-based entry point (`pixi run check`,
checker/cli.py) still works unchanged during the transition.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, TimeElapsedColumn
from rich.text import Text

from checker import __version__
from checker.annotate import strip_notes
from checker.cli import _read_glossary, _resolve_target
from checker.console import render_ai_reviews, render_findings, render_results
from checker.ignore import IgnoreRules, load_ignore
from checker.lesson_check import normalize_episode_name, run_checks
from checker.report import (
    SEVERITY_ORDER,
    Finding,
    render_html_via_quarto,
    render_markdown,
    render_pdf_via_quarto,
)
from checker.results import Results, default_results_path, load

HELP_EPILOG = (
    "Exit codes: 0 = done, nothing at or above --fail-on. 1 = findings at or above --fail-on. "
    "2 = could not run (usage error, path not a lesson, needs a terminal).\n\n"
    "Docs: https://github.com/ucla-imls-open-sci/carpentries-workbench-checker#readme  "
    "Problems: https://github.com/ucla-imls-open-sci/carpentries-workbench-checker/issues"
)

app = typer.Typer(
    name="wbcheck",
    help="Fast local checks for Carpentries Workbench lessons, with an optional AI review.",
    epilog=HELP_EPILOG,
    no_args_is_help=True,
    add_completion=True,
    rich_markup_mode="rich",
    context_settings={"help_option_names": ["-h", "--help"]},
)

# Diagnostics go to stderr so stdout stays clean for piping a report.
err = Console(stderr=True, soft_wrap=True)


def _version_callback(value: bool) -> None:
    if value:
        print(f"wbcheck {__version__}")
        raise typer.Exit()


@app.callback()
def _main(
    version: Annotated[
        bool, typer.Option("--version", callback=_version_callback, is_eager=True, help="Show version.")
    ] = False,
) -> None:
    pass


def _has_terminal() -> bool:
    """Whether both stdin and stdout are terminals, so prompts and full-screen
    views can work. Tests replace this."""
    return sys.stdin.isatty() and sys.stdout.isatty()


def _require_terminal(what: str, instead: str, no_input: bool = False) -> None:
    """Exit 2 with a plain message instead of hanging when `what` needs a
    person at a terminal and there isn't one (clig.dev: only prompt in a TTY)."""
    if no_input:
        why = "--no-input was passed"
    elif not _has_terminal():
        why = "stdin or stdout is not a terminal"
    else:
        return
    err.print(f"[red]{what} needs a terminal[/] ({why}). {instead}")
    raise typer.Exit(2)


def _load_ignore_or_exit(lesson_dir: Path) -> IgnoreRules:
    try:
        return load_ignore(lesson_dir)
    except ValueError as exc:
        err.print(f"[red]{exc}[/]")
        raise typer.Exit(2) from exc


FAIL_ON = ("error", "warning", "info", "annotations", "never")


def _fails(results: Results, fail_on: str) -> bool:
    """Whether any finding is at least as severe as `fail_on`. "annotations"
    means errors, plus any leftover `fix --annotate` note (WB115)."""
    if fail_on == "never":
        return False
    if fail_on == "annotations":
        return any(f.severity == "error" or f.code == "WB115" for f in results.findings)
    threshold = SEVERITY_ORDER[fail_on]
    return any(SEVERITY_ORDER.get(f.severity, 9) <= threshold for f in results.findings)


def _refresh(
    target: str, episode: str | None, blame: bool, results_override: Path | None
) -> tuple[Results, Path, tempfile.TemporaryDirectory | None, Path]:
    """Resolve `target`, bring its saved results up to date (see
    checker/refresh.py for the merge policy), and report anything notable.
    Returns the results, the lesson directory, the temp-clone handle (None
    for a local path; the caller cleans it up), and the results path."""
    from checker.refresh import normalize_target, refresh, results_path_for

    lesson_dir, tmp = _resolve_target(target)
    is_clone = tmp is not None
    if not (lesson_dir / "episodes").is_dir() and not (lesson_dir / "config.yaml").is_file():
        if tmp is not None:
            tmp.cleanup()
        err.print(f"[red]{lesson_dir} doesn't look like a Workbench lesson[/] (no episodes/ and no config.yaml). "
                  "Nothing was written.")
        raise typer.Exit(2)
    path = results_path_for(normalize_target(target, lesson_dir, is_clone), lesson_dir, is_clone, results_override)
    try:
        results, notes = refresh(target, lesson_dir, is_clone, path, episode=episode, blame=blame)
    except ValueError as exc:  # invalid .wbcheck.toml
        if tmp is not None:
            tmp.cleanup()
        err.print(f"[red]{exc}[/]")
        raise typer.Exit(2) from exc
    for message in notes.messages:
        err.print(f"[yellow]{message}[/]")
    if notes.replaced_target:
        err.print(f"[yellow]replaced saved results for a different lesson[/] ({notes.replaced_target})")
    if notes.stale:
        err.print(f"[yellow]{notes.stale} AI finding(s) are stale[/]: their file changed since the review; "
                  "re-run `wbcheck review` for those episodes")
    if results.scope == "partial":
        err.print("[dim]partial results: only the requested episode is up to date; run a full check to refresh "
                  "the rest[/]")
    if blame and not results.blame:
        err.print("[yellow]--blame found no authors[/] (is the lesson a git repo with history?)")
    return results, lesson_dir, tmp, path


@app.command()
def check(
    target: Annotated[str, typer.Argument(help="Lesson directory, or a git URL to clone and check.")] = ".",
    episode: Annotated[str | None, typer.Option(help="Only check this episode file (by filename).")] = None,
    blame: Annotated[bool, typer.Option(help="Record who last changed each file with findings.")] = False,
    results_path: Annotated[
        Path | None, typer.Option("--results", help="Where to save results (default: <lesson>/.wbcheck/results.json).")
    ] = None,
    show_source: Annotated[
        bool, typer.Option("--show-source", help="Show the source line under each finding.")
    ] = False,
    legacy_source: Annotated[bool, typer.Option("--source", hidden=True)] = False,
    json_out: Annotated[
        bool, typer.Option("--json", help="Print the checked results as JSON on stdout instead of the terminal report.")
    ] = False,
    quiet: Annotated[bool, typer.Option("--quiet", "-q", help="Save results without printing the report.")] = False,
    fail_on: Annotated[
        str,
        typer.Option(help="Exit 1 if any finding is at least this severe: error, warning, info, or never. "
                     "`annotations` fails on errors and on leftover `fix --annotate` notes (WB115)."),
    ] = "error",
    changed: Annotated[
        bool, typer.Option("--changed", help="Only show findings in files with uncommitted changes.")
    ] = False,
    since: Annotated[
        str | None, typer.Option(help="With --changed, also include files changed since this git ref (e.g. main).")
    ] = None,
) -> None:
    """Run the fast mechanical checks and save the results. Exits 1 on errors (see --fail-on).

    --changed narrows what's shown and what counts toward the exit code; the
    saved results still hold every finding, for the TUI, reports, and issues.

    Examples:

      wbcheck check .                        check this lesson
      wbcheck check . --fail-on warning      for CI: exit 1 on warnings too
      wbcheck check . --changed --since main only what this branch touched
    """
    if legacy_source:
        err.print("[yellow]--source is now --show-source[/] (the old name still works for now)")
        show_source = True
    if fail_on not in FAIL_ON:
        err.print(f"[red]--fail-on must be one of {', '.join(FAIL_ON)}[/], got `{fail_on}`")
        raise typer.Exit(2)
    results, lesson_dir, tmp, path = _refresh(target, episode, blame, results_path)
    try:
        shown = _episode_view(results, episode) if episode else results
        if changed or since:
            shown = _changed_view(shown, lesson_dir, since)
        if episode and any(f.code == "WB012" for f in shown.findings):
            if json_out:
                sys.stdout.write(shown.to_json() + "\n")
            elif not quiet:
                render_results(Console(), shown, show_source=show_source)
            raise typer.Exit(2)  # --episode named a file that isn't there: could not run
        if json_out:
            sys.stdout.write(shown.to_json() + "\n")
        elif not quiet:
            render_results(Console(), shown, show_source=show_source)
        err.print(f"[dim]saved {path}[/]")
    finally:
        if tmp is not None:
            tmp.cleanup()
    raise typer.Exit(1 if _fails(shown, fail_on) else 0)


def _episode_view(results: Results, episode: str) -> Results:
    """A copy of `results` without other episodes' findings. The saved
    results may keep those (see checker/refresh.py), but `check --episode`
    shows and fails on the episode it was asked about."""
    from dataclasses import replace

    ep_name = normalize_episode_name(episode)
    checked = f"episodes/{ep_name}"
    findings = [
        f for f in results.findings
        if not (f.location or "").startswith("episodes/") or f.location == checked
    ]
    return replace(results, findings=findings, scope="partial")


def _changed_view(results: Results, lesson_dir: Path, since: str | None) -> Results:
    """A copy of `results` holding only findings in changed files."""
    from dataclasses import replace

    from checker.fix import changed_files, only_changed

    try:
        changed = changed_files(lesson_dir, since)
    except ValueError as exc:
        err.print(f"[red]{exc}[/]")
        raise typer.Exit(2) from exc
    if changed is None:
        err.print("[red]--changed needs the lesson to be a git repo[/]")
        raise typer.Exit(2)
    kept = only_changed(results.findings, changed)
    scope = f"changed since {since} or uncommitted" if since else "uncommitted changes"
    err.print(f"[dim]showing {len(kept)} of {len(results.findings)} finding(s): files with {scope} "
              f"({len(changed)} file(s))[/]")
    return replace(results, findings=kept)


AI_BACKENDS = ("ollama", "claude")  # mirrors checker.ai_review.BACKENDS, kept here so importing
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")  # the CLI never loads the AI stack


@app.command()
def review(
    target: Annotated[str, typer.Argument(help="Lesson directory, or a git URL to clone and review.")] = ".",
    episode: Annotated[str | None, typer.Option(help="Only review this episode file (by filename).")] = None,
    whole_lesson: Annotated[
        bool,
        typer.Option("--whole-lesson", help="Review story, order and practice across all episodes together."),
    ] = False,
    backend: Annotated[str, typer.Option(help=f"One of: {', '.join(AI_BACKENDS)}.")] = "ollama",
    model: Annotated[str | None, typer.Option(help="Override the backend's default model.")] = None,
    effort: Annotated[
        str, typer.Option(help=f"Claude effort: {', '.join(EFFORT_LEVELS)}. Ignored by ollama.")
    ] = "high",
    results_path: Annotated[
        Path | None, typer.Option("--results", help="Results file to add to (default: <lesson>/.wbcheck/results.json).")
    ] = None,
) -> None:
    """Add AI review findings (source "ai", codes AI2xx) to the results.

    Each finding quotes the episode verbatim; findings whose quote isn't in the
    episode are dropped. Re-reviewing an episode replaces its earlier AI
    findings. Uses saved results when present, otherwise runs `check` first.
    Costs time and, for claude, API usage.
    """
    if backend not in AI_BACKENDS:
        err.print(f"[red]unknown backend[/] `{backend}`, expected one of {', '.join(AI_BACKENDS)}")
        raise typer.Exit(2)
    if effort not in EFFORT_LEVELS:
        err.print(f"[red]unknown effort[/] `{effort}`, expected one of {', '.join(EFFORT_LEVELS)}")
        raise typer.Exit(2)
    from checker.ai_review import locate_quote, review_episode
    from checker.lesson_review import LESSON_CODES

    # Always refresh first (under a second): the review then works from
    # mechanical findings and file hashes that match the text it reads.
    results, lesson_dir, tmp, path = _refresh(target, None, False, results_path)
    try:
        episode_files = sorted(p for p in (lesson_dir / "episodes").glob("*") if p.suffix in (".md", ".Rmd"))
        if episode:
            ep_name = normalize_episode_name(episode)
            episode_files = [p for p in episode_files if p.name == ep_name]
            if not episode_files:
                err.print(f"[red]no episode named[/] `{episode}` under episodes/")
                raise typer.Exit(2)
        glossary_text = _read_glossary(lesson_dir)
        if whole_lesson:
            _review_whole_lesson(results, lesson_dir, path, backend, model, effort)
            return

        reviewed: dict[str, list[Finding]] = {}
        with Progress(
            SpinnerColumn(),
            TextColumn("{task.description}"),
            TimeElapsedColumn(),
            console=err,
            transient=True,
        ) as progress:
            task = progress.add_task("AI review", total=len(episode_files))
            for p in episode_files:
                progress.update(task, description=f"AI review ({backend}): {p.name}")
                location = str(p.relative_to(lesson_dir))
                label = f"{p.name} ({backend})"
                mechanical = [f for f in results.findings if f.location == location and f.source != "ai"]
                try:
                    original = p.read_text(errors="replace")
                    result = review_episode(
                        strip_notes(original),
                        location,
                        mechanical,
                        backend,
                        model=model,
                        glossary_text=glossary_text,
                        effort=effort,
                    )
                except Exception as exc:  # noqa: BLE001 -- backend errors are unpredictable
                    err.print(f"[red]AI review failed for {p.name}:[/] {exc}")
                    results.ai_reviews[label] = f"(AI review failed: {exc})"
                else:
                    results.ai_reviews[label] = result.as_text()
                    # the model read the text without wbcheck's notes; report lines in the real file
                    for finding in result.findings:
                        finding.line = locate_quote(finding.quote, original) or finding.line
                    # keep what the whole-lesson pass said about this episode
                    reviewed[location] = result.findings + [
                        f for f in results.findings if f.location == location and f.code in LESSON_CODES
                    ]
                    if result.dropped:
                        err.print(f"[yellow]{p.name}:[/] dropped {result.dropped} finding(s) with unverifiable quotes")
                progress.advance(task)

        # A successful re-review replaces that episode's earlier AI findings
        # (fresh, not stale); a failed one leaves them in place.
        from checker.refresh import merge_ai_review

        results = merge_ai_review(results, reviewed, lesson_dir, path)
        new_findings = [f for f in results.findings if f.source == "ai" and f.location in reviewed]

        console = Console()
        ai_only = Results(
            target=results.target,
            lesson_dir=results.lesson_dir,
            findings=[f for f in results.findings if f.source == "ai" and f.location in reviewed],
        )
        if ai_only.findings:
            render_findings(console, ai_only, show_source=False)
        render_ai_reviews(console, {k: v for k, v in results.ai_reviews.items() if k.endswith(f"({backend})")})
        err.print(f"[dim]{len(new_findings)} AI finding(s) · saved {path}[/]")
        failed = len(episode_files) - len(reviewed)
        if failed:
            # successes are saved above; still say the requested review is incomplete
            err.print(f"[red]{failed} of {len(episode_files)} episode review(s) failed[/]")
            raise typer.Exit(1)
    finally:
        if tmp is not None:
            tmp.cleanup()


def _review_whole_lesson(results, lesson_dir: Path, path: Path, backend: str, model: str | None, effort: str) -> None:
    from checker.lesson_review import LESSON_CODES, lesson_files, review_lesson
    from checker.refresh import merge_ai_review

    err.print(f"AI review ({backend}) of the whole lesson...")
    try:
        trace, found, dropped = review_lesson(lesson_dir, backend, model=model, effort=effort)
    except Exception as exc:  # noqa: BLE001 -- backend errors are unpredictable
        err.print(f"[red]whole-lesson review failed:[/] {exc}")
        raise typer.Exit(1) from exc
    # replace earlier whole-lesson findings, keep the episode-by-episode ones
    reviewed = {
        name: [f for f in results.findings if f.source == "ai" and f.location == name and f.code not in LESSON_CODES]
        + [f for f in found if f.location == name]
        for name in lesson_files(lesson_dir)
    }
    results.ai_reviews[f"whole lesson ({backend})"] = trace
    merge_ai_review(results, reviewed, lesson_dir, path)
    Console().print(trace, markup=False)
    for f in found:
        Console().print(f"\n{f.code} {f.location}:{f.line}\n  {f.message}\n  Try: {f.hint}", markup=False)
    err.print(f"[dim]{len(found)} finding(s), {dropped} dropped for unmatched quotes · saved {path}[/]")


def _quarto_render(kind: str, render, md_text: str, out: Path, title: str) -> tuple[Path | None, bool]:
    try:
        rendered = render(md_text, out, report_title=title)
    except RuntimeError as exc:
        err.print(f"[red]quarto render failed, skipping {kind}:[/] {exc}")
        return None, True
    if rendered is None:
        err.print(f"[yellow]quarto not found on PATH[/], skipping {kind} (install from https://quarto.org)")
        return None, False
    err.print(f"[dim]wrote {rendered}[/]")
    return rendered, False


def _write_or_print(path: Path, text: str) -> None:
    """Write `text` to `path`, or to stdout when `path` is `-`."""
    if str(path) == "-":
        sys.stdout.write(text)
        return
    path.write_text(text)
    err.print(f"[dim]wrote {path}[/]")


def _edit_base(lesson_dir: Path | None, github_base: str | None) -> str | None:
    """`.../blob/<default branch>`: GitHub only offers its edit button on a
    branch, not on the commit the results were generated from."""
    if lesson_dir is None or github_base is None:
        return github_base
    head = subprocess.run(
        ["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
        cwd=lesson_dir, capture_output=True, text=True, timeout=10,
    )
    branch = head.stdout.strip().removeprefix("origin/") or "main"
    return f"{github_base.rsplit('/', 1)[0]}/{branch}"


@app.command()
def report(
    lesson: Annotated[Path, typer.Argument(help="Lesson directory whose saved results to render.")] = Path("."),
    results_path: Annotated[
        Path | None, typer.Option("--results", help="Results file (default: <lesson>/.wbcheck/results.json).")
    ] = None,
    md: Annotated[Path | None, typer.Option("--md", help="Write a markdown report here.")] = None,
    html: Annotated[Path | None, typer.Option("--html", help="Render an HTML report here (needs Quarto).")] = None,
    pdf: Annotated[Path | None, typer.Option("--pdf", help="Render a PDF report here (needs Quarto + LaTeX).")] = None,
    json_out: Annotated[Path | None, typer.Option("--json", help="Copy the results JSON here.")] = None,
    sarif: Annotated[
        Path | None,
        typer.Option("--sarif", help="Write SARIF 2.1.0 here (for the VS Code/Positron SARIF Viewer). `-` is stdout."),
    ] = None,
    lines_out: Annotated[
        Path | None,
        typer.Option("--lines", help="Write `file:line:col: severity CODE message` lines here (for editor problem "
                     "matchers). `-` is stdout."),
    ] = None,
    open_html: Annotated[bool, typer.Option("--open", help="Open the HTML report in a browser.")] = False,
    record: Annotated[
        Path | None,
        typer.Option("--record", help="Update a running review record (open, closed, history) in this file."),
    ] = None,
    audience: Annotated[
        str | None,
        typer.Option("--for", help="`authors`: a short, plain-language to-do list for lesson authors."),
    ] = None,
    show_source: Annotated[
        bool, typer.Option("--show-source", help="Show the source line under each finding.")
    ] = False,
    episode: Annotated[str | None, typer.Option(help="Only include findings for this episode file.")] = None,
    code: Annotated[list[str] | None, typer.Option(help="Only these rule codes (repeatable).")] = None,
    file: Annotated[str | None, typer.Option(help="Only files matching this glob, e.g. 'episodes/0*'.")] = None,
    min_severity: Annotated[str, typer.Option(help="Lowest severity to include: error, warning, info.")] = "info",
    source: Annotated[str, typer.Option(help="Which findings: all, mechanical, or ai.")] = "all",
    changed: Annotated[
        bool, typer.Option("--changed", help="Only findings in files with uncommitted changes.")
    ] = False,
    since: Annotated[
        str | None, typer.Option(help="With --changed, also include files changed since this git ref (e.g. main).")
    ] = None,
) -> None:
    """Render saved results. With no output options, prints to the terminal.

    Examples:

      wbcheck report . --md report.md        a markdown report
      wbcheck report . --for authors --html todo.html   a short to-do list for authors
      wbcheck report . --json -              results JSON on stdout, for scripts
      wbcheck report . --sarif out.sarif     for the SARIF Viewer
      wbcheck report . --lines -             file:line:col lines for editors
    """
    import fnmatch
    from dataclasses import replace

    if min_severity not in ("error", "warning", "info") or source not in ("all", "mechanical", "ai"):
        err.print("[red]--min-severity must be error/warning/info and --source all/mechanical/ai[/]")
        raise typer.Exit(2)
    if audience not in (None, "authors"):
        err.print("[red]--for only takes `authors`[/]")
        raise typer.Exit(2)
    path = results_path or default_results_path(lesson)
    if not path.exists():
        err.print(f"[red]no results at[/] {path}. Run [bold]wbcheck check {lesson}[/] first.")
        raise typer.Exit(2)
    try:
        results = load(path)
    except ValueError as exc:
        err.print(f"[red]{exc}[/]")
        raise typer.Exit(2) from exc

    if episode:
        results = _episode_view(results, episode)
    if changed or since:
        lesson_root = Path(results.lesson_dir) if results.lesson_dir else lesson.expanduser().resolve()
        results = _changed_view(results, lesson_root, since)
    if code or file or min_severity != "info" or source != "all":
        threshold = SEVERITY_ORDER[min_severity]
        filtered = [
            f for f in results.findings
            if SEVERITY_ORDER.get(f.severity, 9) <= threshold
            and (source == "all" or f.source == source)
            and (not code or (f.code or f.category) in code)
            and (not file or fnmatch.fnmatch(f.location or "", file))
        ]
        results = replace(results, findings=filtered)

    if record is not None:
        from checker.record import update_record

        summary = update_record(
            record,
            results.findings,
            (results.metadata.title if results.metadata else None) or results.target,
            results.generated[:16].replace("T", " ") + " UTC"
            + (f", {results.revision[:7]}" if results.revision else ""),
            Path(results.lesson_dir) if results.lesson_dir else None,
        )
        err.print(f"[dim]wrote {record} · {summary}[/]")
        if not any(x is not None for x in (md, html, pdf, json_out, sarif, lines_out)) and audience is None:
            return
    if sarif is not None:
        from checker.editors import sarif_text

        _write_or_print(sarif, sarif_text(results))
    if lines_out is not None:
        from checker.editors import editor_lines

        lesson_dir = Path(results.lesson_dir) if results.lesson_dir else None
        _write_or_print(lines_out, "".join(f"{x}\n" for x in editor_lines(results.findings, lesson_dir)))

    if any(x is not None and str(x) == "-" for x in (html, pdf)):
        err.print("[red]--html and --pdf need a file name[/]; only --md, --json, --sarif and --lines take `-`")
        raise typer.Exit(2)
    wrote_file = any(x is not None for x in (md, html, pdf, json_out, sarif, lines_out))
    if not wrote_file and audience is None:
        render_results(Console(), results, show_source=show_source)
        return

    if audience is None and not any(x is not None for x in (md, html, pdf, json_out)):
        return  # only --sarif / --lines were asked for

    md_text = render_markdown(
        results.findings,
        results.title,
        blame=results.blame,
        github_base=results.github_base,
        metadata=results.metadata,
        ai_reviews=results.ai_reviews or None,
        dirty_files=frozenset(results.dirty_files),
        partial=results.scope == "partial",
    )
    qmd_title = (
        f"{results.metadata.title} — Lesson Check Report"
        if results.metadata and results.metadata.title
        else results.title
    )
    if audience == "authors":
        from checker.author_report import render_for_authors

        lesson_root = Path(results.lesson_dir) if results.lesson_dir else None
        lesson_title = (results.metadata.title if results.metadata else None) or results.target
        md_text = render_for_authors(
            results.findings,
            lesson_title,
            lesson_root,
            _edit_base(lesson_root, results.github_base),
            not_reviewed=[k.split(" (")[0] for k, v in results.ai_reviews.items() if v.startswith("(AI review failed")],
            checked=f"{results.generated[:10]}"
            + (f", lesson version {results.revision[:7]}" if results.revision else ""),
        )
        qmd_title = "Lesson to-do list for authors"
        if not wrote_file:
            _write_or_print(Path("-"), md_text)
    if md is not None:
        _write_or_print(md, md_text)
    if json_out is not None:
        _write_or_print(json_out, results.to_json())
    rendered_html = None
    render_failed = False
    if html is not None:
        rendered_html, failed = _quarto_render("HTML", render_html_via_quarto, md_text, html, qmd_title)
        render_failed = render_failed or failed
    if pdf is not None:
        _, failed = _quarto_render("PDF", render_pdf_via_quarto, md_text, pdf, qmd_title)
        render_failed = render_failed or failed
    if open_html:
        if rendered_html is not None:
            webbrowser.open(rendered_html.resolve().as_uri())
        else:
            err.print("[yellow]--open:[/] no HTML report was rendered, nothing to open")
    if render_failed:
        raise typer.Exit(1)


@app.command()
def issues(
    lesson: Annotated[Path, typer.Argument(help="Lesson directory whose saved results to file.")] = Path("."),
    results_path: Annotated[
        Path | None, typer.Option("--results", help="Results file (default: <lesson>/.wbcheck/results.json).")
    ] = None,
    repo: Annotated[
        str | None, typer.Option(help="owner/name to file in (default: the lesson's GitHub origin).")
    ] = None,
    group_by: Annotated[
        str,
        typer.Option(
            help="auto: one issue per rule when it appears in 3+ files, else per file; "
            "file: one issue per file; rule: one per code. AI findings group by file + scope."
        ),
    ] = "auto",
    min_severity: Annotated[str, typer.Option(help="Lowest severity to include: error, warning, or info.")] = "warning",
    source: Annotated[str, typer.Option(help="Which findings: all, mechanical, or ai.")] = "all",
    preview: Annotated[bool, typer.Option("--preview", help="Print each issue body, not just the titles.")] = False,
    create: Annotated[bool, typer.Option("--create", help="Actually file the issues with gh.")] = False,
    yes: Annotated[bool, typer.Option("--yes", "-y", help="Skip the confirmation prompt with --create.")] = False,
) -> None:
    """Group saved findings into pull-request-sized GitHub issues.

    Dry run by default: shows what would be filed. Findings already in an
    issue labelled `wbcheck` (open or closed) are skipped, so re-running is safe.
    """
    from rich.markdown import Markdown
    from rich.table import Table

    from checker.issues import GhError, create_issue, ensure_labels, filed_ids, plan_issues, repo_from_results

    if group_by not in ("auto", "file", "rule"):
        err.print(f"[red]--group-by must be auto, file, or rule[/], got `{group_by}`")
        raise typer.Exit(2)
    if min_severity not in ("error", "warning", "info"):
        err.print(f"[red]--min-severity must be error, warning, or info[/], got `{min_severity}`")
        raise typer.Exit(2)
    if source not in ("all", "mechanical", "ai"):
        err.print(f"[red]--source must be all, mechanical, or ai[/], got `{source}`")
        raise typer.Exit(2)

    path = results_path or default_results_path(lesson)
    if not path.exists():
        err.print(f"[red]no results at[/] {path}. Run [bold]wbcheck check {lesson}[/] first.")
        raise typer.Exit(2)
    try:
        results = load(path)
    except ValueError as exc:
        err.print(f"[red]{exc}[/]")
        raise typer.Exit(2) from exc

    target_repo = repo or repo_from_results(results)
    already: set[str] = set()
    if target_repo:
        try:
            with err.status(f"Checking {target_repo} for already-filed findings…"):
                already = filed_ids(target_repo)
        except GhError as exc:
            if create:
                err.print(f"[red]can't read existing issues in {target_repo}:[/] {exc}")
                raise typer.Exit(1) from exc
            err.print(f"[yellow]couldn't check {target_repo} for already-filed findings:[/] {exc}")
    elif create:
        err.print("[red]no GitHub repo[/]: the lesson has no github.com origin; pass --repo owner/name")
        raise typer.Exit(2)

    drafts, skipped = plan_issues(results, group_by, min_severity, source, already)
    console = Console()
    where = target_repo or "(no repo)"
    if not drafts:
        note = f" ({skipped} finding(s) already filed)." if skipped else "."
        console.print(f"Nothing new to file in {where}{note}")
        return

    table = Table(title=f"{len(drafts)} issue(s) for {where}", title_justify="left", show_lines=False)
    table.add_column("#", justify="right", style="dim")
    table.add_column("Title")
    table.add_column("Items", justify="right")
    table.add_column("Labels", style="dim")
    for i, d in enumerate(drafts, 1):
        table.add_row(str(i), d.title, str(len(d.findings)), ", ".join(d.labels))
    console.print(table)
    if skipped:
        console.print(f"[dim]{skipped} finding(s) skipped, already in a wbcheck issue.[/]")
    stale = sum(1 for f in results.findings if f.stale)
    if stale:
        console.print(f"[dim]{stale} stale AI finding(s) left out; re-run `wbcheck review` to refresh them.[/]")
    dirty = sorted({f.location for d in drafts for f in d.findings if f.location in set(results.dirty_files)})
    if dirty:
        err.print(
            f"[yellow]{len(dirty)} file(s) had uncommitted changes at check time[/] "
            f"({', '.join(dirty)}); their items won't link to GitHub. Commit, push, and re-run "
            "`wbcheck check` first if you want links."
        )
    if preview:
        for i, d in enumerate(drafts, 1):
            console.rule(f"[bold]{i}. {d.title}", align="left")
            console.print(Markdown(d.body))

    if not create:
        err.print("[dim]dry run: nothing filed. Add --preview to read the bodies, --create to file them.[/]")
        return
    if not yes:
        _require_terminal("Confirming `issues --create`", "Add --yes to file without asking.")
    if not yes and not typer.confirm(f"File {len(drafts)} issue(s) in {target_repo}?", default=False):
        err.print("not filed")
        raise typer.Exit(1)
    assert target_repo is not None
    try:
        with err.status(f"Filing {len(drafts)} issue(s) in {target_repo}…") as status:
            ensure_labels(target_repo, {label for d in drafts for label in d.labels})
            for n, d in enumerate(drafts, 1):
                status.update(f"Filing {n}/{len(drafts)}: {d.title}")
                url = create_issue(target_repo, d)
                console.print(f"[green]filed[/] {url}  {d.title}")
    except GhError as exc:
        err.print(f"[red]gh failed:[/] {exc}")
        raise typer.Exit(1) from exc


@app.command()
def tui(
    lesson: Annotated[Path, typer.Argument(help="Lesson directory whose saved results to browse.")] = Path("."),
    results_path: Annotated[
        Path | None, typer.Option("--results", help="Results file (default: <lesson>/.wbcheck/results.json).")
    ] = None,
) -> None:
    """Browse and triage saved findings: filter, select, ignore, open in $EDITOR, file issues.

    Runs `check` first if there are no saved results for the lesson.
    """
    from checker.tui import run

    _require_terminal("wbcheck tui", "Use `wbcheck report`, or `wbcheck fix --print`, in scripts.")
    path = results_path or default_results_path(lesson)
    if not path.exists():
        if results_path is not None:
            err.print(f"[red]no results at[/] {path}")
            raise typer.Exit(2)
        err.print("[dim]no saved results, running checks first[/]")
        _, _, tmp, path = _refresh(str(lesson), None, False, None)
        if tmp is not None:
            tmp.cleanup()
    try:
        results = load(path)
    except ValueError as exc:
        err.print(f"[red]{exc}[/]")
        raise typer.Exit(2) from exc
    run(results, path)


@app.command()
def fix(
    lesson: Annotated[Path, typer.Argument(help="Lesson directory to work through.")] = Path("."),
    code: Annotated[list[str] | None, typer.Option(help="Only these rule codes (repeatable).")] = None,
    file: Annotated[str | None, typer.Option(help="Only files matching this glob, e.g. 'episodes/0*'.")] = None,
    min_severity: Annotated[str, typer.Option(help="Lowest severity to include: error, warning, info.")] = "warning",
    source: Annotated[str, typer.Option(help="Which findings: all, mechanical, or ai.")] = "all",
    changed: Annotated[bool, typer.Option("--changed", help="Only files with uncommitted changes.")] = False,
    since: Annotated[
        str | None, typer.Option(help="Also files changed since this git ref (implies --changed).")
    ] = None,
    step: Annotated[bool, typer.Option("--step", help="One finding at a time, even in vim/nvim.")] = False,
    print_only: Annotated[
        bool, typer.Option("--print", help="Just print quickfix lines (path:line:col: msg), e.g. for `nvim -q`.")
    ] = False,
    apply: Annotated[
        bool, typer.Option("--apply", help="Offer the safe fixes (WB103, WB213), each as a diff.")
    ] = False,
    suggest: Annotated[
        bool,
        typer.Option("--suggest", help="Offer editorial suggestions (WB401 rewrites, WB009 episode list), "
                     "each confirmed individually."),
    ] = False,
    yes: Annotated[
        bool, typer.Option("--yes", "-y", help="With --apply, apply the safe fixes without asking (never suggestions).")
    ] = False,
    dry_run: Annotated[
        bool,
        typer.Option(
            "--dry-run", "--diff", help="Show the diffs `--apply` or `--suggest` would make without writing files."
        ),
    ] = False,
    annotate: Annotated[
        bool,
        typer.Option("--annotate", help="Write each finding into the lesson file as a comment above the flagged "
                     "line (edits files; undo with --clean-annotations)."),
    ] = False,
    clean_annotations: Annotated[
        bool, typer.Option("--clean-annotations", help="Remove the notes `--annotate` wrote, and only those.")
    ] = False,
    no_input: Annotated[
        bool, typer.Option("--no-input", help="Never prompt or open an editor: exit 2 if the mode needs one.")
    ] = False,
) -> None:
    """Work through findings in your editor, or apply the safe automatic fixes.

    Re-checks the lesson first. In vim/nvim ($VISUAL/$EDITOR), findings load
    into the quickfix list: `]q`/`:cnext` to move, `:copen` to see them all.
    Other editors open one finding at a time at its line. Either way, the
    lesson is re-checked afterwards and fixed findings are reported.

    --apply offers the safe fixes, where the edit is unambiguous and changes no
    meaning: the `exercise:` front-matter typo (WB103) and skipped heading
    levels (WB213). --suggest offers editorial ones, each confirmed on its own
    even with --yes: the objective rewrite (WB401) and adding an unlisted
    episode to config.yaml (WB009), which may be a draft left out on purpose.

    --annotate writes the findings into the files as comments
    (`<!-- wbcheck CODE: message -->`), for editors with no problems panel.
    Running it twice adds nothing. --clean-annotations removes them. Until
    you do, `wbcheck check` warns about each one (WB115).

    Needs a terminal, except --print, --annotate, --clean-annotations and
    --apply --yes, which never prompt.

    Examples:

      wbcheck fix .                          work through findings in $EDITOR
      wbcheck fix . --print                  quickfix lines, for `nvim -q`
      wbcheck fix . --apply --yes            safe fixes without asking
      wbcheck fix . --annotate               write findings into the files
    """
    import fnmatch
    import os

    from checker.fix import apply_fix, changed_files, plan_autofixes, quickfix_lines, uses_quickfix
    from checker.tui import editor_command

    if min_severity not in ("error", "warning", "info") or source not in ("all", "mechanical", "ai"):
        err.print("[red]--min-severity must be error/warning/info and --source all/mechanical/ai[/]")
        raise typer.Exit(2)
    if sum([annotate, clean_annotations, apply or suggest, print_only]) > 1:
        err.print("[red]Use only one of --annotate, --clean-annotations, --apply, --suggest, --print[/]")
        raise typer.Exit(2)
    if dry_run and not (apply or suggest):
        err.print("[red]--dry-run needs --apply or --suggest[/]")
        raise typer.Exit(2)
    lesson_dir = lesson.expanduser().resolve()
    if not (lesson_dir / "episodes").is_dir():
        err.print(f"[red]{lesson_dir} doesn't look like a lesson[/] (no episodes/)")
        raise typer.Exit(2)
    never_prompts = (
        print_only
        or annotate
        or clean_annotations
        or (apply and yes and not suggest)
        or (dry_run and (apply or suggest))
    )
    if not never_prompts:
        _require_terminal(
            "This mode of `wbcheck fix`", "Use --print, --annotate, --dry-run, or --apply --yes in scripts.", no_input
        )

    if clean_annotations:
        from checker.annotate import clean_annotations as remove_notes

        removed, changed_paths = remove_notes(lesson_dir)
        if removed:
            if default_results_path(lesson_dir).exists():
                _refresh(str(lesson_dir), None, False, None)
            err.print(f"[green]Removed {removed} wbcheck note(s)[/] from {len(changed_paths)} file(s):")
            for rel in changed_paths:
                err.print(f"  {lesson_dir / rel}")
        else:
            err.print("No wbcheck notes found.")
        return

    results, _, _, path = _refresh(str(lesson_dir), None, False, None)

    threshold = SEVERITY_ORDER[min_severity]
    todo = [
        f for f in results.findings
        if f.location
        and SEVERITY_ORDER.get(f.severity, 9) <= threshold
        and (source == "all" or f.source == source)
        and (not code or (f.code or f.category) in code)
        and (not file or fnmatch.fnmatch(f.location, file))
    ]
    if changed or since:
        try:
            changed_set = changed_files(lesson_dir, since)
        except ValueError as exc:
            err.print(f"[red]{exc}[/]")
            raise typer.Exit(2) from exc
        if changed_set is None:
            err.print("[red]--changed needs the lesson to be a git repo[/]")
            raise typer.Exit(2)
        todo = [f for f in todo if f.location in changed_set]
    todo.sort(key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.location or "", f.line or 0))

    if print_only:
        for line in quickfix_lines(todo, lesson_dir):
            print(line)
        return
    if annotate:
        from checker.annotate import annotate as write_notes

        outcome = write_notes(todo, lesson_dir)
        err.print(f"[green]Added {outcome.added} note(s)[/] to {len(outcome.files)} file(s); "
                  f"{outcome.present} already noted.")
        for rel in outcome.files:
            err.print(f"  {lesson_dir / rel}")
        for reason in outcome.skipped:
            err.print(f"[yellow]skipped:[/] {reason}")
        if outcome.added:
            _refresh(str(lesson_dir), None, False, None)
            err.print("Remove them with [bold]wbcheck fix --clean-annotations[/]; "
                      "[bold]wbcheck check[/] warns (WB115) while any remain.")
        return
    if not todo:
        err.print("[green]Nothing to fix[/] with these filters.")
        return
    console = Console()

    if apply or suggest:
        from checker.fix import SAFE_FIX_CODES, SUGGESTION_CODES

        codes = (SAFE_FIX_CODES if apply else ()) + (SUGGESTION_CODES if suggest else ())
        fixes = plan_autofixes(todo, lesson_dir, codes)
        if not fixes:
            which = " or ".join(f for f, on in (("safe fix", apply), ("suggestion", suggest)) if on)
            err.print(f"None of the {len(todo)} finding(s) has a {which}; try `wbcheck fix` without flags.")
            return
        if dry_run:
            shown_diffs = 0
            for fx in fixes:
                try:
                    sys.stdout.write(fx.diff(lesson_dir))
                    shown_diffs += 1
                except ValueError as exc:
                    err.print(f"[yellow]skipped:[/] {exc}")
            err.print(f"[dim]dry run: {shown_diffs} fix(es) shown, no files changed.[/]")
            return
        if yes and suggest:
            err.print("[dim]--yes applies safe fixes only; each suggestion still asks.[/]")
        from rich.syntax import Syntax

        applied = 0
        for n, fx in enumerate(fixes, 1):
            is_suggestion = fx.finding.code in SUGGESTION_CODES
            label = "suggestion" if is_suggestion else "fix"
            console.rule(f"[bold]{n}/{len(fixes)}  {fx.finding.code} {label}[/]  {fx.description}", align="left")
            try:
                console.print(Syntax(fx.diff(lesson_dir), "diff", theme="ansi_dark"))
            except ValueError as exc:
                err.print(f"[yellow]skipped:[/] {exc}")
                continue
            if is_suggestion:
                answer = typer.prompt("Apply this suggestion? [y]es / [n]o / [q]uit", default="n").strip().lower()[:1]
                if answer == "q":
                    break
                if answer != "y":
                    continue
            elif not yes:
                answer = typer.prompt("Apply? [y]es / [n]o / [a]ll safe fixes / [q]uit",
                                      default="y").strip().lower()[:1]
                if answer == "q":
                    break
                if answer == "a":
                    yes = True
                elif answer != "y":
                    continue
            try:
                apply_fix(fx)
                applied += 1
            except ValueError as exc:
                err.print(f"[yellow]skipped:[/] {exc}")
        err.print(f"[green]Applied {applied} fix(es).[/] Re-checking…")
        _report_progress(lesson_dir, {f.id for f in todo})
        return

    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR") or "vi"
    before = {f.id for f in todo}
    if uses_quickfix(editor) and not step:
        qf = path.parent / "quickfix.txt"
        qf.write_text("\n".join(quickfix_lines(todo, lesson_dir)) + "\n")
        err.print(f"[dim]{len(todo)} finding(s) in the quickfix list: ]q or :cnext to move, :copen to list them[/]")
        subprocess.run([*editor.split(), "-q", str(qf)], check=False)
        _report_progress(lesson_dir, before)
        return

    for n, f in enumerate(todo, 1):
        console.rule(f"[bold]{n}/{len(todo)}[/]  {f.location}:{f.line or ''}", align="left")
        console.print(Text.assemble((f"{f.code or f.category}  ", "bold"), f.message))
        if f.quote:
            console.print(Text(f"“{f.quote}”", style="italic"))
        if f.hint:
            console.print(Text(f"Fix: {f.hint}", style="dim"))
        answer = typer.prompt("[enter] open  [s]kip  [q]uit", default="", show_default=False).strip().lower()[:1]
        if answer == "q":
            break
        if answer == "s":
            continue
        subprocess.run(editor_command(editor, lesson_dir / f.location, f.line), check=False)
        still = {x.id for x in run_checks(lesson_dir)}
        if f.source == "ai":
            console.print("[dim]AI finding: re-run `wbcheck review` to re-check it[/]")
        elif f.id in still:
            console.print("[yellow]✗ still reported[/]")
        else:
            console.print("[green]✔ fixed[/]")
    _report_progress(lesson_dir, before)


def _report_progress(lesson_dir: Path, before: set[str]) -> None:
    """Refresh (AI findings in edited files turn stale), and say how many of
    `before` are gone."""
    results, _, _, _ = _refresh(str(lesson_dir), None, False, None)
    now = {f.id for f in results.findings}
    gone = len(before - now)
    left = len(before & now)
    err.print(f"[green]{gone} fixed[/], {left} still reported, {len(results.findings)} finding(s) in the lesson now.")


INSTALL_ROOT = Path(__file__).resolve().parent.parent  # the checkout pixi installed from


def _git(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=120)


@app.command()
def update() -> None:
    """Update wbcheck: git pull its checkout, then refresh the pixi environment.

    For installs made with install.sh (a git checkout in ~/.local/share/wbcheck
    by default). Refuses if the checkout has uncommitted changes.
    """
    root = INSTALL_ROOT
    if not (root / ".git").exists() or not (root / "pixi.toml").exists():
        err.print(f"[red]{root} is not a git checkout with pixi.toml[/]; reinstall with install.sh")
        raise typer.Exit(2)
    if _git(["status", "--porcelain", "--untracked-files=no"], root).stdout.strip():
        err.print(f"[red]{root} has uncommitted changes[/]; commit or stash them, then re-run")
        raise typer.Exit(1)
    before = _git(["rev-parse", "--short", "HEAD"], root).stdout.strip()
    with err.status("Pulling the latest wbcheck…"):
        pulled = _git(["pull", "--ff-only", "--quiet"], root)
    if pulled.returncode != 0:
        err.print(f"[red]git pull failed:[/] {pulled.stderr.strip()}")
        raise typer.Exit(1)
    after = _git(["rev-parse", "--short", "HEAD"], root).stdout.strip()
    if before == after:
        err.print(f"Already up to date ({after}).")
        return
    with err.status("Refreshing the pixi environment…"):
        installed = subprocess.run(
            ["pixi", "install", "--manifest-path", str(root / "pixi.toml")],
            capture_output=True, text=True, timeout=900,
        )
    if installed.returncode != 0:
        err.print(f"[red]pixi install failed:[/] {installed.stderr.strip()[-500:]}")
        raise typer.Exit(1)
    err.print(f"[green]Updated[/] {before} → {after}. Run [bold]wbcheck --version[/] to confirm.")


def _doctor_rows() -> list[tuple[str, bool | None, str]]:
    """(check, ok, detail) rows; ok None means optional and not set up."""
    import os
    import shutil
    import sys
    import urllib.request

    rows: list[tuple[str, bool | None, str]] = [
        ("wbcheck", True, f"v{__version__} at {INSTALL_ROOT}"),
        ("python", True, sys.version.split()[0]),
    ]
    rows.append(("git", bool(shutil.which("git")), "needed to check git URLs, --blame, links, update"))

    if shutil.which("gh"):
        auth = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True)
        rows.append(("gh (issues)", auth.returncode == 0,
                     "logged in" if auth.returncode == 0 else "run `gh auth login`"))
    else:
        rows.append(("gh (issues)", None, "install from https://cli.github.com to file issues"))

    rows.append(("quarto (--html/--pdf)", True if shutil.which("quarto") else None,
                 "found" if shutil.which("quarto") else "optional: https://quarto.org"))

    editor = os.environ.get("VISUAL") or os.environ.get("EDITOR")
    rows.append(("editor (tui o, fix)", True if editor else None,
                 editor or "set $EDITOR (e.g. nvim); falls back to vi"))

    rows.append(("claude backend", True if os.environ.get("ANTHROPIC_API_KEY") else None,
                 "ANTHROPIC_API_KEY set" if os.environ.get("ANTHROPIC_API_KEY")
                 else "optional: set ANTHROPIC_API_KEY for `review --backend claude`"))

    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=1) as resp:
            models = [m.get("name", "") for m in json.loads(resp.read()).get("models", [])]
        from checker.ai_review import DEFAULT_MODELS

        wanted = DEFAULT_MODELS["ollama"]
        have = wanted in models
        rows.append(("ollama backend", have,
                     f"server up, {wanted} pulled" if have
                     else f"server up; pull a model: `ollama pull {wanted}`"))
    except Exception:  # noqa: BLE001 -- any failure means "not running"
        rows.append(("ollama backend", None, "optional: `ollama serve` for local AI review"))
    return rows


@app.command()
def explain(
    code: Annotated[str, typer.Argument(help="A rule code (WB403, ai208) or name (objectives-not-assessed).")],
    json_out: Annotated[bool, typer.Option("--json", help="Output the rule explanation as JSON.")] = False,
) -> None:
    """Explain a rule: what it checks, why, what to do, when to keep the content, its limits, and sources.

    Works offline, with no lesson or saved results needed.
    """
    from dataclasses import asdict

    from checker.help import render_text, resolve, rule_help, suggestions

    rule = resolve(code)
    if rule is None:
        close = suggestions(code)
        hint = f" Did you mean {', '.join(close)}?" if close else ""
        err.print(f"[red]no rule `{code}`[/].{hint} [dim]List them with `wbcheck rules`.[/]", highlight=False)
        raise typer.Exit(2)
    h = rule_help(rule.code)
    assert h is not None
    if json_out:
        payload = {
            **asdict(h.rule),
            "fix": h.fix,
            "sources": [asdict(s) for s in h.sources],
        }
        sys.stdout.write(json.dumps(payload, indent=2) + "\n")
        return
    typer.echo(render_text(h))


@app.command()
def rules(
    search: Annotated[str | None, typer.Option("--search", "-s", help="Only rules mentioning this text.")] = None,
    topic: Annotated[
        str | None,
        typer.Option(help="Only one topic: metadata, structure, accessibility, pedagogy, prose, "
                     "supporting-material, operations."),
    ] = None,
    json_out: Annotated[bool, typer.Option("--json", help="Output matching rules as a JSON array.")] = False,
) -> None:
    """List the rules: code, default severity, topic, title. `wbcheck explain CODE` for one in full."""
    from checker.fix import fix_capability
    from checker.help import search as search_rules

    try:
        found = search_rules(search, topic)
    except ValueError as exc:
        err.print(f"[red]{exc}[/]", highlight=False)
        raise typer.Exit(2) from exc
    if not found:
        err.print("no rules match", highlight=False)
        raise typer.Exit(1)
    if json_out:
        payload = [
            {
                "code": r.code,
                "name": r.name,
                "default_severity": r.default_severity,
                "topic": r.topic,
                "authority": r.authority,
                "detection": r.detection,
                "fix": fix_capability(r.code),
                "title": r.title,
            }
            for r in found
        ]
        sys.stdout.write(json.dumps(payload, indent=2) + "\n")
        return
    for r in found:
        typer.echo(f"{r.code}  {r.default_severity:<7}  {r.topic:<19}  {r.title}")


@app.command()
def doctor(
    json_out: Annotated[bool, typer.Option("--json", help="Output doctor checks as a JSON array.")] = False,
) -> None:
    """Check what's installed and which optional features are ready."""
    from rich.table import Table

    rows = _doctor_rows()
    if json_out:
        payload = [{"check": name, "ok": ok, "detail": detail} for name, ok, detail in rows]
        sys.stdout.write(json.dumps(payload, indent=2) + "\n")
    else:
        table = Table(show_header=False, box=None, padding=(0, 1))
        for name, ok, detail in rows:
            mark = "[green]✔[/]" if ok else ("[red]✖[/]" if ok is False else "[dim]–[/]")
            table.add_row(mark, name, Text(detail, style="dim"))
        Console().print(table)
    if any(name in ("wbcheck", "python", "git") and ok is False for name, ok, _ in rows):
        raise typer.Exit(1)


def main() -> None:
    """Console-script entry point."""
    app()


if __name__ == "__main__":
    sys.exit(main())
