class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "1.2.1"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.2.1/dashdom-1.2.1-aarch64-apple-darwin.tar.gz"
      sha256 "edeab50d3af4ef520e8b5fb7f5c8c615040c37ccf4ac7567a7e70c7f800d2f6e"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.2.1/dashdom-1.2.1-x86_64-apple-darwin.tar.gz"
      sha256 "f8a48d5017749b7efd2f50b9d2da3e371033964dad3b22cec302997e0d031e4d"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.2.1/dashdom-1.2.1-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "fb28b3e1357f74a9975ba1f40ef56d368a9019ea3585bf9988c4b3a8fcc87345"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.2.1/dashdom-1.2.1-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "6926486da80b18934cff471a67cdbcea3d1bb9da098f78d49de38b78b6e7ffa3"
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
