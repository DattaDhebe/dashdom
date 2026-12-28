class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "0.7.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.7.0/dashdom-0.7.0-aarch64-apple-darwin.tar.gz"
      sha256 "8e105313630d7d933cf1c69c7f983c05572cc76641a26425d4e1ef1a826412e1"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.7.0/dashdom-0.7.0-x86_64-apple-darwin.tar.gz"
      sha256 "123d8a68a5faa917b6137dc2de2a7fcbc29ba4e082809a16df575b32593d2381"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.7.0/dashdom-0.7.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "a180e861ce524ebaba679e8a9cf3021fa83b94f06f5afb44be9e6d8406c9f086"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.7.0/dashdom-0.7.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "5a2c86307f7bd083e7d2e2ef3b1959e0ba320aa0ba2d2e5906305785815701cd"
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
