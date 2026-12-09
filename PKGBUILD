# Maintainer: TahsinCr <Tahsincr@outlook.com>
# Ready for AUR submission (v1.0.3 PyPI sdist).
pkgname=siopechat-mcp
pkgver=1.0.3
pkgrel=1
pkgdesc="Standard, token-efficient MCP server for SiopeChat web AI sessions"
arch=('any')
url="https://github.com/TahsinCr/siopechat-mcp"
license=('GPL-3.0-only')
depends=('python>=3.10')
makedepends=('python-pip')
source=("https://files.pythonhosted.org/packages/source/s/siopechat-mcp/siopechat_mcp-${pkgver}.tar.gz")
sha256sums=('0cc0c8a19b1f47c6887f72f9fb26effebba00198727696447e8de707e4a6b691')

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
