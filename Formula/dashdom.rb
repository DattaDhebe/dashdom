class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "2.0.2"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.0.2/dashdom-2.0.2-aarch64-apple-darwin.tar.gz"
      sha256 "834917c32b018f1db012ec07b20ddd61758ffe66b92508b7a77ee3a8f1bc4b4e"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.0.2/dashdom-2.0.2-x86_64-apple-darwin.tar.gz"
      sha256 "9c91e4e81b7b43427e20c65072a3bb20dbe8aaf67a29ceb285c7d1b2b3527434"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.0.2/dashdom-2.0.2-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "040f6c56054be1770c1188d0c5dbe72761df5c338995e920815f96228e9f520a"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.0.2/dashdom-2.0.2-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "d30ecaecb00cf3739ffce879f597aec9309e2daa19e2667b9fff34a4c565bd89"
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
