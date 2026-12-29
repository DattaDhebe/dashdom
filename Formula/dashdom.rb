class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "1.3.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.3.0/dashdom-1.3.0-aarch64-apple-darwin.tar.gz"
      sha256 "763e308856811f183b91998865ba6ab364883817d95fd7c8f3e194ddabc0eee5"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.3.0/dashdom-1.3.0-x86_64-apple-darwin.tar.gz"
      sha256 "a949c5558fd99aece41d1cb051ccefc03157ab5b0a873f271a3a7d269369237f"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.3.0/dashdom-1.3.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "d5cb9902d3d75d93d4b8add1983339861c8bc7bbe72de040ab61304744ed2eff"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.3.0/dashdom-1.3.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "4700e0f31250e203c3be41438a1b1311e33b2acee2d5e3de59ac7a46c6e90604"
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
