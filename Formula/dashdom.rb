class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "1.0.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.0.0/dashdom-1.0.0-aarch64-apple-darwin.tar.gz"
      sha256 "86a250e4fc1fcd95a59760b4752a6d9e5ee83fb4943855919538ea3e520f7a28"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.0.0/dashdom-1.0.0-x86_64-apple-darwin.tar.gz"
      sha256 "aad5c9071a703932471f9a6efc4f07da1e7dec8b649a2d55b23e3cb994e53567"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.0.0/dashdom-1.0.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "4a5bfe1a6a7dd744da492b54c795dfc6ffad1ab33c9b7303d892df63006fc50c"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.0.0/dashdom-1.0.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "e73831fdfd0516430ae22473779a71081f4f5c2c180c94324ec9bd7d3c773460"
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
