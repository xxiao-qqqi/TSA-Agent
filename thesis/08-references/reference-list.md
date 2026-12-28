# TSA-Agent 参考文献清单

开题已完成，最终报告见 `../01-proposal/毕设开题最终文件/开题报告表-肖文杰.pdf`。文献库、书目索引与历史获取记录继续保留，供后续论文研究使用。

旧开题迭代稿与图表已清理。`proposal_references_33.bib`与统一库`references.bib`保留作为书目资料，编号与最终报告可能不同，最终实引顺序以PDF为准。下列下载数量与文件路径为历史记录，不表示当前电脑已保存全部全文。

## 开题阶段的文献整理记录

本轮核对与获取的全文统一归档至 `papers/proposal_33/`：共30篇PDF，另3条尚缺全文。该目录README逐条列出文件、计数来源与获取入口；详细状态见 `开题参考文献33篇_核验与全文状态.csv`，开题独立BibTeX见 `proposal_references_33.bib`。下方历史清单保留原路径，编号不等于当前开题编号。

新增文献优先考虑经典高被引研究，同时保留TimeR4、HoH及中文新近研究以支撑时间机制和国内研究综述；不将新文献一概称为高被引。引用次数记录查询日期和来源，OpenAlex与中文期刊平台的数值不混作同口径排名。

按学校《撰写规范》采用 **GB/T 7714-2015 顺序编码制**，正文引用序号置于右上角。对应 BibTeX 见 `references.bib`，已下载全文保存在 `papers/`（共 18 篇，均已校验 PDF 完整性）。

标记说明：✅ 已下载全文；📄 仅书目（需通过知网 / 期刊官网 / 国家哲社文献中心获取）。

## 一、国际 A 类会议与期刊（14 篇，均已下载）

[1] ✅ LEWIS P, PEREZ E, PIKTUS A, et al. Retrieval-augmented generation for knowledge-intensive NLP tasks[C]//Advances in Neural Information Processing Systems. 2020, 33: 9459-9474. → `papers/Int_2020_NeurIPS_Lewis_RAG.pdf`｜**RAG 原始范式，绪论必引**

[2] ✅ KARPUKHIN V, OGUZ B, MIN S, et al. Dense passage retrieval for open-domain question answering[C]//Proceedings of EMNLP. 2020: 6769-6781. → `papers/Int_2020_EMNLP_Karpukhin_DPR.pdf`｜**稠密检索基线**

[3] ✅ CHEN Z, CHEN W, SMILEY C, et al. FinQA: A dataset of numerical reasoning over financial data[C]//Proceedings of EMNLP. 2021. → `papers/Int_2021_EMNLP_Chen_FinQA.pdf`｜**财报数值推理基准与评测口径**

[4] ✅ ZHU F, LEI W, HUANG Y, et al. TAT-QA: A question answering benchmark on a hybrid of tabular and textual content in finance[C]//Proceedings of ACL. 2021. → `papers/Int_2021_ACL_Zhu_TATQA.pdf`｜**表格+文本混合财务问答**

[5] ✅ PARK J S, O'BRIEN J, CAI C J, et al. Generative agents: Interactive simulacra of human behavior[C]//Proceedings of UIST. 2023. → `papers/Int_2023_UIST_Park_GenerativeAgents.pdf`｜**多智能体架构与记忆/反思机制来源**

[6] ✅ ASAI A, WU Z, WANG Y, et al. Self-RAG: Learning to retrieve, generate, and critique through self-reflection[C]//ICLR. 2024. → `papers/Int_2024_ICLR_Asai_SelfRAG.pdf`｜**按需检索 + 自我批判，对应 RQ3**

[7] ✅ YAN S Q, GU J C, ZHU Y, LING Z H. Corrective retrieval augmented generation[C]//Proceedings of ACL. 2024. → `papers/Int_2024_ACL_Yan_CRAG.pdf`｜**检索质量评估与纠错回查，对应核验回查节点**

[8] ✅ LIU N F, LIN K, HEWITT J, et al. Lost in the middle: How language models use long contexts[J]. TACL, 2024, 12: 157-173. → `papers/Int_2024_TACL_Liu_LostInMiddle.pdf`｜**长上下文位置效应，论证分块与重排必要性**

[9] ✅ QIAN X, ZHANG Y, ZHAO Y, et al. TimeR4: Time-aware retrieval-augmented large language models for temporal knowledge graph question answering[C]//Proceedings of EMNLP. 2024: 6942-6952. → `papers/Int_2024_EMNLP_Qian_TimeR4.pdf`｜**时效感知检索与重排，直接对应 RQ2**

[10] ✅ WU Q, BANSAL G, ZHANG J, et al. AutoGen: Enabling next-gen LLM applications via multi-agent conversation[C]//COLM. 2024. → `papers/Int_2024_COLM_Wu_AutoGen.pdf`｜**多智能体对话式协作框架**

[11] ✅ CHEN J, XIAO S, ZHANG P, et al. M3-Embedding: Multi-linguality, multi-functionality, multi-granularity text embeddings through self-knowledge distillation[C]//Proceedings of ACL. 2024. → `papers/Int_2024_ACL_Chen_BGEM3.pdf`｜**中文多粒度向量表示，支撑 bge 检索选型**

