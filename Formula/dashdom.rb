class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "2.0.1"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.0.1/dashdom-2.0.1-aarch64-apple-darwin.tar.gz"
      sha256 "0db4e8b78d75e39b1780414de24d3dd2f27382877c04ab18a7bbceb6dea54f02"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.0.1/dashdom-2.0.1-x86_64-apple-darwin.tar.gz"
      sha256 "e5b5c1598717cde504bc2c6694d5e9d80e7e668df4e527cfb93abd51b5d79a13"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.0.1/dashdom-2.0.1-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "a21c5cbb926edcb2d75321cc94f8553eb963f36a6926e68a7f148a58e9984a4c"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.0.1/dashdom-2.0.1-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "7328abe0bd127a9a7976e81cece721d5879ef601a2467a3c7c19bb49e5d95ef3"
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
