# Mac 开题工作接续说明

## 当前资料入口

- 当前开题报告：`thesis/01-proposal/开题报告_供应链风险识别_v5_适度精简稿.docx`。
- 同名 PDF 用于核对 Windows 导出的版式，Markdown 用于查阅和文字整理。
- 学校题目要求：`thesis/01-proposal/毕设系统要求/1.png`、`2.png`及同目录摘录。
- 最新路线图：`thesis/06-figures/fig_06_technical_roadmap_proposal`，提供 PNG、SVG、PDF。
- 33篇文献索引和全文获取状态：`thesis/08-references/`。

本次已补入三级大纲，保持5章，含35个三级标题。现有11家企业为开题试点，后续扩展正式样本；汇报PPT须保持这一表述。项目还未生成开题汇报PPT。

## 文稿编辑约定

用户已直接修改 Word，其中部分正文和表头与 Markdown 有差异。**当前 Word 是编辑基准**，不要用旧版 Markdown 或历史整稿生成脚本重建覆盖。修改正文后按需同步 Markdown；修改大纲可使用下面的局部同步脚本。Git 不自动合并 Word/PPT 文件，在另一台电脑开始前先拉取，结束后提交并推送，避免两端同时修改同一文稿。

## Mac 开始工作

已有仓库时执行 `git pull --ff-only`；首次使用：

```bash
git clone https://github.com/xxiao-qqqi/TSA-Agent.git
cd TSA-Agent
```

只编辑文稿和制作PPT，无需安装项目Python依赖。需要运行文档脚本时，在已有Python环境中执行：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r thesis/requirements-docs.txt
python thesis/01-proposal/sync_outline.py --check
```

将Markdown大纲同步到一个新Word副本（保留原稿）：

```bash
python thesis/01-proposal/sync_outline.py --output thesis/01-proposal/开题报告_大纲调整副本.docx
```

该脚本仅更新“八、论文三级大纲”；生成后需打开检查分页。Mac中用Word的PDF导出功能生成预览。`export_pdf_windows.ps1`仅供Windows端使用，默认更新同名PDF。字体替换可能改变分页，请与已提交PDF对照。

路线图现成文件可直接插入PPT。重新绘图：

```bash
python thesis/06-figures/draw_technical_roadmap_compact.py --proposal-stage
```

脚本自动查找Windows微软雅黑或Mac苹方，也可设置 `TSA_FONT_REGULAR` 和 `TSA_FONT_BOLD` 为字体文件路径。重新绘图会覆盖同名图表，字体不同需检查排版。

## 同步范围

本次同步文稿、最新图表、学校题目要求及必要维护脚本。原始数据、实验输出、论文全文、密钥和临时编制文件保留在本机。做开题汇报可使用已提交文稿、图表和文献索引；离线阅读论文全文需另行迁移。旧整稿生成脚本依赖历史版本，未纳入本次接续流程。
