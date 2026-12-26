class BaseBashLibs < Formula
  desc "Reusable Bash libraries extracted from Base"
  homepage "https://github.com/basefoundry/base-bash-libs"
  url "https://github.com/basefoundry/base-bash-libs/releases/download/v2.2.2/base-bash-libs-v2.2.2.tar.gz"
  sha256 "cc2f3edab61435dfe0dbc8767613d979ae9ac0c450f90a9d9814c961c652861e"
  license "Apache-2.0"
  head "https://github.com/basefoundry/base-bash-libs.git", branch: "main"

  bottle do
    root_url "https://github.com/basefoundry/homebrew-base/releases/download/base-v1.11.0"
    rebuild 1
    sha256 cellar: :any_skip_relocation, arm64_sequoia: "4c00059de9c4018f20afda16e29d4cc445e329a0b39cc61b4f8710718bcdce19"
    sha256 cellar: :any_skip_relocation, sequoia:       "0f3849e11eb80b9faeff1cc66731bb347e3f5106a1338f5d6af9fee8c0ec214b"
  end

  depends_on "bash"

  def install
    bin.install "bin/base-bash"
    libexec.install "lib"
    libexec.install "VERSION"
    pkgshare.install "docs"
  end

  def caveats
    <<~EOS
      Source the Bash stdlib with:
        source "#{opt_libexec}/lib/bash/std/lib_std.sh"

      Companion libraries live under:
        #{opt_libexec}/lib/bash

      Run standalone scripts with the stdlib preloaded:
        #!/usr/bin/env base-bash
    EOS
  end

  test do
    assert_path_exists libexec/"lib/bash/std/lib_std.sh"
    assert_path_exists libexec/"lib/bash/file/lib_file.sh"
    assert_path_exists libexec/"lib/bash/git/lib_git.sh"
    assert_path_exists libexec/"lib/bash/gh/lib_gh.sh"
    assert_path_exists bin/"base-bash"
    assert_path_exists pkgshare/"docs"

    (testpath/"smoke.sh").write <<~EOS
      source "#{libexec}/lib/bash/std/lib_std.sh"
      base_std_import file/lib_file.sh git/lib_git.sh gh/lib_gh.sh
      printf '%s\\n' "$BASE_BASH_LIBS_VERSION" "$(type -t base_std_run)" "$(type -t base_file_update_file_section)" "$(type -t base_git_get_current_branch)" "$(type -t base_gh_run)"
    EOS

    bash = formula_opt_bin("bash")/"bash"
    assert_equal "2.2.2\nfunction\nfunction\nfunction\nfunction\n", shell_output("#{bash} #{testpath}/smoke.sh")

    (testpath/"launcher.sh").write <<~EOS
      #!/usr/bin/env base-bash

      base_std_import str/lib_str.sh

      main() {
        local value="  launcher  "
        base_str_trim value
        printf '%s\\n' "$BASE_BASH_LIBS_VERSION" "$BASE_BASH_LIBS_STDLIB_LOADED" "$value" "$#"
      }
    EOS
    chmod 0755, testpath/"launcher.sh"

    assert_equal "2.2.2\n1\nlauncher\n1\n", shell_output("PATH=#{bin}:$PATH #{testpath}/launcher.sh arg")
  end
end
