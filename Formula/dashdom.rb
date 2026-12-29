class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "0.9.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.9.0/dashdom-0.9.0-aarch64-apple-darwin.tar.gz"
      sha256 "1a48534a65cb974145d3c43d00e8ab8b09d5615501f383142d7699a51e24bf3c"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.9.0/dashdom-0.9.0-x86_64-apple-darwin.tar.gz"
      sha256 "b708686c625514dc3b620e5cb169ee54fa5dcdf20d7285ffce4012b0ad53eec8"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.9.0/dashdom-0.9.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "b2d76512e438cbc385d03d6fa41d30f7fb90c45b1ade64989cec724c7e60efa5"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.9.0/dashdom-0.9.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "10c7856f2a71b8b048eef0801f892e4945144d471fed4e3211459d9e69d26233"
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
