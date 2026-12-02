from __future__ import annotations

import unittest

from auto_developer.audit import IndependentAuditRunner


class TestAudit14PromptSubstitution(unittest.TestCase):
    """AUDIT-14 (AUD-1020): 監査の依頼を1回の置き換えで組み立て、中身を再解釈しない。"""

    def setUp(self) -> None:
        self.runner = IndependentAuditRunner()

    def test_single_pass_substitution_preserves_placeholders_and_headings_with_chunks_and_oos(self) -> None:
        """SPEC・差分・範囲外パス・他チャンクパスに {spec_content}/{git_diff}/--- GIT DIFF --- が含まれても再置換や誤挿入されない。"""
        spec_content = (
            "# Spec\n"
            "SPEC_MARKER_1\n"
            "literal {git_diff} and {spec_content}\n"
            "--- GIT DIFF ---\n"
            "SPEC_MARKER_2\n"
        )
        git_diff = (
            "diff --git a/src/a.py b/src/a.py\n"
            "+DIFF_MARKER_1\n"
            "+text = '{spec_content} {git_diff}'\n"
            "+# --- GIT DIFF ---\n"
        )
        oos_paths = [
            "docs/{git_diff}/notes.md",
            "docs/{spec_content}/readme.md",
            "docs/--- GIT DIFF ---/extra.md",
        ]
        other_chunk_paths = [
            "src/{git_diff}/mod.py",
            "src/{spec_content}/util.py",
            "src/--- GIT DIFF ---/helper.py",
        ]

        prompt = self.runner.build_audit_prompt(
            spec_content=spec_content,
            git_diff=git_diff,
            chunk_index=1,
            total_chunks=2,
            other_chunk_files=other_chunk_paths,
            out_of_scope_files=oos_paths,
        )

        # 各入力がそのまま1回だけ現れること
        self.assertEqual(prompt.count(spec_content), 1)
        self.assertEqual(prompt.count(git_diff), 1)
        self.assertEqual(prompt.count("DIFF_MARKER_1"), 1)
        self.assertEqual(prompt.count("SPEC_MARKER_1"), 1)
        self.assertEqual(prompt.count("SPEC_MARKER_2"), 1)
        for p in oos_paths:
            self.assertEqual(prompt.count(f"- {p}"), 1)
        for p in other_chunk_paths:
            self.assertEqual(prompt.count(f"- {p}"), 1)

        # 節の順序: SPEC.md -> OUT-OF-SCOPE CHANGES -> AUDIT CHUNK CONTEXT -> テンプレートの GIT DIFF
        spec_idx = prompt.index("--- SPEC.md ---")
        oos_idx = prompt.index("--- OUT-OF-SCOPE CHANGES ---")
        chunk_idx = prompt.index("--- AUDIT CHUNK CONTEXT ---")
        # テンプレート本来の --- GIT DIFF --- は git_diff の直前にある
        template_git_diff_idx = prompt.index(f"--- GIT DIFF ---\n{git_diff}")

        self.assertLess(spec_idx, oos_idx)
        self.assertLess(oos_idx, chunk_idx)
        self.assertLess(chunk_idx, template_git_diff_idx)

        # 範囲外の節に他チャンクの見出しが混入していないこと
        oos_section = prompt[oos_idx:chunk_idx]
        for p in oos_paths:
            self.assertIn(f"- {p}", oos_section)
        self.assertNotIn("--- AUDIT CHUNK CONTEXT ---", oos_section)

        # チャンク節に他チャンクパスが入っていること
        chunk_section = prompt[chunk_idx:template_git_diff_idx]
        for p in other_chunk_paths:
            self.assertIn(f"- {p}", chunk_section)

    def test_single_pass_substitution_without_chunks_and_without_oos(self) -> None:
        """チャンクなし・範囲外なしの場合も SPEC や差分内のプレースホルダが置換されないこと。"""
        spec_content = "SPEC_ONLY: {git_diff} and {spec_content} and --- GIT DIFF ---"
        git_diff = "DIFF_ONLY: {spec_content} and {git_diff} and --- GIT DIFF ---"

        prompt = self.runner.build_audit_prompt(
            spec_content=spec_content,
            git_diff=git_diff,
        )

        self.assertNotIn("--- OUT-OF-SCOPE CHANGES ---", prompt)
        self.assertNotIn("--- AUDIT CHUNK CONTEXT ---", prompt)
        self.assertEqual(prompt.count(spec_content), 1)
        self.assertEqual(prompt.count(git_diff), 1)
        self.assertEqual(prompt.count("DIFF_ONLY:"), 1)
        self.assertEqual(prompt.count("SPEC_ONLY:"), 1)

        spec_idx = prompt.index("--- SPEC.md ---")
        template_git_diff_idx = prompt.index(f"--- GIT DIFF ---\n{git_diff}")
        self.assertLess(spec_idx, template_git_diff_idx)

    def test_single_pass_substitution_with_oos_only_no_chunks(self) -> None:
        """範囲外のみ（チャンクなし）でもパス中のプレースホルダが置換されないこと。"""
        spec_content = "SPEC_BODY {git_diff}"
        git_diff = "DIFF_BODY {spec_content}"
        oos_paths = ["a/{git_diff}.py", "b/{spec_content}.py"]

        prompt = self.runner.build_audit_prompt(
            spec_content=spec_content,
            git_diff=git_diff,
            out_of_scope_files=oos_paths,
        )

        self.assertIn("--- OUT-OF-SCOPE CHANGES ---", prompt)
        self.assertNotIn("--- AUDIT CHUNK CONTEXT ---", prompt)
        self.assertEqual(prompt.count(spec_content), 1)
        self.assertEqual(prompt.count(git_diff), 1)
        self.assertEqual(prompt.count("DIFF_BODY"), 1)
        for p in oos_paths:
            self.assertEqual(prompt.count(f"- {p}"), 1)

        oos_idx = prompt.index("--- OUT-OF-SCOPE CHANGES ---")
        template_git_diff_idx = prompt.index(f"--- GIT DIFF ---\n{git_diff}")
        self.assertLess(oos_idx, template_git_diff_idx)


if __name__ == "__main__":
    unittest.main()
