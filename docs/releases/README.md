# First public release / 首次公开发布

首发正文在 [Release notes 草稿](./first-release-notes.md)，按当前 Chart 版本拟为 `v0.1.0`。维护者确认标签和日期后，可将草稿正文复制到 GitHub Release，并将 [CHANGELOG](../../CHANGELOG.md) 的待发布条目归入该版本。

The [release notes draft](./first-release-notes.md) uses `v0.1.0` to match the chart. After confirming the tag and date, copy the draft body into GitHub Releases and move the unreleased [changelog](../../CHANGELOG.md) entries under that version.

## 产品演示视频

[4 分钟中文脚本](./demo-video-script.zh-CN.md) · [分镜截图清单](./demo-video-shot-list.zh-CN.md)

## Website links / 官网链接

在官网独立检出目录中定位 `index.html`，从 ZhiDeck 仓库根目录运行以下命令。第一条离线预览可见和可复制的 clone / cd 命令及两处 LICENSE 链接的差异。仓库公开后，第二条匿名检查仓库可见性、HTTPS clone 端点和 `main` 的许可证内容，通过后才保存。最后在官网检出目录审查差异。

Locate `index.html` in the separate website checkout and run these commands from the ZhiDeck repository root. The first command previews the visible and copied clone / cd commands and both LICENSE links offline. After the repository becomes public, the second command checks repository visibility, the HTTPS clone endpoint, and the license on `main` anonymously before saving. Review the diff in the website checkout.

```bash
python3 scripts/update-website-release-links.py /path/to/beework-website/index.html
python3 scripts/update-website-release-links.py /path/to/beework-website/index.html --apply
git -C /path/to/beework-website diff -- index.html
```
