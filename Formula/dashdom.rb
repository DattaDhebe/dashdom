class Dashdom < Formula
  desc "Fast, lightweight browser engine for automation, crawling and AI agents"
  homepage "https://github.com/DattaDhebe/dashdom"
  version "1.1.0"
  license "MIT"

  on_macos do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.1.0/dashdom-1.1.0-aarch64-apple-darwin.tar.gz"
      sha256 "f985fd8408f09c6508da806d0f11fb5ba6fa08516b6cab5df436e32ea2ae998f"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.1.0/dashdom-1.1.0-x86_64-apple-darwin.tar.gz"
      sha256 "e2767072b720ae09fdbfa16417b92d434bc8d55d7948752181dcacad86fa72d0"
    end
  end

  on_linux do
    on_arm do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.1.0/dashdom-1.1.0-aarch64-unknown-linux-gnu.tar.gz"
      sha256 "d74800a1201090bc2ffbd35717b4f8eef01b6005c03dfacd482d7f94f0769cf7"
    end
    on_intel do
      url "https://github.com/DattaDhebe/dashdom/releases/download/v1.1.0/dashdom-1.1.0-x86_64-unknown-linux-gnu.tar.gz"
      sha256 "883ff6edb14e3d3748179abfd2a8b9bfaac9b0b6cbb085ae49ee74777d6ddd09"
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
