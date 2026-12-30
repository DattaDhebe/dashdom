class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "1.6.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.6.0/dashdom-1.6.0-aarch64-apple-darwin.tar.gz"
      sha256 "c495a2388c8ff46dd3226dc30f037f4943db811a789cdc8a15deab920734cfd5"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.6.0/dashdom-1.6.0-x86_64-apple-darwin.tar.gz"
      sha256 "7f62495184a754cf3701af6ac274d49c8c44deb78655d7dd22cb20b3b417c632"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.6.0/dashdom-1.6.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "6ef9b29dc8478e791204e29dbcfcd84a5a610a999ea278a4b6fef92a6ec705ab"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.6.0/dashdom-1.6.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "6c83fcf5ca7944c276503a195933059408a1481ac809f57c01ac4e64e0eea5cf"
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
