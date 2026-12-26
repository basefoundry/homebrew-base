class Base < Formula
  desc "Workspace bootstrap and project environment orchestration tool"
  homepage "https://github.com/basefoundry/base"
  url "https://github.com/basefoundry/base/archive/refs/tags/v1.11.0.tar.gz"
  sha256 "ca08d0d3b951a4d31511a22f3783fd08b9cc828ce1606f40b215c82f58943fcc"
  license "Apache-2.0"
  head "https://github.com/basefoundry/base.git", branch: "main"

  bottle do
    root_url "https://github.com/basefoundry/homebrew-base/releases/download/base-v1.11.0"
    sha256 cellar: :any_skip_relocation, arm64_sequoia: "25e532cb0146102eb700062c33aea85b67f0dea19f1840d7d05590daa35fdbbd"
    sha256 cellar: :any_skip_relocation, sequoia:       "bbffe9bad93052e3685c818469863b3b1b292b4e799471063481963e560e8e21"
  end

  depends_on "base-bash-libs"
  depends_on "bash"
  depends_on "python@3.13"

  def install
    stable_base_home = opt_libexec

    inreplace "bin/basectl",
              /^basectl_base_home\(\) \{.*?^\}/m,
              <<~EOS
                basectl_base_home() {
                    printf '%s\\n' "#{stable_base_home}"
                }
              EOS

    inreplace "bin/base-wrapper",
              /^base_wrapper_base_home\(\) \{.*?^\}/m,
              <<~EOS
                base_wrapper_base_home() {
                    printf '%s\\n' "#{stable_base_home}"
                }
              EOS

    libexec.install Dir["*"]
    bin.install_symlink libexec/"bin/basectl"
    bin.install_symlink libexec/"bin/base-wrapper"
    bash_completion.install_symlink libexec/"lib/shell/completions/basectl_completion.sh" => "basectl"
    zsh_completion.install_symlink libexec/"lib/shell/completions/basectl_completion.zsh" => "_basectl"
  end

  def caveats
    <<~EOS
      Finish Base setup with:
        basectl setup
        basectl update-profile
        exec "$SHELL" -l

      When installed through Homebrew, update Base with:
        brew upgrade --no-ask basefoundry/base/base
    EOS
  end

  test do
    assert_match version.to_s, shell_output("#{bin}/basectl --version")
    assert_path_exists libexec/"lib/shell/completions/basectl_completion.sh"
    assert_path_exists libexec/"lib/shell/completions/basectl_completion.zsh"
    assert_path_exists bash_completion/"basectl"
    assert_path_exists zsh_completion/"_basectl"

    bash = formula_opt_bin("bash")/"bash"
    bash_libs_dir = formula_opt_libexec("base-bash-libs")/"lib/bash"
    assert_path_exists bash_libs_dir/"std/lib_std.sh"

    (testpath/"bash-libs-dir.sh").write <<~EOS
      BASE_HOME="#{libexec}"
      source "#{libexec}/base_init.sh"
      printf '%s\\n' "$BASE_BASH_LIBS_DIR"
    EOS

    assert_equal "#{bash_libs_dir}\n",
                 shell_output("env -u BASE_HOME -u BASE_BASH_LIBS_DIR #{bash} #{testpath}/bash-libs-dir.sh")
  end
end
