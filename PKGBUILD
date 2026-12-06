# Maintainer: TahsinCr <Tahsincr@outlook.com>
# Ready for AUR submission (v1.0.0 PyPI sdist).
pkgname=siopechat-mcp
pkgver=1.0.0
pkgrel=1
pkgdesc="Standard, token-efficient MCP server for SiopeChat web AI sessions"
arch=('any')
url="https://github.com/TahsinCr/siopechat-mcp"
license=('GPL-3.0-only')
depends=('python>=3.10')
makedepends=('python-pip')
source=("https://files.pythonhosted.org/packages/source/s/siopechat-mcp/siopechat_mcp-${pkgver}.tar.gz")
sha256sums=('35ee05159a959a37a09e6a0193ada15909f2837df69d58e7c8087d0754dea6c7')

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
