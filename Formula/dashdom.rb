class Dashdom < Formula
  desc "Standalone headless browser for AI agents with a local MCP server"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "0.1.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.1.0/dashdom-0.1.0-aarch64-apple-darwin.tar.gz"
      sha256 "c6813eb870306d2ed03287e6f1b136fd9a46dae209a814df13543c713e5f74be"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.1.0/dashdom-0.1.0-x86_64-apple-darwin.tar.gz"
      sha256 "43f6c9b9659a0a23809a261b7b4f995103946b1d0cbc54ba25dbcd31ef02fe04"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.1.0/dashdom-0.1.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "a7a9c12a9d9d8e177ac9d920138bc0a37b3f590b293addd9c0efb20234ba0000"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.1.0/dashdom-0.1.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "885b540c8460b3e2150eb767461ef906d8f9830673c26801ce3ed0df2a8eff0f"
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
