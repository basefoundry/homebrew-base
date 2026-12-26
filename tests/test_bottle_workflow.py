from __future__ import annotations

import re
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]


class BottleWorkflowTests(unittest.TestCase):
    def test_bottle_workflow_builds_uploads_and_merges_bottles(self) -> None:
        workflow = REPO_ROOT / ".github" / "workflows" / "build-bottles.yml"
        content = workflow.read_text(encoding="utf-8")

        self.assertIn("workflow_dispatch:", content)
        self.assertIn("macos-15-intel", content)
        self.assertIn("macos-15", content)
        self.assertIn('default_branch="${{ github.event.repository.default_branch }}"', content)
        self.assertIn("+refs/heads/${default_branch}:refs/remotes/origin/${default_branch}", content)
        self.assertIn("symbolic-ref", content)
        self.assertIn('refs/remotes/origin/HEAD', content)
        self.assertIn("brew install --build-bottle basefoundry/base/base-bash-libs", content)
        self.assertIn('bash_path="$(brew --prefix bash)/bin/bash"', content)
        self.assertIn('libs_prefix="$(brew --prefix basefoundry/base/base-bash-libs)"', content)
        self.assertIn('source "$1/libexec/lib/bash/std/lib_std.sh"', content)
        self.assertIn("brew install --build-bottle basefoundry/base/base", content)
        self.assertIn("brew --prefix basefoundry/base/base", content)
        self.assertIn('"$basectl_path" --version', content)
        self.assertIn("brew bottle --json --root-url", content)
        self.assertIn("basefoundry/base/base-bash-libs", content)
        self.assertIn("for path in *.bottle*.tar.gz *.bottle*.json; do", content)
        self.assertNotIn("for path in *.bottle.* *.json; do", content)
        self.assertIn("remote_filename = tag.fetch(\"filename\")", content)
        self.assertIn("local_filename = tag.fetch(\"local_filename\")", content)
        self.assertIn("FileUtils.mv(local_filename, remote_filename)", content)
        self.assertIn("python3 tools/publish_base_bottles.py", content)
        self.assertIn('"build_commit": os.environ["GITHUB_SHA"]', content)
        self.assertIn("base-bottle-publication-inputs", content)
        self.assertNotIn("gh release create", content)
        self.assertNotIn("gh release upload", content)
        self.assertIn("Verify local bottle installation", content)
        self.assertNotIn("--clobber", content)
        self.assertIn("brew bottle --merge --write --no-commit", content)
        self.assertIn("brew --repo basefoundry/base", content)
        self.assertIn('"$tap_path/Formula/base.rb" Formula/base.rb', content)
        self.assertIn('"$tap_path/Formula/base-bash-libs.rb" Formula/base-bash-libs.rb', content)
        self.assertIn("git add Formula/base.rb Formula/base-bash-libs.rb", content)
        self.assertIn("github.ref_name == 'main'", content)
        self.assertIn("url_version=", content)
        self.assertIn("Unable to read Formula/base.rb version from version line or URL", content)

    def test_readme_documents_bottle_release_flow(self) -> None:
        readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

        self.assertIn("Build Bottles", readme)
        self.assertIn("base-vX.Y.Z", readme)
        self.assertIn("base-bash-libs", readme)
        self.assertIn("remove its old", readme)
        self.assertIn("bottle do", readme)
        self.assertIn("brew trust basefoundry/base", readme)
        self.assertIn("brew install --force-bottle basefoundry/base/base", readme)
        self.assertIn("brew upgrade --no-ask basefoundry/base/base", readme)

    def test_generated_bottle_artifacts_are_ignored(self) -> None:
        ignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")

        self.assertIn("*.bottle*.tar.gz", ignore)
        self.assertIn("*.bottle.json", ignore)
        self.assertIn("bottle-output/", ignore)

    def test_formula_omits_redundant_explicit_version(self) -> None:
        formula = (REPO_ROOT / "Formula" / "base.rb").read_text(encoding="utf-8")

        self.assertIn('url "https://github.com/basefoundry/base/archive/refs/tags/v', formula)
        self.assertNotRegex(formula, re.compile(r"^[ \t]*version ", re.MULTILINE))

    def test_formula_installs_shell_completions(self) -> None:
        formula = (REPO_ROOT / "Formula" / "base.rb").read_text(encoding="utf-8")

        self.assertIn(
            'bash_completion.install_symlink libexec/"lib/shell/completions/basectl_completion.sh" => "basectl"',
            formula,
        )
        self.assertIn(
            'zsh_completion.install_symlink libexec/"lib/shell/completions/basectl_completion.zsh" => "_basectl"',
            formula,
        )

    def test_formula_test_checks_base_managed_completion_sources(self) -> None:
        formula = (REPO_ROOT / "Formula" / "base.rb").read_text(encoding="utf-8")

        self.assertIn(
            'assert_path_exists libexec/"lib/shell/completions/basectl_completion.sh"',
            formula,
        )
        self.assertIn(
            'assert_path_exists libexec/"lib/shell/completions/basectl_completion.zsh"',
            formula,
        )

    def test_formula_uses_versioned_base_release_without_revision(self) -> None:
        formula = (REPO_ROOT / "Formula" / "base.rb").read_text(encoding="utf-8")

        self.assertRegex(
            formula,
            re.compile(
                r'^  url "https://github\.com/basefoundry/base/archive/refs/tags/'
                r'v\d+\.\d+\.\d+\.tar\.gz"$',
                re.MULTILINE,
            ),
        )
        self.assertNotRegex(formula, re.compile(r"^[ \t]*revision ", re.MULTILINE))

    def test_base_formula_tracks_current_release_and_license_boundary(self) -> None:
        formula = (REPO_ROOT / "Formula" / "base.rb").read_text(encoding="utf-8")

        self.assertIn(
            'url "https://github.com/basefoundry/base/archive/refs/tags/v1.11.0.tar.gz"',
            formula,
        )
        self.assertIn(
            'sha256 "ca08d0d3b951a4d31511a22f3783fd08b9cc828ce1606f40b215c82f58943fcc"',
            formula,
        )
        self.assertIn('license "Apache-2.0"', formula)
        self.assertNotIn('base-v1.8.0', formula)

    def test_base_formula_depends_on_base_bash_libs(self) -> None:
        formula = (REPO_ROOT / "Formula" / "base.rb").read_text(encoding="utf-8")

        self.assertIn('depends_on "base-bash-libs"', formula)
        self.assertIn('formula_opt_libexec("base-bash-libs")/"lib/bash"', formula)
        self.assertIn('BASE_BASH_LIBS_DIR', formula)

    def test_formula_head_branches_use_main(self) -> None:
        base_formula = (REPO_ROOT / "Formula" / "base.rb").read_text(encoding="utf-8")
        libs_formula = (REPO_ROOT / "Formula" / "base-bash-libs.rb").read_text(encoding="utf-8")

        self.assertIn('head "https://github.com/basefoundry/base.git", branch: "main"', base_formula)
        self.assertIn(
            'head "https://github.com/basefoundry/base-bash-libs.git", branch: "main"',
            libs_formula,
        )

    def test_base_formula_caveats_use_no_ask_upgrade(self) -> None:
        formula = (REPO_ROOT / "Formula" / "base.rb").read_text(encoding="utf-8")

        self.assertIn("brew upgrade --no-ask basefoundry/base/base", formula)


if __name__ == "__main__":
    unittest.main()
