class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "0.8.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.8.0/dashdom-0.8.0-aarch64-apple-darwin.tar.gz"
      sha256 "264bd3f9e039d64af6302d2987f7794f1daf18a92a7a3421614ddbf63ebfddd0"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.8.0/dashdom-0.8.0-x86_64-apple-darwin.tar.gz"
      sha256 "3cc472b71522eca1b4cb4bb914da43a6fde3fe1f1b045b5d58864828e8bd5c90"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.8.0/dashdom-0.8.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "87da5dec51043b4d35f55cce62f9f9bc480d86d934028f84c4e7386275197b69"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v0.8.0/dashdom-0.8.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "225d13fe25feab77e27ee480cd0f6d385fa093bcff8418a55133bd827ecc6b71"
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
