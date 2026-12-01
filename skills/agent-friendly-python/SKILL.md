---
name: agent-friendly-python
description: Design and review guidelines for Python code that AI agents (Maker, Checker, auditor) will read, change and verify. Use when designing new modules, splitting large ones, or reviewing a diff for structure.
---

# Agent-Friendly Python: Design Guidelines for Code That Agents Maintain

These guidelines come from splitting Auto Developer's own large modules (v0.12: a 3,400-line `cli.py` with a 2,100-line `main()`, a 1,700-line verifier class, a 670-line report method). Each rule below is backed by something that actually went wrong or nearly went wrong.

The goal is **not small files**. The goal is that **one job needs as little context as possible**: the code to change is easy to find, related code sits together, the same things are done the same way, and a change does not leak into unrelated behavior. Splitting into too many tiny files and abstractions costs agents as much as one huge file.

## When to Use

- Designing a new Python module, class or command in a project developed with Auto Developer.
- Splitting a large module, class or function (see "Refactoring with Auto Developer" below).
- As a Checker: reviewing a diff for structure, testability and hidden behavior changes.
- Pass it to both roles in `teams.json` (copy this folder into your repository first, then reference it with `path`), for example `"maker": {"skills": [{"name": "agent-friendly-python", "version": "1.0.0", "path": "skills/agent-friendly-python"}]}` and the same under `"checker"`.

## 1. Entry points stay thin

- A command-line entry point should only: parse arguments, build a context object, and call one handler per command. Keep argument definitions, templates and handlers apart.
- Pass the shared state (paths, collaborators such as a git wrapper or a reporter) as **one explicit context object** (a `@dataclass`), not as twenty local variables of a long function. A handler takes the context and unpacks only what it uses.
- The entry module is the **outermost layer**: nothing else imports it. Put helpers that several commands share in a lower module. If a handler needs something from the entry module, move that thing down; otherwise you get a circular import.
- Declare the names the entry module re-exports for users and tests in `__all__`. Linters remove imports they think are unused, and a re-export that exists only as an import silently disappears.

## 2. Every path returns, explicitly

- End `if / elif` chains that dispatch or classify with an `else`. If a branch cannot happen, say so with `raise AssertionError("unreachable: ...")`.
- Real case: a `recover` handler had `if action == "inspect" / "plan" / "apply"` with no `else`. Inside `main()` an unknown action silently fell through into the next command's code. It was unreachable only because of argparse `choices`, and nobody could see that from the code. Moving it into a function made the type checker report a missing return.
- Keep the type checker strict about returns (`mypy` with `disallow_untyped_defs`, `warn_return_any`). It finds this class of bug for free.

## 3. Long procedures are stages with an explicit state object

- Do not grow one function that carries many local variables from stage to stage and leaves early at many points (`return handle_failure(...)` in the middle of 700 lines). Such a function cannot be split without redesigning it.
- Instead, write one function per stage, and pass what moves between stages in a small state object. Each stage returns either "continue" or a final result, and one place decides what to do with it.
- Separate **computing a result** from **returning or reporting it**. A block that sometimes returns and sometimes falls through cannot be extracted safely.
- Report builders that append sections to a list of lines are easy to split: one method per section.

## 4. Environment-specific branches are their own functions

- Put the body of every `if sys.platform == ...` or backend branch (`sandbox-exec`, `bwrap`, ...) in its own function that can be called and tested on any OS.
- Real case: the macOS sandbox setup ran only on macOS. On a Linux test run it was never executed, so moving it could only be checked by comparing syntax trees and waiting for the macOS CI.
- Keep large text templates (sandbox profiles, generated scripts) as module-level constants or separate files, not as multi-line strings deep inside a method. Re-indenting a multi-line string changes its value, which makes moving the code risky.

## 5. Make code easy to replace in tests

`unittest.mock.patch("pkg.mod.name")` replaces `name` **in the namespace of `pkg.mod`**. Code that moves to another module no longer looks the name up there, so the patch stops having any effect. The test may still pass while testing nothing.

