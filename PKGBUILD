# Maintainer: TahsinCr <Tahsincr@outlook.com>
# Ready for AUR submission (v1.0.5 PyPI sdist).
pkgname=siopechat-mcp
pkgver=1.0.5
pkgrel=1
pkgdesc="Standard, token-efficient MCP server for SiopeChat web AI sessions"
arch=('any')
url="https://github.com/TahsinCr/siopechat-mcp"
license=('GPL-3.0-only')
depends=('python>=3.10')
makedepends=('python-pip')
source=("https://files.pythonhosted.org/packages/source/s/siopechat-mcp/siopechat_mcp-${pkgver}.tar.gz")
sha256sums=('7dcf06d11386fab9fbb53fa85e8cfc875e294f55e3fbf615edfaa0b2a496e70f')

package() {
  local venv_dir="/opt/${pkgname}/venv"
  python -m venv "${pkgdir}${venv_dir}"
  "${pkgdir}${venv_dir}/bin/python" -m pip install --no-cache-dir --disable-pip-version-check \
    "${srcdir}/siopechat_mcp-${pkgver}.tar.gz"

  install -d "${pkgdir}/usr/bin"
  cat > "${pkgdir}/usr/bin/siopechat-mcp" <<'EOF'
#!/usr/bin/env sh
export SIOPECHAT_MCP_INSTALL_METHOD="${SIOPECHAT_MCP_INSTALL_METHOD:-aur}"
exec /opt/siopechat-mcp/venv/bin/siopechat-mcp "$@"
EOF
  chmod 755 "${pkgdir}/usr/bin/siopechat-mcp"
}
