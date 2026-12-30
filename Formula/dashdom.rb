class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "1.7.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.7.0/dashdom-1.7.0-aarch64-apple-darwin.tar.gz"
      sha256 "ac5d4e810308c938c096b487b7c58a64fa1263c5b36fb595cc7140e13dd34e0b"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.7.0/dashdom-1.7.0-x86_64-apple-darwin.tar.gz"
      sha256 "a5acd42347ad0871d1b1f6a83a5e923dd97ef9bc59aaa8a46a766ba800f98edd"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.7.0/dashdom-1.7.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "4a99e9accf8f25ea3800c31e74776c34cb105e47182ccf89248f07f9943d7282"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.7.0/dashdom-1.7.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "86b14efb813f79c26acc31acb5332fb4120d8f299aca4c48e50a3ec0f5c19175"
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
