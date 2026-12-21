# 浏览器知识图谱查看器选型

核查日期为 2026 年 12 月 4 日。以下结论来自项目文档和公开界面，未用私有数据库做连接测试。

## 直接打开 RDF 文件或连接 SPARQL 端点

| 工具 | 本地文件入口 | 数据库入口 | 适用场景 |
| --- | --- | --- | --- |
| Nodica | 文件页支持上传、粘贴或按 URL 加载 Turtle、TriG 和 N-Triples | 在查询页填入支持跨域访问的 SPARQL 端点，运行 `CONSTRUCT` 或 `DESCRIBE` 绘制查询结果 | 已知感兴趣的实体或关系，希望用一条查询控制画布范围。[文件页](https://kvistgaard.github.io/nodica/file-mode.html) · [查询页](https://kvistgaard.github.io/nodica/) · [项目文档](https://github.com/kvistgaard/nodica#two-modes) |
| Ontosphere | 左侧 File 可打开 Turtle、RDF/XML（含以 RDF/XML 编码的 .owl）、JSON-LD、N-Triples | 从 SPARQL 端点或 Fuseki 数据集读取 RDF，在浏览器内存中探索 | 希望搜索实体，在本体类与实例之间切换，或检查推理结果。[在线应用](https://thhanke.github.io/ontosphere/) · [文件与画布](https://github.com/ThHanke/ontosphere#using-the-ui) · [端点加载方式](https://github.com/ThHanke/ontosphere#rdf-data-url) |

Nodica 通过远端查询筛选子图，`SELECT` 保留表格结果。它使用 MIT 许可，可自行托管静态网页。文件模式和查询模式各有独立入口，文件模式的样式设置只保存在当前浏览器。[运行与查询说明](https://github.com/kvistgaard/nodica#running-locally) · [许可证](https://github.com/kvistgaard/nodica/blob/main/LICENSE)

Ontosphere 使用 Apache-2.0 许可，可本地运行。其端点加载器自动识别以 `/sparql` 或 `/query` 结尾的路径，以全图 `CONSTRUCT` 读取默认图和命名图并合并三元组。对于大库，优先使用可限定结果范围的查询界面；若命名图标识对溯源很重要，也应避免用此加载路径检查图归属。[加载行为](https://github.com/ThHanke/ontosphere#rdf-data-url) · [本地运行](https://github.com/ThHanke/ontosphere#get-started) · [许可证](https://github.com/ThHanke/ontosphere/blob/main/LICENSE)

## 属性图连接与其他网络查看器

- **Kineviz（原 GraphXR）**可直连 Neo4j，以及通过 Gremlin 或 openCypher 连接 Amazon Neptune，并支持自托管。其 v3 手册列出的拖放输入包括 CSV、Excel、JSON 和原生视图。本次核查未找到通过标准界面直接打开 Turtle 或 RDF/XML 的官方步骤。适合以属性图数据库为主的团队；如果原始输入是 RDF 文件，需要另外确认导入路线。[产品更名](https://kineviz.com/blog/graphxr-now-kineviz) · [数据库与部署](https://kineviz.com/graph-database-visualization-tools) · [导入手册](https://helpcenter.kineviz.com/user-guides/v3/g-user/data-import/data-import-intro.html)
- **Cytoscape Web** 是可直接使用的浏览器应用，可从 NDEx 打开网络，或从本地导入 CX2、CSV、TSV、TXT、SIF。其 Web 版文件手册没有列出 Turtle 或 RDF/XML，也未在该工作流中说明如何连接通用 SPARQL 端点。适合已有网络边表或 CX2 的场景。名称相近的 Cytoscape.js 是供开发者集成的 JavaScript 图形库。[Web 版源码与应用入口](https://github.com/cytoscape/cytoscape-web) · [Web 版文件手册](https://cytoscape-web.readthedocs.io/en/cy-web-manual-preview/Creating_Networks.html) · [Cytoscape.js](https://js.cytoscape.org/)

## 同时覆盖两类图的产品与可复用组件

**SemSpect** 是与“双输入”最接近的成品。Neo4j 版作为服务器插件运行，浏览器直接探索库中数据。独立 RDF 版在本机运行 Java 服务，从 Turtle、RDF/XML、JSON-LD 等文件建立索引，浏览器可以按类型分组、展开并查询。两条路径使用不同部署方式。RDF 版读取 TriG 和 N-Quads 时会把命名图合并到默认图，依赖图名区分来源时会丢失这层信息。[产品文档](https://doc.semspect.de/) · [Neo4j 版](https://doc.semspect.de/neo4j-plugin/getting-started/) · [RDF 版](https://doc.semspect.de/rdf-server/installation-and-quickstart/)

**Linkurious Enterprise** 可配置 Neo4j、Amazon Neptune、Memgraph、Azure Cosmos DB 等多个数据源，并在它们之间切换。其手册中的 RDF 文件导入属于先把数据装进图数据库的流程。对于希望用户拿到 SOG 导出的 TTL 就能查看的场景，这会多出数据库部署和装载步骤。[管理手册中的连接矩阵与导入说明](https://doc.linkurious.com/admin-manual/latest/page.html)

**Reactodia** 是可以嵌入自有界面的开源 TypeScript 组件。RDF Explorer 示例读取本地 Turtle，SPARQL Navigator 示例通过端点查询远程数据。官方内置数据提供器清单列出了本地 RDF 与 SPARQL；要支持 Neo4j 的原生属性图接口仍需适配。浏览器直连远端时还取决于端点的跨域配置。[组件说明](https://reactodia.github.io/docs/) · [文件示例](https://reactodia.github.io/docs/examples/rdf-explorer/) · [端点示例](https://reactodia.github.io/docs/examples/sparql/) · [数据提供器](https://reactodia.github.io/docs/concepts/data-provider/)

## 用途和主要痛点

| 用户要完成的事 | 观察到的困难 | 对 SOG 的设计启示 |
| --- | --- | --- |
| 业务人员查一个实体、看它与谁相关 | 简单检索最终常落在读属性或比较记录。IEEE VIS 的访谈中有团队报告用户转向了表格。 | 搜索结果用列表，属性用详情页，实体之间的联系用局部图。[访谈论文 §5–6](https://arxiv.org/pdf/2304.01311) |
| 分析人员解释两个实体怎样相连 | ICIJ 用关系图追踪人物、公司与中介；大型点线图很快拥挤。19 位受访者中，9 位明确提到线团现象。 | 从两个对象或已知实体出发，限制关系类型和跳数，保留能解释结论的路径。[ICIJ 实践](https://www.icij.org/investigations/panama-papers/data-tech-team-icij/) · [访谈论文 §5.4](https://arxiv.org/pdf/2304.01311) |
| 领域专家把问题转换成查询 | 即使知道要找什么，也可能不知道数据里用了哪种关系，或不会写查询。一项 Wikidata 任务实验中，可视化构造查询的完成率高于对照界面。 | 在选中实体后显示可展开的关系、方向和类型，用真实样例帮助选择。[IJCAI 研究](https://ijcai.org/Proceedings/2020/666) |
| 建模人员审查本体、定位不符合规则的实例 | 访谈发现，建模人员希望预览模型能支持哪些问题，并把模型约束接入实际数据工作流。 | 让用户从类找到实例，从校验结果跳到出错节点、属性和值，随后返回对应约束。[访谈论文 §6.7](https://arxiv.org/pdf/2304.01311) · [SOG 当前工作流](../README.md) |
| 平台人员接入不同来源，复核结果 | 浏览器端点可能受跨域配置影响。端点可能被全量读入内存。命名图在一些导入路径中被合并。 | 给每个连接器标明读取范围、是否按需查询，以及保留哪些来源信息。[Reactodia 端点示例](https://reactodia.github.io/docs/examples/sparql/) · [Ontosphere 端点行为](https://github.com/ThHanke/ontosphere#rdf-data-url) · [SemSpect 导入说明](https://doc.semspect.de/rdf-server/installation-and-quickstart/) |

上表的痛点来自访谈、任务实验、真实案例或产品导入文档；设计启示是据此提出的假设。IEEE VIS 研究访谈了 19 名从业者，其中 14 人指出终端用户的可视化需求与领域有关。该研究适合解释工作流，很难用来估算需求的市场占比。[论文 §7.1](https://arxiv.org/pdf/2304.01311)

## 与现有 SOG 的衔接

SOG Canvas 已能编辑 OWL 类和属性、导出 Turtle、用 SHACL 校验实例，并从结果跳回 shape。现有房间样例含负面积、缺失标识、窗口关系指向门等案例，适合直接比较现有工具与 SOG 原型。可以请领域专家完成一个具体任务：找出哪个房间的窗口关系有问题，说明期望类型与实际对象，再回到项目确认应改数据还是约束。观察完成率、耗时，以及是否需要另开编辑器或手写查询。Ontosphere 已能从校验报告跳到受影响的节点，可以作为此任务的直接对照。[项目概览](../README.md) · [实例样例](../tests/fixtures/shacl-rooms.ttl) · [Ontosphere 校验](https://github.com/ThHanke/ontosphere#shacl-validation)
