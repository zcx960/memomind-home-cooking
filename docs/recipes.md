# 家常菜谱离线数据

菜谱详情保留原文链接，维基教科书条目同时提供修订历史、整理来源和许可链接。 [逐条整理的做法](../phone/recipes.mjs) · [批量整理的菜谱与补充版本](../phone/recipes-expanded.mjs)

## 数据来源

- [HowToCook](https://github.com/Anduin2017/HowToCook/tree/58c1b9af7900a9489c340bca39ef94a9a62314b1) 使用 Unlicense。解压上述修订的源码包到缓存目录。
- [中文维基教科书文章快照](https://dumps.wikimedia.org/zhwikibooks/latest/) 使用 CC BY-SA 4.0。文件名为 `wiki-zh.xml.bz2`。本版快照的 SHA-256 为 `0785730e9e456edea99a75350f7d1540c67f3057017568ba3993b56bab0ea1a2`。
- [Recipe Harbour](https://github.com/kart5137/Recipe-Harbour/tree/965a2b838f1c744897fd8739e6d1c66067f3325c/data) 使用 CC BY-SA 4.0。将该修订的 `recipes.json` 保存为 `harbour.json`。导入含原文修订的英文维基教科书食谱。
- [Open recipe corpus](https://github.com/Rippy1911/open-recipe-corpus/tree/86102603bac07d79b94bc35cba5b50346798cc09/data) 使用 CC BY-SA 4.0。将 `recipes.jsonl`、`text/pl.jsonl` 和 `text/en.jsonl` 分别保存为 `world.jsonl`、`world-pl.jsonl` 和 `world-en.jsonl`。配方取自波兰语维基教科书条目，英文文件用于辅助译名。
- 少量家常菜参考 The Woks of Life 和 Made With Lau 的配料、用量及操作，以简体中文整理步骤。每种做法链接到对应原文，原文章与照片的权利归原作者。

重新生成时从仓库根目录运行以下命令。翻译步骤会发送公开菜谱文本给 Google 翻译并缓存结果。现成的 `recipes-expanded.mjs` 可直接打包，运行菜谱插件时可以离线浏览和搜索。重新翻译后请运行 `npm test`。

```sh
uv run --with beautifulsoup4 --with markdown-it-py --with mwparserfromhell --with opencc-python-reimplemented \
  python scripts/build-catalog.py /path/to/source-cache --translate pl
uv run --with beautifulsoup4 --with markdown-it-py --with mwparserfromhell --with opencc-python-reimplemented \
  python scripts/build-catalog.py /path/to/source-cache --translate pl-names
uv run --with beautifulsoup4 --with markdown-it-py --with mwparserfromhell --with opencc-python-reimplemented \
  python scripts/build-catalog.py /path/to/source-cache --translate en
uv run --with beautifulsoup4 --with markdown-it-py --with mwparserfromhell --with opencc-python-reimplemented \
  python scripts/build-catalog.py /path/to/source-cache --write
```
