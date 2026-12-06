class SiopechatMcp < Formula
  desc "Standard, token-efficient MCP server for SiopeChat web AI sessions"
  homepage "https://github.com/TahsinCr/siopechat-mcp"
  url "https://files.pythonhosted.org/packages/source/s/siopechat-mcp/siopechat_mcp-1.0.0.tar.gz"
  sha256 "0000000000000000000000000000000000000000000000000000000000000000" # Replace with PyPI sdist SHA-256 on v1.0.0 release
  license "GPL-3.0-only"

  livecheck do
    url "https://pypi.org/simple/siopechat-mcp/"
    regex(%r{href=.*?/siopechat[_-]mcp[._-]v?(\d+(?:\.\d+)+)\.t}i)
  end

  def self.find_python310_plus
    dirs = [ENV["HOMEBREW_PREFIX"], "/opt/homebrew", "/usr/local", "/usr"].compact.map { |p| File.join(p, "bin") }
    dirs.concat(ENV["PATH"].to_s.split(File::PATH_SEPARATOR))
    candidates = []
    dirs.uniq.each do |dir|
      next unless File.directory?(dir)

      Dir.children(dir).each do |name|
        next unless name.match?(/\Apython3(?:\.\d+)?\z/)

        candidates << File.join(dir, name)
      end
    end
    candidates.uniq!
    candidates.sort_by! do |exe|
      m = File.basename(exe).match(/\Apython3\.(\d+)\z/)
      [m ? -m[1].to_i : 0, exe]
    end
    candidates.each do |exe|
      next unless File.executable?(exe)
      if Kernel.system(exe, "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)")
        return exe
      end
    end
    nil
  end

  depends_on "python@3.10" if find_python310_plus.nil?

  def install
    py = self.class.find_python310_plus || Formula["python@3.10"].opt_bin/"python3.10"
    system py, "-m", "venv", libexec
    system libexec/"bin/python", "-m", "pip", "install", "--no-cache-dir", "--disable-pip-version-check", buildpath
    (bin/"siopechat-mcp").write <<~EOS
      #!/bin/sh
      export SIOPECHAT_MCP_INSTALL_METHOD="${SIOPECHAT_MCP_INSTALL_METHOD:-homebrew}"
      exec "#{libexec}/bin/siopechat-mcp" "$@"
    EOS
    (bin/"siopechat-mcp").chmod 0755
  end

  test do
    assert_match "siopechat-mcp", shell_output("#{bin}/siopechat-mcp --help")
  end
end