- Prefer passing dependencies in (arguments, the context object) over patching module globals.
- When you patch, patch **where the name is looked up**, and keep that place stable.
- Patching an object attribute (`pkg.mod.SomeClass.method`) or a standard-library attribute (`subprocess.run`) keeps working wherever the code moves. Patch the standard library directly (`patch("subprocess.run")`) rather than through a product module (`patch("pkg.mod.subprocess.run")`), which breaks when `pkg.mod` becomes a package.
- Do not use one module alias in a test both to call the entry point and as a patch target (`cli.main()` and `patch.object(cli, "helper")`). When the helper moves, the two uses need different modules.
- Do not fetch internals defensively with `getattr(module, "_reset_cache", None)`. If the name moves, you get `None`, nothing is reset, and nothing fails. Make such hooks public and import them directly.
- Default argument values are evaluated once, when the function is defined. Patching a module constant used as a default has no effect on the default; only code that reads the constant at call time sees the patch.

## 6. Names and layout

- Never give a product module a test-like name (`test_*.py`, `*_test.py`). Test discovery tools (and Auto Developer's Red-First and refactor checks) will treat it as a test. `red_test.py` had to become `candidate.py`.
- Group modules by responsibility (for example `commands/`, `audit/runner.py`, `audit/diff_chunks.py`), so that the module name tells an agent where to look. A package's `__init__.py` re-exports the public names, so callers do not need to know the inner layout.
- Constants used by only one part go with that part. Put a shared default (for example the default list of paths) with the code that uses it at call time, to avoid import cycles between sibling modules.

## 7. Size as a warning, not a rule

Rough thresholds that are worth a design look (not a CI failure; splitting only to satisfy a number makes things worse):

| Unit | Look at it | Review the design |
| --- | --- | --- |
| Function / method | 100 lines | 200 lines |
| Class | 400 lines | 800 lines |
| Module | 800 lines | 1,500 lines |

When something is over, ask which responsibility could move out, not how to cut it into pieces of the right length. Also watch circular imports, how often the file changes, and whether unrelated concerns are mixed.

## 8. Refactoring with Auto Developer

- Declare a behavior-preserving step by putting `Refactor:` in the step title in `PLAN.md` (not together with `Red:`). `auto-dev verify-step` then stops the step with `REFACTOR_CHECK_FAILED:` if tests are added, deleted or changed in meaning, or if a non-`.py` file (other than the plan file and `LESSONS.md`) changes. In tests, only where a product module is imported from may change: imports of product modules, the names bound to them, and the module part of patch-target strings. The rest of each test, including the last part of patch targets and expected strings, must stay the same.
- `auto-dev review-input` writes `refactor.json` for such steps: which functions, classes and methods were `moved` unchanged, `modified`, `added` or `removed`. As a Checker, skip logic review of `moved` definitions and focus on the others and on `module_level_changed` files.
- A block moved from inside a function into a new function shows up as `added` plus a `modified` original. As a Checker, compare the new function body with the block that disappeared from the original function in the diff; they should differ only in indentation and in how inputs arrive (parameters or a context object).
- Move first, change later. Do not fix or tidy code in the same step that moves it; write down what you found and fix it in a separate step with a failing test.

## Checklist for the Checker

- [ ] Does every dispatch or classification chain end with `else`, and does every path of a handler return a value?
- [ ] Is new shared state passed explicitly (arguments or a context object) rather than through module globals?
- [ ] Do the tests' patch targets point to where the name is looked up now? Did any test start fetching internals with `getattr(..., None)`?
- [ ] Is environment-specific code in its own function that can run in any test environment?
- [ ] Does any new product module have a test-like name?
- [ ] For `Refactor:` steps: are the `modified` and `added` entries in `refactor.json` explained by the move, with no behavior change (exception types, output text, call order, defaults)?