[12] ✅ OUYANG J, PAN T, CHENG M, et al. HoH: A dynamic benchmark for evaluating the impact of outdated information on retrieval-augmented generation[C]//Proceedings of ACL. 2025: 6036-6063. → `papers/Int_2025_ACL_Ouyang_HoH.pdf`｜**过期信息对 RAG 的影响基准，RQ2 问题动机**

[13] ✅ WEI J, ZHOU H, ZHANG X, et al. Retrieval is not enough: Enhancing RAG reasoning through test-time critique and optimization[C]//NeurIPS. 2025. → `papers/Int_2025_NeurIPS_Wei_AlignRAG.pdf`｜**检索证据对齐与 critique 迭代核验，对应 RQ3**

[14] ✅ HUANG L, YU W, MA W, et al. A survey on hallucination in large language models: Principles, taxonomy, challenges, and open questions[J]. ACM TOIS, 2025. → `papers/Int_2025_ACMTOIS_Huang_HallucinationSurvey.pdf`｜**幻觉分类与忠实度指标综述**

## 二、国内 A 类期刊

[15] ✅ 田永林, 王雨桐, 王兴霞, 等. 从RAG到SAGE: 现状与展望[J]. 自动化学报, 2025, 51(6): 1145-1169. → `papers/CN_2025_自动化学报_田永林_从RAG到SAGE.pdf`｜**中文 RAG 权威综述（EI/CSCD），绪论与相关工作必引**

[16] ✅ 卢小宾, 张周文韬, 霍朝光. 基于大模型的智能信息分析工作模式研究[J]. 情报学报, 2026, 45(1): 1-18. → `papers/CN_2026_情报学报_卢小宾_基于大模型的智能信息分析工作模式研究.pdf`｜**RAG 作为"事实锚点"约束生成可信边界**

[17] ✅ 王文韬, 程坤, 苏新宁. 论人工智能驱动的知识组织与知识服务[J]. 情报学报, 2026, 45(9): 1290-1305. → `papers/CN_2026_情报学报_王文韬_论人工智能驱动的知识组织与知识服务.pdf`｜**LLM+RAG+多智能体协同的知识组织范式**

[18] ✅ 武帅, 何琳, 吕星月, 等. 基于LLM-BERT协同框架的长文本关系识别[J]. 情报学报, 2026, 45(2): 303-318. → `papers/CN_2026_情报学报_武帅_基于LLM-BERT协同框架的长文本关系识别.pdf`｜**长文本幻觉缓解与 RAG 知识拼接**

[19] 📄 张犬俊, 谢杨, 房春荣, 等. 检索增强生成在软件工程中的应用综述[J]. 软件学报, 2026, 37(3): 1316-1339. DOI: 10.13328/j.cnki.jos.007567.｜**CCF A 中文期刊，RAG 架构与消融分类；官网有反爬校验，需手动下载**

[20] 📄 陆瑶, 施函青, 周欣怡. 中国企业数字技术风险暴露对企业价值的影响——来自大语言模型的文本分析证据[J]. 经济研究, 2025(2).｜**经管顶刊，FinBERT/GPT 用于 A 股年报 MD&A 文本分析的范式参照**

[21] 📄 魏宏程, 杨建林. 大语言模型+检索增强方法的关键技术及其在情报任务中的应用流程[J]. 情报理论与实践, 2025, 48(3): 178-188. DOI: 10.16353/j.cnki.1000-7490.2025.03.021.｜**检索方式、增强模式与提示工程分类**

[22] 📄 陈旭海, 吕家璇, 郑志恒. 面向地缘政治议题的Agentic RAG开源情报自动分析方法研究[J]. 情报理论与实践, 2026, 49(12): 121-130. DOI: 10.16353/j.cnki.1000-7490.2026.12.013.｜**LangGraph 编排+父子文档混合检索+模块消融，与本文方法最接近，强烈建议补下全文**

## 三、供应链风险识别开题 v2 新增文献

以下为新增书目，尚未下载全文。开题 v2 正文采用该文稿内部的13条顺序编号，与本清单编号独立。

[23] 📄 CHRISTOPHER M, PECK H. Building the resilient supply chain[J]. The International Journal of Logistics Management, 2004, 15(2): 1-14. DOI: 10.1108/09574090410700275.｜供应链韧性与风险背景。

[24] 📄 HO W, ZHENG T, YILDIZ H, et al. Supply chain risk management: A literature review[J]. International Journal of Production Research, 2015, 53(16): 5031-5069. DOI: 10.1080/00207543.2015.1030467.｜供应链风险管理与风险分类背景。

[25] 📄 ES S, JAMES J, ESPINOSA-ANKE L, et al. RAGAS: Automated evaluation of retrieval augmented generation[C]//Proceedings of the 18th Conference of the European Chapter of the Association for Computational Linguistics: System Demonstrations. 2024: 150-158. DOI: 10.18653/v1/2024.eacl-demo.16.｜统一独立评测方法参考。

## 四、与研究问题的对应速查

| 研究问题 | 核心支撑文献 |
|---|---|
| RQ1 结构与时序信息保留（结构感知切块 + 元数据） | [8] [11] [15] [18] [21] |
| RQ2 相关性与时效性兼顾（时间衰减重排） | [9] [12] [15] [16] |
| RQ3 降低幻觉与遗漏（多专家并行 + 核验回查） | [5] [6] [7] [10] [13] [14] [17] [22] |
| 年报/财务问答场景与评测口径 | [3] [4] [20] |
