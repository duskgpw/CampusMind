# 云南财经大学 校园知识库语料 · 来源登记台账（campus-data）

> 用途：为 CampusMind「校园知识库 / RAG」模块登记**首批拟入库的云南财经大学公开权威资料**，作为文档采集、清洗、切片、向量化与来源引用的唯一来源清单。
> 归属：阶段 4（module-02）· S4-04 线 A。
> 维护规则：新增来源须经审核后登记入表；每份文档入库时须回填实际获取日期、本地文件路径与采集状态。

---

## 一、采集合规声明（红线）

1. **仅采集公开数据**：只允许来自云南财经大学官方网站及官方公开渠道、对社会公众无差别开放的资料（学校概况、院系介绍、公开规章制度、公开办事指南、公开校历等）。
2. **严禁内部私有数据**：不得采集教务/财务/身份等**内部系统**数据，不得采集带学号/工号/身份证/联系方式等**个人信息**的表格、名单、成绩、花名册、内部通知原件、未公开发文等。
3. **可溯源**：每份资料必须保留**来源 URL** 与**获取日期**，入库与 AI 回答引用时展示「文档名 + 原始链接」。
4. **不篡改**：采集件保持原始内容，清洗仅做格式规整（去广告/导航/脚本），不得改写学校政策原意。
5. **版权与时效**：遵循官网版权与转载要求；政策类文档以官网现行有效版本为准，过期版本标注废止。

---

## 二、拟入库分类体系（对齐系统 knowledge_categories）

| 分类编码 | 分类名称 | 覆盖内容 | 主要对应文档 |
| --- | --- | --- | --- |
| `school_overview` | 学校概况 | 学校简介、历史沿革、办学定位、组织机构 | 学校简介、历史沿革 |
| `colleges` | 学院院系 | 学院/系/专业设置、各学院简介 | 院系设置、学院介绍、专业目录 |
| `academic_affairs` | 教务管理 | 校历、选课、学分、考试、学籍 | 校历、选课办法、学分制规定、学籍管理规定 |
| `student_handbook` | 学生手册 | 学生行为规范、学籍与奖惩、综合管理 | 本科生学生手册 |
| `aid_policy` | 奖助政策 | 奖助学金、助学贷款、勤工助学 | 奖助学金政策汇编 |
| `life_service` | 生活服务 | 宿舍、食堂、校园卡、网络、图书馆 | 住宿须知、生活服务指南、网络接入、借阅指南 |
| `service_guides` | 办事指南 | 入学报到、证明开具、缴费等办事流程 | 新生入学须知、学籍证明开具、缴费指南 |

> 说明：分类编码统一采用**小写 snake_case**。其中 **4 类与 `backend/app/cli.py` 的 `CATEGORY_SEED` 逐字对齐**：`academic_affairs`（教务管理）/`student_handbook`（学生手册）/`aid_policy`（奖助政策）/`life_service`（生活服务）。其余 3 类（`school_overview`/`colleges`/`service_guides`）为台账扩展分类，种子暂不含，将在 **CM-AI-002 入库前**于 `CATEGORY_SEED` 补充或映射到既有分类。注意：业务 Agent 键 `campus_life`（`agent_registry`）与知识分类编码 `life_service`（`knowledge_categories`）属两套命名体系，不得混用（M02-P2-04 已修正）。

---

## 三、来源登记台账

> 本台账由 `scripts/sync_corpus_ledger.py` 扫描 `campus-data/files/*.md` 元信息头自动生成；新增或更新语料后重跑脚本同步，请勿手工编辑表格。
> **序号口径**：文件名中的两位序号 `<NN>` 在同一分类内唯一（C-CORPUS@1）；跨分类允许同号，全局唯一性由本表「序号」列保证。
> 已采集 36 份（按分类：school_overview=2, colleges=3, academic_affairs=14, student_handbook=2, aid_policy=2, life_service=8, service_guides=5）

