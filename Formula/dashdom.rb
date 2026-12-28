class Dashdom < Formula
  desc "Standalone headless browser for AI agents with a local MCP server"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "0.5.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.5.0/dashdom-0.5.0-aarch64-apple-darwin.tar.gz"
      sha256 "2aaca49b3001f32f7671ec66ddc040bdf5c0f901aaa33f3d066b9ecd669257d9"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.5.0/dashdom-0.5.0-x86_64-apple-darwin.tar.gz"
      sha256 "6d4bb66bd44d0ec2e8d95ed98551d5c44ab9bcb827dac87e28d51a3133d37bb4"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.5.0/dashdom-0.5.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "6df86c4563715534d3f4367a06f511bd5518c3f27c716f53f6609d5ed984d54b"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.5.0/dashdom-0.5.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "b89fe763f3b7dfe1c69588538d7719709513b3e3aef92b63a038b1bf433f5722"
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
