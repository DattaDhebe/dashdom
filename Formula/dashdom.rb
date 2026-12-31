class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "2.1.1"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1-aarch64-apple-darwin.tar.gz"
      sha256 "2b3db3595b9f57e85d0a88171c791a31f2128e572fdf0dc04c91408abd7b58f8"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1-x86_64-apple-darwin.tar.gz"
      sha256 "7c23fc3abe94ab111c3703b06e83ce2fa8bc4fa45940cff09cb0e1d200cfcbb1"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "f691a05eac1586baf7dfa895b1cb9c0ad278c32d6019bcb955228c74595eb88e"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.1.1/dashdom-2.1.1-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "89136791443d20ec196c90f82e804743af580bcf7a53e03630a9208f6b739c52"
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