| 序号 | 语料文件 | 资料名称 | 来源 URL | 获取日期 | 格式 | 拟入库分类 | 采集状态 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | school_overview_01_云南财经大学学校简介.md | 云南财经大学学校简介 | https://www.ynufe.edu.cn/xxgk/xxjj.htm | 2026-12-06 | HTML | school_overview | 已采集 |
| 2 | school_overview_03_职能部门一览.md | 云南财经大学职能部门一览 | https://www.ynufe.edu.cn/jgsz/znbm.htm | 2026-12-07 | HTML | school_overview | 已采集 |
| 3 | colleges_04_云南财经大学学院与教学部门总览.md | 云南财经大学学院与教学部门设置总览 | https://www.ynufe.edu.cn/jgsz/jxbm.htm | 2026-12-06 | HTML | colleges | 已采集 |
| 4 | colleges_05_教学部门一览.md | 云南财经大学教学部门一览 | https://www.ynufe.edu.cn/jgsz/jxbm.htm | 2026-12-07 | HTML | colleges | 已采集 |
| 5 | colleges_11_本科专业简介目录.md | 云南财经大学本科专业简介目录 | https://bkzsb.ynufe.cloud/majorList | 2026-12-07 | HTML | colleges | 已采集 |
| 6 | academic_affairs_08_教务处门户.md | 云南财经大学教务处（本科教学管理）门户 | https://www.ynufe.edu.cn/jwcgb/ | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 7 | academic_affairs_35_中华人民共和国教师法.md | 中华人民共和国教师法 | https://www.ynufe.edu.cn/jwcgb/info/1008/1161.htm | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 8 | academic_affairs_36_国家教育考试违规处理办法.md | 国家教育考试违规处理办法 | https://www.ynufe.edu.cn/jwcgb/info/1008/1141.htm | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 9 | academic_affairs_37_高等教育管理职责暂行规定.md | 高等教育管理职责暂行规定 | https://www.ynufe.edu.cn/jwcgb/info/1008/1131.htm | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 10 | academic_affairs_38_教师资格条例.md | 教师资格条例 | https://www.ynufe.edu.cn/jwcgb/info/1008/1111.htm | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 11 | academic_affairs_41_【教务科】学生重修选课、跟班学习流程.md | 【教务科】学生重修选课、跟班学习流程 | https://www.ynufe.edu.cn/jwcgb/info/1016/39241.htm | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 12 | academic_affairs_42_【教务科】学生修（退）读辅修学位办理流程.md | 【教务科】学生修（退）读辅修学位办理流程 | https://www.ynufe.edu.cn/jwcgb/info/1016/39231.htm | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 13 | academic_affairs_43_【教务科】学生挂牌课、选修课、公选课选课流程.md | 【教务科】学生挂牌课、选修课、公选课选课流程 | https://www.ynufe.edu.cn/jwcgb/info/1016/39221.htm | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 14 | academic_affairs_44_【教务科】休学、保留学籍、复学、退学等办理流程.md | 【教务科】休学、保留学籍、复学、退学等办理流程 | https://www.ynufe.edu.cn/jwcgb/info/1016/39211.htm | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 15 | academic_affairs_45_在校学生中英文成绩证明办理程序.md | 在校学生中英文成绩证明办理程序 | https://www.ynufe.edu.cn/jwcgb/info/1016/39031.htm | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 16 | academic_affairs_46_在校生办理中英文在读证明流程.md | 在校生办理中英文在读证明流程 | https://www.ynufe.edu.cn/jwcgb/info/1016/39021.htm | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 17 | academic_affairs_49_关于进行2025-2026学年秋季学期期中考试及独立开班双学位辅修专业课程期末考试的通知.md | 关于进行2025-2026学年秋季学期期中考试及独立开班双学位辅修专业课程期末考试的通知 | https://www.ynufe.edu.cn/jwcgb/system/_content/download.jsp?urltype=news.DownloadAttachUrl&owner=1980683577&wbfileid=1237BFA067EAA98FE04FDA069375146A | 2026-12-07 | PDF | academic_affairs | 已采集 |
| 18 | academic_affairs_59_关于加强2025-2026学年第二学期本科课程期末考试工作的通知.md | 关于加强2025-2026学年第二学期本科课程期末考试工作的通知 | https://www.ynufe.edu.cn/jwcgb/info/1025/38981.htm | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 19 | academic_affairs_60_关于进行2025-2026学年春季学期期中考试_及提前结束课程期末考试的通知.md | 关于进行2025-2026学年春季学期期中考试 及提前结束课程期末考试的通知 | https://www.ynufe.edu.cn/jwcgb/info/1025/38991.htm | 2026-12-07 | HTML | academic_affairs | 已采集 |
| 20 | student_handbook_53_电子版学生手册（本科生）2026年.md | 电子版学生手册（本科生）2026年 | https://www.ynufe.edu.cn/system/_content/download.jsp?urltype=news.DownloadAttachUrl&owner=2081315717&wbfileid=FA2D9800A047FE5FADF8E719EC402F3E | 2026-12-07 | PDF | student_handbook | 已采集 |
| 21 | student_handbook_58_云南财经大学学生违纪处分条例.md | 云南财经大学学生违纪处分条例 | https://www.ynufe.edu.cn/xsc/info/1391/17876.htm | 2026-12-07 | HTML | student_handbook | 已采集 |
| 22 | aid_policy_51_云南财经大学2026年本科生、研究生校内奖助学金评审结果公示.md | 云南财经大学2026年本科生、研究生校内奖助学金评审结果公示 | https://www.ynufe.edu.cn/xsc/info/1121/19296.htm | 2026-12-07 | HTML | aid_policy | 已采集 |
| 23 | aid_policy_52_云南财经大学2026年本科生、研究生国家和省级奖助学金评审结果公示.md | 云南财经大学2026年本科生、研究生国家和省级奖助学金评审结果公示 | https://www.ynufe.edu.cn/xsc/info/1121/19056.htm | 2026-12-07 | HTML | aid_policy | 已采集 |
| 24 | life_service_06_后勤资产与校园服务.md | 云南财经大学后勤资产与校园服务 | https://www.ynufe.edu.cn/jgsz/hqzc.htm | 2026-12-07 | HTML | life_service | 已采集 |
| 25 | life_service_07_校园服务入口指南.md | 云南财经大学校园服务入口指南 | https://www.ynufe.edu.cn/xyfw.htm | 2026-12-07 | HTML | life_service | 已采集 |
| 26 | life_service_09_图书馆门户与使用指南.md | 云南财经大学图书馆门户与服务 | http://lib.ynufe.edu.cn | 2026-12-07 | HTML | life_service | 已采集 |
| 27 | life_service_39_座位预约系统使用指南.md | 座位预约系统使用指南 | http://lib.ynufe.edu.cn/zn1/fwzn/zwyyxtsyzn.htm | 2026-12-07 | HTML | life_service | 已采集 |
| 28 | life_service_40_学习空间使用指南.md | 学习空间使用指南 | http://lib.ynufe.edu.cn/zn1/fwzn/xxkjsyzn.htm | 2026-12-07 | HTML | life_service | 已采集 |
| 29 | life_service_55_云南财经大学2026—2027学年收费公示表.md | 云南财经大学2026—2027学年收费公示表 | http://www.ynufe.edu.cn/__local/7/0E/7F/136E314F5893EE1F2F71652415A_D4975AFE_205DA.pdf | 2026-12-07 | PDF | life_service | 已采集 |
| 30 | life_service_56_校园管理服务中心各科室负责人及联系方式.md | 校园管理服务中心各科室负责人及联系方式 | https://www.ynufe.edu.cn/__local/C/FB/52/F9F6F442934470C14582B5606FD_579B0242_48D1.pdf | 2026-12-07 | PDF | life_service | 已采集 |
| 31 | life_service_57_安宁校区2026年暑假后勤服务指南.md | 安宁校区2026年暑假后勤服务指南 | https://www.ynufe.edu.cn/__local/A/C6/8E/D6A45B8914E6B937BCF124B619E_4DACB414_78427.pdf | 2026-12-07 | PDF | life_service | 已采集 |
| 32 | service_guides_12_本科招生简章.md | 云南财经大学本科招生简章 | https://bkzsb.ynufe.cloud/recruitBrochure | 2026-12-07 | HTML | service_guides | 已采集 |
| 33 | service_guides_60_学生证补办.md | 学生证补办 | https://www.ynufe.edu.cn/ | 2026-12-10 | HTML | service_guides | 已采集 |
| 34 | service_guides_61_在读与学籍证明开具.md | 在读与学籍证明开具 | https://www.ynufe.edu.cn/ | 2026-12-10 | HTML | service_guides | 已采集 |
| 35 | service_guides_62_校园一卡通挂失补办.md | 校园一卡通挂失补办 | https://www.ynufe.edu.cn/ | 2026-12-10 | HTML | service_guides | 已采集 |
| 36 | service_guides_63_学费住宿费缴纳指引.md | 学费住宿费缴纳指引 | https://www.ynufe.edu.cn/ | 2026-12-10 | HTML | service_guides | 已采集 |

