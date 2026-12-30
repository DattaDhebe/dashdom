class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "2.0.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.0.0/dashdom-2.0.0-aarch64-apple-darwin.tar.gz"
      sha256 "69a6db36ae32ffeb1ed161340b485f9ab16fa4d889ac43aa0019ee7957e1a084"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.0.0/dashdom-2.0.0-x86_64-apple-darwin.tar.gz"
      sha256 "c22170af179febe874072dfeb6ef16bba12d3d01ae6f9356f0b6f370858b4d23"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.0.0/dashdom-2.0.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "fe52eb7fc0d995a51ae637cfbcec4e466712e9851c794356f13915517b710e5c"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v2.0.0/dashdom-2.0.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "7bda3c6b9fd4cb5cdaf0c74653ffbfb3b58e05ff8e99ee7476db6e0680aba0c5"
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
