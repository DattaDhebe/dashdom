class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "1.8.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.8.0/dashdom-1.8.0-aarch64-apple-darwin.tar.gz"
      sha256 "5e5a7f1b3a03faf839276be02216dceb3386f3beaa7c6230fb509bc035917a08"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.8.0/dashdom-1.8.0-x86_64-apple-darwin.tar.gz"
      sha256 "eb117a0b6737006d35b603508226e6f64f606e6ff228a6fc3cebd8fb0d1e5add"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.8.0/dashdom-1.8.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "bee639ad80aed3851aa0f8fd6c49e64bb1026f77b80f2c0a7161fd4f89850c15"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.8.0/dashdom-1.8.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "f423bab7a55c31cee20c2da90f542968a7d4e9cba62a1a451b25d277e96466fe"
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
