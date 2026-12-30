class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "1.9.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.9.0/dashdom-1.9.0-aarch64-apple-darwin.tar.gz"
      sha256 "194fb163edf0cb0b0094c1ebe4973ef98587e25d82b7b2aa7be48a97939f5999"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.9.0/dashdom-1.9.0-x86_64-apple-darwin.tar.gz"
      sha256 "3447493a60510a811dba70e321e7195d0906c4c033331fba528d629b27430520"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.9.0/dashdom-1.9.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "45ad463d0e50f4d7cd16395724ebf5c77f71aa000f60603dcf6b6e5e433ac613"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.9.0/dashdom-1.9.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "41dba7f6324c79b6d6900c8b01592acefdb56b30ebd6f8279f0edd7128df0cae"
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
