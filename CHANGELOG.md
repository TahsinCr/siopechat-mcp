# Changelog

All notable changes to `siopechat-mcp` are documented here.

The format follows [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/).
Release versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Initialize `siopechat-mcp` package structure targeting `mcp>=2.0,<3` and `siopechat-backend>=1.3.0,<2` (`pyproject.toml`, `.gitignore`, `README.md`, `CHANGELOG.md`).
- Add structured secret-safe error mapping (`siopechat_mcp.errors`) and token-efficient standard JSON serializers with empty-field pruning, `fields` projection, and metadata-only artifact serialization (`siopechat_mcp.serializers`).
