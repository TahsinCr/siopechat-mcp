# Maintainer: TahsinCr <Tahsincr@outlook.com>
# Ready for AUR submission (update sha256sums after v1.1.1 PyPI release).
pkgname=siopechat-mcp
pkgver=1.1.1
pkgrel=1
pkgdesc="Token-efficient MCP server for SiopeChat web AI sessions"
arch=('x86_64' 'aarch64')
url="https://github.com/TahsinCr/siopechat-mcp"
license=('GPL-3.0-only')
depends=('python>=3.10')
makedepends=('python-pip')
options=('!strip' '!debug')
noextract=("siopechat_mcp-${pkgver}.tar.gz")
source=("https://files.pythonhosted.org/packages/source/s/siopechat-mcp/siopechat_mcp-${pkgver}.tar.gz")
sha256sums=('SKIP')

package() {
  local venv_dir="/opt/${pkgname}/venv"
  local sdist="${srcdir}/siopechat_mcp-${pkgver}.tar.gz"

  python -m venv "${pkgdir}${venv_dir}"
  "${pkgdir}${venv_dir}/bin/python" -m pip install \
    --no-cache-dir --disable-pip-version-check --prefer-binary "${sdist}"

  # Strip staging pkgdir prefix from generated venv metadata and wrapper scripts.
  sed -i "s|${pkgdir}||g" "${pkgdir}${venv_dir}/pyvenv.cfg"
  local f
  for f in "${pkgdir}${venv_dir}/bin/"*; do
    [ -f "$f" ] || continue
    if grep -Iq . "$f" 2>/dev/null; then
      sed -i "s|${pkgdir}||g" "$f"
    fi
  done

  install -d "${pkgdir}/usr/bin"
  cat > "${pkgdir}/usr/bin/siopechat-mcp" <<'EOF'
#!/usr/bin/env sh
export SIOPECHAT_MCP_INSTALL_METHOD="${SIOPECHAT_MCP_INSTALL_METHOD:-aur}"
exec /opt/siopechat-mcp/venv/bin/siopechat-mcp "$@"
EOF
  chmod 755 "${pkgdir}/usr/bin/siopechat-mcp"

  install -d "${pkgdir}/usr/share/licenses/${pkgname}" "${pkgdir}/usr/share/doc/${pkgname}"
  tar -xOf "${sdist}" "siopechat_mcp-${pkgver}/LICENSE" > "${pkgdir}/usr/share/licenses/${pkgname}/LICENSE"
  tar -xOf "${sdist}" "siopechat_mcp-${pkgver}/COPYRIGHT" > "${pkgdir}/usr/share/licenses/${pkgname}/COPYRIGHT"
  tar -xOf "${sdist}" "siopechat_mcp-${pkgver}/README.md" > "${pkgdir}/usr/share/doc/${pkgname}/README.md"
  chmod 644 "${pkgdir}/usr/share/licenses/${pkgname}/"* "${pkgdir}/usr/share/doc/${pkgname}/README.md"
}
