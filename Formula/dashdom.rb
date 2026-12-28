class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "0.6.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.6.0/dashdom-0.6.0-aarch64-apple-darwin.tar.gz"
      sha256 "fe28e9b7b43bc43b3ded85339f21db2bd373e004f5c74a6cc12277d88ee258fb"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.6.0/dashdom-0.6.0-x86_64-apple-darwin.tar.gz"
      sha256 "77b66bd13927223671c819bbda5360263679948fcb4066a0297c42c0fc12b0e5"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.6.0/dashdom-0.6.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "5043cc198f8c1889923f81884ba83e31fdbc78af4e485535ec54820eddfe5a47"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.6.0/dashdom-0.6.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "fcfa990f8d26c487c72f8147b28b5c62322714c3cd97715213368e5039533591"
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
