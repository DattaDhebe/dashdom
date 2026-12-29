class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "1.4.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.4.0/dashdom-1.4.0-aarch64-apple-darwin.tar.gz"
      sha256 "28dd5ba225eafe8124f4793930e08e78742658af5b2d9869fc0fa9d5f44b4784"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.4.0/dashdom-1.4.0-x86_64-apple-darwin.tar.gz"
      sha256 "481ee8ac7ac95753cf2e62b59ffbeb0ee5da75ed09c63684fc1ff168a1903afe"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.4.0/dashdom-1.4.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "fab99c97442c5da1bfb82b2563ce6bcf04bc782af98d1873b7c74f372a6a6476"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.4.0/dashdom-1.4.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "6c85b8d508eeaa7e0c2b53fb5501596c8f753c3d093e975287ecb8a5e93a8ec2"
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
