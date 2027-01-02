class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "2.2.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0-aarch64-apple-darwin.tar.gz"
      sha256 "1a46ec55661824311e807fc5d74819003ad4453467b188007a26bac485923008"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0-x86_64-apple-darwin.tar.gz"
      sha256 "0d3eb98b89520a1ef9d690b350b06c850af1545a96145b04b0f18c6334456fca"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "a1790137a82e60b651387e0bfb94b91ce395c8edf2817be13c156031de9b87be"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.2.0/dashdom-2.2.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "3858f076e5420a667964221dbd9ee50551fae8753a3c4ea1d7a21925b1270909"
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
