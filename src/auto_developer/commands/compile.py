"""auto-dev のコマンドの処理（cli.main から移した）。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def run_compile(args: argparse.Namespace) -> int:
    """compile サブコマンドの処理（文脈を作る前に処理するので、引数だけを受け取る）。"""
    from auto_developer.compiler import (
        anchor_source_range,
        check_ir_file,
        emit_ir_drafts,
        format_anchor_text,
        format_outline_text,
        outline_design_file,
    )
    from auto_developer.impact import analyze_ir_impact, format_impact_text

    selected_modes = [
        name
        for name, val in (
            ("--check", args.check),
            ("--outline", args.outline),
            ("--emit", args.emit),
            ("--anchor", args.anchor),
            ("--impact", args.impact),
        )
        if val is not None
    ]
    if len(selected_modes) > 1:
        print(
            f"ERROR: {' and '.join(selected_modes)} cannot be used together.",
            file=sys.stderr,
        )
        return 2
    if len(selected_modes) == 0:
        print(
            "ERROR: --check <IR_JSON>, --outline <DESIGN_MD>, --emit <IR_JSON>, --anchor <PATH:START-END>, or --impact <IR_JSON> is required.",
            file=sys.stderr,
        )
        return 2

    work_dir = args.work_dir.resolve()
    if args.impact is not None:
        ir_path = args.impact if args.impact.is_absolute() else (work_dir / args.impact)
        exit_code, payload, issues, error_msg = analyze_ir_impact(ir_path, work_dir=work_dir)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        elif error_msg is not None:
            print(f"ERROR: {error_msg}", file=sys.stderr)
        elif exit_code != 0:
            for issue in issues:
                print(issue.format_line())
        else:
            for line in format_impact_text(payload):
                print(line)
        return exit_code

    if args.anchor is not None:
        exit_code, payload, error_msg = anchor_source_range(args.anchor, work_dir=work_dir)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        elif error_msg is not None:
            print(f"ERROR: {error_msg}", file=sys.stderr)
        else:
            print(format_anchor_text(payload))
        return exit_code

    if args.outline is not None:
        doc_path = args.outline if args.outline.is_absolute() else (work_dir / args.outline)
        exit_code, payload, error_msg = outline_design_file(doc_path, work_dir=work_dir)
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        elif error_msg is not None:
            print(f"ERROR: {error_msg}", file=sys.stderr)
        else:
            for line in format_outline_text(payload):
                print(line)
        return exit_code

    spec_arg: Path | None = getattr(args, "spec", None)
    resolved_spec: Path | None = None
    if spec_arg is not None:
        resolved_spec = spec_arg if spec_arg.is_absolute() else (work_dir / spec_arg)

    if args.emit is not None:
        ir_path = args.emit if args.emit.is_absolute() else (work_dir / args.emit)
        exit_code, payload, issues, error_msg = emit_ir_drafts(
            ir_path,
            work_dir=work_dir,
            out_dir=args.out_dir,
            spec_path=resolved_spec,
            lang=args.lang,
            force=bool(args.force),
        )
        if args.json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        elif error_msg is not None:
            print(f"ERROR: {error_msg}", file=sys.stderr)
        elif exit_code != 0:
            for issue in issues:
                print(issue.format_line())
        else:
            for written in payload.get("files", []):
                print(written)
        return exit_code

    ir_path = args.check if args.check.is_absolute() else (work_dir / args.check)
    exit_code, payload, issues = check_ir_file(ir_path, work_dir=work_dir, spec_path=resolved_spec)
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        if issues:
            for issue in issues:
                print(issue.format_line())
        else:
            print(f"OK: {ir_path}")
    return exit_code
