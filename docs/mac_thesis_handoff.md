# Mac 开题工作接续说明

## 当前资料入口

- 当前开题报告：`thesis/01-proposal/开题报告-肖文杰_最小改动稿.docx`。
- 同名PDF为Mac端导出的阅读预览，Markdown与本轮正文同步；Word为后续编辑基准。
- 学校题目要求：`thesis/01-proposal/毕设系统要求/1.png`、`2.png`及同目录摘录。
- 本稿保留原路线图：`thesis/06-figures/fig_06_technical_roadmap_proposal.png`。
- 本稿保留原33条文献，书目见`thesis/08-references/proposal_references_33.bib`；全文获取状态保留在`thesis/08-references/`。

按用户“尽量不改动原版”的要求，本轮重新从原版Word局部修改6段、新增2段下游方案，保留原有章节与全部大纲条目，仅增加5.2.3，共36个三级标题；进度表仅补充一格任务，原图及格式不变。详见`thesis/01-proposal/最小改动说明_20261226.md`。上一轮较大范围修改稿及fig_07未纳入本次同步。现有11家企业仍为开题试点，后续扩展正式样本；预测标签待试标固定，本轮未开展实验。项目还未生成开题汇报PPT。

## 文稿编辑约定

**当前最小改动稿Word是编辑基准**，不要用上一轮较大范围修改稿、v5或历史整稿生成脚本重建覆盖。优先保留原文与格式，修改正文后同步同名Markdown；修改大纲可使用下面的局部同步脚本并另存副本。Git不自动合并Word/PPT文件，在另一台电脑开始前先拉取，避免两端同时修改同一文稿；提交推送仍由用户明确触发。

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
python thesis/01-proposal/sync_outline.py \
  --markdown "thesis/01-proposal/开题报告-肖文杰_最小改动稿.md" \
  --document "thesis/01-proposal/开题报告-肖文杰_最小改动稿.docx" --check
```

将Markdown大纲同步到一个新Word副本（保留原稿）：

```bash
python thesis/01-proposal/sync_outline.py \
  --markdown "thesis/01-proposal/开题报告-肖文杰_最小改动稿.md" \
  --document "thesis/01-proposal/开题报告-肖文杰_最小改动稿.docx" \
  --output thesis/01-proposal/开题报告_大纲调整副本.docx
```

该脚本仅更新“八、论文三级大纲”；生成后需打开检查分页。Mac中用Word的PDF导出功能生成预览。`export_pdf_windows.ps1`仅供Windows端使用，默认更新同名PDF。字体替换可能改变分页，请与已提交PDF对照。

本稿原路线图可直接用于PPT，本轮不重绘、不替换。上一轮`draw_technical_roadmap_advisor_revision.py`生成的fig_07仅作较大范围修改方案的参考。

## 同步范围

当前文稿和配套说明随仓库版本管理。原始数据、实验输出、论文全文、密钥和临时编制文件保留在本机，离线阅读论文全文需另行迁移。旧整稿生成脚本依赖历史版本，未纳入本次接续流程。
