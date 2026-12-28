class Dashdom < Formula
  desc "Standalone headless browser for AI agents with a local MCP server"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "0.4.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.4.0/dashdom-0.4.0-aarch64-apple-darwin.tar.gz"
      sha256 "a105adb4d33d92daaa8d03e3da576ffce28cab58653c4474d4e9873db6977803"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.4.0/dashdom-0.4.0-x86_64-apple-darwin.tar.gz"
      sha256 "8222fe430955a79638a68e27eaf129a8b82c9c09546f3390a9166c871c880c48"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.4.0/dashdom-0.4.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "bb7d27f66be3788cd07784332ee95239902132bcc963d241c2285b6143fd929d"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.4.0/dashdom-0.4.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "80ebc195473aab4dd76df79ac0b61f7ec2d169ce6ba63cfea51ebd59bedf3e9c"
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