---

## 四、采集与入库规范

1. **文件命名**：`{分类编码}_{序号}_{资料名简称}_{版本或年份}.{pdf|docx|md|txt}`，例如 `ACADEMIC_AFFAIRS_07_学年校历_2026.pdf`。
2. **格式要求**：优先 PDF/DOCX 原件；纯网页内容导出为 Markdown 并保留来源 URL 于文首元信息块。
3. **入库前置**：检查有效字符密度（扫描件需 OCR 或告警）、去重（比对标题+来源 URL）、去除导航/脚本/广告。
4. **来源引用**：文档入库时写入 `publisher`（发布单位）与 `source_url`，保证 AI 回答可回溯。
5. **分类归属**：按§二分类体系选择 `category`；办事类文档同时对齐 `service_guides` 办事分类口径。
6. **更新策略**：校历、政策、入学须知等时效性文档，每年核对官网现行版本，废止旧版并重索引。

---

## 五、待办（线 A 后续）

- [x] 2026-12-07 阶段 7 Step2 已按官网公开网页完成语料采集并落盘 `campus-data/files/`，实际文件清单见§三台账（由 `scripts/sync_corpus_ledger.py` 自动同步）。
- [ ] `campus-data/files/_缺口清单.md` 中记录的主题，待官网可获取正文或由主控提供原件后补齐并重跑台账同步。
- [ ] 对 PDF/扫描件执行有效字符密度校验，低密度文档转 OCR 或标记告警。
- [ ] 与知识库管理员确认最终分类 `category` 建档（`knowledge_categories`），确保与本文档§二编码一致。
