class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "1.5.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.5.0/dashdom-1.5.0-aarch64-apple-darwin.tar.gz"
      sha256 "a63143d9de897e8ac9272867ae432f17e8ff3740b55bdc2d515145fda7ba6afb"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.5.0/dashdom-1.5.0-x86_64-apple-darwin.tar.gz"
      sha256 "19d43ad345f4ec1f3a0a309de208f6c4bcedd5277ad59ae699d915d2d2872845"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.5.0/dashdom-1.5.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "98afc6f5a31df397c3af58c7fea383466a3e85888eb31a490ab58f27de0d69f8"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.5.0/dashdom-1.5.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "8d1bdc1438a4bb83d7c3dd712a742f8a81f6019355215ca616e47b13e532e84b"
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
