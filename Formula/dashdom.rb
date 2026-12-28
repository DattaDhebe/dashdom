class Dashdom < Formula
  desc "Standalone headless browser for AI agents with a local MCP server"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "0.3.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.3.0/dashdom-0.3.0-aarch64-apple-darwin.tar.gz"
      sha256 "d9a9de9b4f0592d431e43e30fe6ea1881c56a91cd2c4cbfc720227dfddaa860b"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.3.0/dashdom-0.3.0-x86_64-apple-darwin.tar.gz"
      sha256 "56d617e52b980492a9abdc012d0ff1086dcaf7ca0d56225ea646076801faa274"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.3.0/dashdom-0.3.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "14242f051dbada713ba6e7fef5a97529271f2374fc299ca654601391ba0c8c59"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.3.0/dashdom-0.3.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "31fdaf40cbeea0089ee530f653fe3373f28370c2df2619cfd516cbda503838a0"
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
