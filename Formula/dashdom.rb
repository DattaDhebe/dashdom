class Dashdom < Formula
  desc "Standalone headless browser for AI agents with a local MCP server"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "0.2.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.2.0/dashdom-0.2.0-aarch64-apple-darwin.tar.gz"
      sha256 "f70f407195e5e5ae9fe71559d48205aa4d835b73fdb29d952b8599aedcf10f03"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.2.0/dashdom-0.2.0-x86_64-apple-darwin.tar.gz"
      sha256 "c8e0853cf5a32bd6970fbdd67855df9bef1d572a9ee42e15dde6f2ec86d4c2b4"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.2.0/dashdom-0.2.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "47b215383002dc12915124eedee29a77e06a5a6258cd338b3207bc92bbafa51f"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.2.0/dashdom-0.2.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "2f7f4cfa3712514440906353290b2161e3e86b4f002536d6b99825f0b8695313"
    end
  end

  def install
    bin.install "dashdom"
    doc.install "README.md", "THIRD-PARTY-NOTICES.txt"
  end

  test do
    assert_equal "dashdom #{version}", shell_output("#{bin}/dashdom --version").strip
  end
end
