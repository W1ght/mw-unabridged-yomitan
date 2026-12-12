# Merriam-Webster Unabridged · Yomitan 版

把 *Merriam-Webster's Unabridged Dictionary* 网页版（2024.07 抓取，MWU Online 2024.07 MDX）转成 Yomitan 词典，Yomitan、Fushi 等支持 Yomitan 格式的工具都能直接导入。英英，美式英语，收词量远超学习型词典。

## 下载

<https://github.com/W1ght/mw-unabridged-yomitan/releases/latest/download/mw-unabridged-yomitan.zip>

约 53 MB，zip 不用解压，直接导入（Yomitan 里导入约 2 分钟）。词典带 Yomitan 更新信息（`isUpdatable` / `indexUrl` / `downloadUrl`），支持的工具可以检查更新。

## 特点

- **一个同形词一个词条**：`abandon` 动词和名词分开显示，带同形词编号、词性、音标和全部变形
- **完整保留释义层级**：义项编号、字母分项、`:` 引导的释义、尖括号例句（词头斜体加粗）、引文出处，以及交叉引用（小型大写，可点击跳转）
- **词源和相关词默认折叠**：Origin、Related to 做成可展开的折叠块，不占篇幅
- **去掉网页残留**：标签页、发音按钮、押韵词、插图等不再出现
- **去重**：原 MDX 的每个页面会把相关词条整页附上（`gave` 页附带 `give` 的完整词条，`takes` 页附带 `take` 的完整词条），这里按块去重，每个词条只出现一次，体积和原来的转换版本相当
- **原文形式能直接查到**：
  - `takes`、`gave` 这类页面键和 MDX 自带的近 20 万个跳转都变成指向词头的跳转
  - 词条内部的派生短语（`beat about the bush`、`in abatement`）单独成条，显示短语自己的释义，并附回到词头的链接；`beating about the bush` 这类变形也能查到
  - 短语里的不规则过去式单独补齐：`gave up`、`came across`
- **深浅主题自适应**：颜色从 Yomitan 当前文字色推导；不支持 `color-mix()` 的环境（如 Anki）退回到在白底和深色底上都满足 3:1 对比度的固定色

## 规模

- 296,642 个词条（同形词分开计），另有 4,234 个派生短语词条
- 约 25 万个查词形式

## 自己构建

需要 Python 3.10+：

```bash
pip install lxml mdict-utils
python build.py path/to/MWU2024.mdx dist
python validate.py dist/mw-unabridged-yomitan.zip dictionary-term-bank-v3-schema.json
```

源 MDX 在 [Birudo/yomitan-dict-source-data](https://huggingface.co/buckets/Birudo/yomitan-dict-source-data/tree/source)（`Merriam-Webster-Unabridged-2024-MDX.7z`，只需解出 `MWU2024.mdx`）。MDX 里另外打包的 Collegiate、Thesaurus、Medical 三本（`collegiate_` / `thesaurus_` / `medical_` 前缀的键）不在这个词典里。构建分两遍流式读取，内存里不放整本书。

`validate.py` 按 Yomitan 官方 [term bank schema](https://github.com/yomidevs/yomitan/blob/master/ext/data/schemas/dictionary-term-bank-v3-schema.json) 检查每个节点允许的标签、属性和样式。

## 来源与版权

- 词典内容：*Merriam-Webster's Unabridged Dictionary*，Merriam-Webster, Inc.
- MDX：MWU Online 2024.07
- 本仓库的转换脚本以 MIT 许可发布；词典内容的版权归原出版方所有，仅供个人学习使用
