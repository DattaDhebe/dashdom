class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "2.1.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.1.0/dashdom-2.1.0-aarch64-apple-darwin.tar.gz"
      sha256 "c2712cc92b7addd2b68273f8bfcc1313ada5fadeece2aeee6d27ab16861caa50"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.1.0/dashdom-2.1.0-x86_64-apple-darwin.tar.gz"
      sha256 "20eaf2d4bc9aa999217f49d5ffc7eb81171bfe194aeb3e98b4f77ce55019acdd"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.1.0/dashdom-2.1.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "9f301b0900afab670b0126b46a6942ad9fd87ce6cfd4766a19c5bc828f9ee7d0"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.1.0/dashdom-2.1.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "683588746fee8d6e6871ac0730f436f1b452a2a82e2b004c75e91b977dc04d78"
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
