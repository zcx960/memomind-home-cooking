# 家常菜谱 · 做饭模式

适用于 MemoMind 智能眼镜的开源菜谱插件。手机负责搜菜、选做法和勾选备料，眼镜负责显示当前步骤和计时。内置 **1,710 道菜、1,758 种做法**，可按菜名、别名或食材离线搜索。

## 怎么用

1. 在手机端选菜，查看食材和用量。同一道菜有多个版本时，可以切换做法并打开原文。
2. 打开眼镜上的「做饭模式」，在手机上点「开始做菜」。手机收到眼镜回执后，会显示同步成功。
3. 镜腿单击看下一步，双击回看。当前步骤有参考计时时，长按开始、暂停或继续计时。支持头部动作的设备可以在同步前勾选点头翻页。

## 本地构建和安装

准备 Node.js 18+、Python 3、MemoMind Desktop Studio，以及完整的 [MemoMind Plugin Open Platform SDK](https://github.com/memomind-open/plugin-open-platform/tree/4e56682c92b74de4df230b9b2cbc5de19c3b5ee9)。本项目使用 Bridge 2.0，眼镜构建首次运行时由 GlassSDK 准备工具链。请在运行构建的 Python 环境中安装 `PyNaCl`，用于生成 Studio 配对所需的源码审核附件。可以把该 Python 的可执行文件路径设到 `PYTHON`。

```sh
npm test
npm run build -- /path/to/plugin-open-platform
```

构建输出为 `dist/home-cooking-0.2.0.mmpkg` 和 `dist/glasses/home-cooking.gmp`。眼镜清单及审核附件与 GMP 放在同一个目录，请一起保留。运行插件和构建已有菜库均无需调用翻译服务。

在 Desktop Studio 的「导入安装包」中分别选中手机包和眼镜包，确认配对的是「家常菜谱 · 做饭模式」。手机和电脑连同一 Wi‑Fi 后，用 MemoMind App 的开发者工作台扫描 Studio 二维码。需要已开通开发者工作台。 [官方扫码安装文档](https://open-platform.memo-mind.com/docs/get-started/quickstart/lan-install/)

这是独立开发的插件，当前版本尚未完成 MemoMind 上架审核。已在 Desktop Studio 验证菜谱分页、搜索、版本切换、同步和眼镜翻页。

## 菜谱来源与许可

- 项目代码、脚本和文档采用 [MIT](LICENSE)。官方 SDK 和 Studio 由 MemoMind 开放平台提供，使用官方条款。 [MemoMind 平台条款](https://open-platform.memo-mind.com/terms)
- 菜谱数据逐条保留出处。维基教科书配方的整理和翻译沿用原许可，详情页提供原文修订、贡献记录和许可链接。 [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)
- HowToCook 条目按 Unlicense 收录。 [Unlicense](phone/HowToCook-UNLICENSE.txt)
- 少量条目参考 The Woks of Life 和 Made With Lau 的配料、用量和操作，以简体中文整理步骤。原文章与照片的权利归原作者。 [完整数据来源与更新方法](docs/recipes.md)

插件使用 `device.messaging` 在手机与眼镜之间传送当前菜谱的步骤。菜库随手机包提供，搜索、选菜和计时均在本地完成，无需账号密钥或后端。
