# 功能设计、逐项优化与开源选型

更新：2026-11-20；开源资料查证与审查基线：2026-10-24。范围保持六弦民谣指弹，围绕 PDF → 识谱 → 播放 → 选段慢练。本文列出优化设计、实施顺序及进度，待办不计为已实现功能。

依据：[当前设计](design.md)、[整体审查](../test-results/overall-audit-2026-10-24/审查报告.md)。基线 26 份谱共 2194 小节，其中 770 小节依赖估计节奏；98 段出声测试通过，新增读图抽查仍发现漏音与漏休止。现有参考集已用于开发，不能代表陌生谱准确率。

demo.5 已处理 F05 的符干误读、F07 的局部人工泛音提示及播放中变速切断长音的问题。[修复需求](defect-fixes.md)与[验证记录](validation.md)列出对应的谱例和测量方法。

## 1. 按功能拆分

P0：先处理丢校正、静默漏音和暂停回退；P1：提高陌生谱识别与练习体验；P2：表现力和资源优化。模块编号不是实施顺序，优先级也与审查报告的缺陷严重级别分开记录。

| 功能 | 已有设计 / 当前缺口 | 优化后的设计 | 对应开源项目与用法 |
|---|---|---|---|
| F01 导入与乐谱库 | 只读 PDF、副本、哈希去重、后台识谱、进度与取消；demo.4 加任务/修订守卫，陌生排版能力仍不足 | 按页区分矢量、图片和混合内容，重导入保留校正 | [PDF.js](https://github.com/mozilla/pdf.js)、[PyMuPDF](https://github.com/pymupdf/PyMuPDF)已接入；[XState](https://github.com/statelyai/xstate)作生命周期参考。P0/P1 |
| F02 原谱显示 | 原图、高亮、跟随；默认收起辅助面板，demo.4四谱两窗口实测谱面占高度约75.75%–79.79% | 原谱持续作为主视图，按需显示校正项和错误位置；按可见区加载并复用位图 | PDF.js；[pdf-score](https://github.com/M1ku666/pdf-score)研究翻页、跳小节与练习交互。P1 |
| F03 小节定位与跨页框选 | 定位、框建、拆分、合并、删除、双向跨页拖选与自动滚动 | 稳定小节 ID 与页面坐标；边界调整只使受影响区域失效；布局与音符错误分开修正 | [PDF-to-GP5](https://github.com/F100Pilot/PDF-to-GP5)定位流程、pdf-score 的小节操作思路。P1 |
| F04 矢量谱音符识别 | demo.4 已按 RAWDICT 字符基线拆分，恢复《撒野》跨弦 `22`；无法解释的数字保留歧义 | 继续组合双位品和和弦，保留原文、字形框与歧义，增加陌生字体验证 | PyMuPDF 的 [RAWDICT / chars](https://pymupdf.readthedocs.io/en/latest/textpage.html#TextPage.extractRAWDICT)已采用；PDF-to-GP5 作交叉对照。P0/P1 |
| F05 图片谱与陌生字体 | 模板、多个尺寸复核、可选模型；demo.4 补回《打上花火》与弦线粘连的人工泛音数字 | 继续分离弦线、数字和技巧符号；增加检测模型与数字分类候选，保留音符位置；经结构校验后进入候选结果 | 待试验：[TabOMR](https://github.com/christelle5/tabomr)的目标检测 + 数字 CNN；[oemer_tab](https://github.com/KazmaWed/oemer_tab)的组合谱识别。P1 |
| F06 节奏、休止、多声部与连接 | 符干/符梁、附点、连音、最多四声部、跨行/页延音；demo.4 补轮廓四分休止，其他休止、弱起仍有缺口 | 继续识别轮廓字形；休止独立成事件；保留弱起、声部和连音关系；未知时值不凑拍，估计播放仍须明确同意，不自动确认 | 已采用 PDF-to-GP5 节奏子集；oemer_tab 的组合谱对齐；[Audiveris](https://github.com/Audiveris/audiveris)作五线谱辅助；[music21](https://github.com/cuthbertLab/music21)作语义验证。P0/P1 |
| F07 调弦、变调夹、拍号与导航 | 特殊调弦、段落速度/变调夹、反复与 D.S./D.C./Fine/Coda | 统一音高和拍单位；明确人工泛音的绝对触点与内部相对触点换算；先展开可检查的演奏序列 | [alphaTab](https://github.com/CoderLine/alphaTab)保留演奏能力；music21 作离线 MusicXML/声部语义对照。P1 |
| F08 播放、暂停、停止与定位 | alphaTab + 原生 AudioWorklet；demo.4 暂停持位并重建持续音，快速停止竞态已补 | 保留统一音频 tick；继续核对定位与循环边界；旧任务、旧渲染和迟到事件不能覆盖当前播放 | alphaTab 固定源码构建补丁已采用；[XState invoked actors](https://stately.ai/docs/invoke)作生命周期参考；[Tone.js](https://github.com/Tonejs/Tone.js)研究音频时钟调度。P0/P1 |
| F09 整曲与循环练习 | 默认整首；起止小节、框选与循环可用 | 一个范围驱动 PDF、数字谱和声音；重复小节区分演奏次数；循环边界核对尾音与第一拍 | alphaTab 的 playback range、loop 与 tick；pdf-score 的 A/B 练习交互参考。P1 |
| F10 变速、节拍器与预备拍 | 原谱百分比 / 固定 BPM、节拍器、一小节预备拍 | 标明 BPM 拍单位；慢速保留段落速度关系；核对 6/8 等拍号的节拍分组；恢复与预备拍共享位置状态 | alphaTab 原生速度与预备拍；Tone.js 作节拍调度参考。P1 |
| F11 民谣吉他音色与细节 | 375 个钢弦采样、六弦路由、三档力度与自然延续；部分技巧由引擎近似 | 核对实际采样、NoteOff、同弦止音、泛音音高与包络；区分旋律/低音力度；专用技巧音色须有对应录音 | 保留 [Meta Open Sound](https://github.com/facebookincubator/Meta-open-sound)；参考 [tabrender](https://github.com/Grawl/tabrender)的包络与技巧事件；用 [SpessaSynth lib](https://github.com/spessasus/spessasynth_lib) / [sfizz](https://github.com/sfztools/sfizz)做对照。P1/P2 |
| F12 校正、撤销与修订历史 | 音符/结构编辑、修订树和重启恢复；demo.4 加背景 inert、焦点循环、任务修订守卫，只合并选区草稿 | 继续统一校正命令入口，保留历史分支；业务修订校验作为最后防线 | [fretwork](https://github.com/bubiche/fretwork)的 Command/apply/undo；[focus-trap](https://github.com/focus-trap/focus-trap)、XState 作参考，当前使用最小原生守卫。P0/P1 |
| F13 保存、恢复与任务并发 | JSON 排队、EXDEV 恢复、旧版升级；demo.4 加单实例、保存修订检查和取消后迟到结果丢弃 | 主实例集中写入，保存核对 expectedRevision；继续保护 EXDEV、首次快照和历史恢复 | [Electron 单实例示例](https://www.electronjs.org/docs/latest/tutorial/launch-app-from-url-in-another-app)已采用；XState 作参考。P0/P1 |
| F14 陌生谱验证与交付 | demo.4 的157项单测、26谱全新导入及100段播放通过；已将原审查案例及隐藏控件纳入回归 | 按整首、制谱来源、字体隔离留出集；分别统计漏音、错弦、休止、起拍、时值和技巧错误；最终包保留失败状态 | [Playwright](https://github.com/microsoft/playwright)已采用；[fast-check](https://github.com/dubzzz/fast-check)、[Notes2Tone](https://github.com/dasrinkana/notes2tone)的多引擎评测结构待试验。P0/P1 |

F04–F07 的技巧覆盖逐项保留：自然/人工泛音、延音、装饰音、击勾弦、滑音、闷音、扫弦与打板。每类分别验证识别和演奏；识别出技巧名称不等于已经具备相应真实采样。

跨模块维护：更新正式冒烟/存储脚本的面板展开步骤，把审查 A1–A6 纳入回归；处理 PDF.js 依赖告警时同步核对 worker、字体资源和渲染。审查已记录现有 CSP 缓解，尚未确认应用存在可利用路径。

## 2. 识谱项目的实际选型

状态统一为：**已集成**、**已运行对照但未采用**、**待试验**、**仅参考**。同一项目的子集和完整引擎可以有不同状态。

| 项目 / 状态 | 最值得采用的部分 | 适配边界与决定 |
|---|---|---|
| [PDF-to-GP5](https://github.com/F100Pilot/PDF-to-GP5)：节奏子集已集成；完整引擎已运行对照但未采用 | PDF/图片 TAB 的符干、符梁、休止、技巧与 GP 输出链路 | 固定版本 [MIT](https://github.com/F100Pilot/PDF-to-GP5/blob/260f8a407865d7baea9814278d42e9220625ef5b/LICENSE)。现有本地对照仅 10/30 完整参考片段吻合，继续局部引入；上游也存在间距估时。 |
| [TabOMR](https://github.com/christelle5/tabomr)：待试验 | 目标检测定位谱线、数字和时值符号，再用 CNN 识别数字 | [代码 MIT](https://github.com/christelle5/tabomr/blob/main/LICENSE)；依赖 [Ultralytics](https://github.com/christelle5/tabomr/blob/main/requirements.txt)，其 [AGPL-3.0](https://github.com/ultralytics/ultralytics/blob/main/LICENSE)及权重来源需随部署核查。尚未在本项目运行。 |
| [oemer_tab](https://github.com/KazmaWed/oemer_tab)：待试验 | 六线谱数字检测、五线谱节奏向 TAB 传递、MusicXML 与调试叠图 | [代码 MIT](https://github.com/KazmaWed/oemer_tab/blob/main/LICENSE)。先用于组合谱；纯 TAB 另补节奏。[build_tab.py](https://github.com/KazmaWed/oemer_tab/blob/main/oemer_tab/build_tab.py)会把部分未检测到品位的位置转为休止，应改为缺失候选；入口固定 tempo=90，应使用本项目元信息。尚未实测。 |
| [Audiveris](https://github.com/Audiveris/audiveris)：仅参考 / 五线谱辅助候选 | 五线谱识别、符号关系与原图校正 | AGPL-3.0；官方[六线谱说明](https://audiveris.github.io/audiveris/_pages/guides/specific/tablature/)明确该区域被识别后忽略后续处理，不能直接替代 TAB 识别。 |
| [kk9293/guitar-tab-omr](https://huggingface.co/kk9293/guitar-tab-omr)：已有可选本机适配，继续研究 | 单行 TAB 编码、约束解码和训练评测思路 | 权重标记 `license: other`，分发许可未确认，单列为研究模型。偏清晰数字导出谱，作者明确不保证任意扫描件；不归入可直接打包的开源组件。 |

适配判断基于上游代码和说明。新候选的陌生谱精度、耗时、内存与打包成本，须用同一留出集试验后再决定接入。

## 3. 播放与交互组件的采用方式

| 项目 / 许可核查 | 状态与采用方式 |
|---|---|
| [PDF.js](https://github.com/mozilla/pdf.js) / Apache-2.0；[PyMuPDF](https://github.com/pymupdf/PyMuPDF) / AGPL-3.0 或商业授权 | 已集成。保留 PDF 显示与坐标解析，demo.4 已采用逐字符基线拆分修复跨弦漏音。 |
| [alphaTab](https://github.com/CoderLine/alphaTab) / 固定 1.8.4 的 [MPL-2.0](https://github.com/CoderLine/alphaTab/blob/v1.8.4/LICENSE) | 已集成。保留数字谱、播放、反复、循环与变速；demo.4 加固定哈希构建补丁，修复生命周期、暂停位置与持续音恢复。 |
| [Meta Open Sound](https://github.com/facebookincubator/Meta-open-sound) / CC0-1.0 | 已集成。保留钢弦录音，用原 SFZ 六弦/力度映射核对 SF2 路由。 |
| [SpessaSynth lib](https://github.com/spessasus/spessasynth_lib) / Apache-2.0 | 待试验。支持 SF2/SF3/DLS；[WorkletSynthesizer](https://spessasus.github.io/spessasynth_lib/)用于同 MIDI、同音源对照，是否替换由实测决定。 |
| [sfizz](https://github.com/sfztools/sfizz) / BSD-2-Clause，依赖另列许可 | 待试验。直接演奏 SFZ 的后续候选；C++/原生集成和打包成本较高。 |
| [tabrender](https://github.com/Grawl/tabrender) / MIT，音频资源分别核查 | 仅参考。[包络代码](https://github.com/Grawl/tabrender/blob/main/soundfont/sf2envelope.py)有实际诊断价值；主要面向电吉他 DI/离线渲染，当前只借鉴包络与技巧路由。 |
| [fretwork](https://github.com/bubiche/fretwork) / MIT，模型和 SoundFont 另述 | 仅参考。在 alphaTab 上构建命令式编辑和撤销；输入以 GP 等结构化谱为主。 |
| [XState](https://github.com/statelyai/xstate)、[focus-trap](https://github.com/focus-trap/focus-trap) / MIT | 仅参考，尚未引入依赖。demo.4 先实现任务序号/修订守卫、原生 inert 和键盘焦点循环，完整状态库按后续复杂度决定。 |
| [music21](https://github.com/cuthbertLab/music21) / BSD-3-Clause，附带谱库各有版权 | 待试验。离线校验声部、时值和 MusicXML，使用自有参考谱，不加入实时音频链路。 |
| [Tone.js](https://github.com/Tonejs/Tone.js) / MIT | 仅参考。借鉴音频时钟调度，应用保持一个权威播放时钟。 |
| [pdf-score](https://github.com/M1ku666/pdf-score) / 根目录未发现 LICENSE，package.json 未声明许可 | 仅参考。研究翻页、小节跳转、伴奏和变速交互，暂不复制代码，不作为音符识别器。 |
| [Playwright](https://github.com/microsoft/playwright) / Apache-2.0；[fast-check](https://github.com/dubzzz/fast-check)、[Notes2Tone](https://github.com/dasrinkana/notes2tone) / MIT | Playwright 已集成；后两者待试验。补充并发操作序列生成和多引擎评测；Notes2Tone 指标还需补 TAB 弦号、品位、泛音与休止起拍。 |

## 4. 统一约定与实施顺序

识谱数据分层：原始符号及坐标 → 带依据的音符/休止/声部事件 → 演奏序列 → MIDI/音频。alphaTab 保留为演奏层，PDF 始终显示原谱。候选不能因“合计满拍”提升为已核对。

任务至少携带 `jobId + documentId + baseRevision + measureIds`，返回未确认小节的候选增量。提交时核对任务、文档和受影响小节修订；遇到人工修改保留人工版本，取消后丢弃迟到结果。初步实现同时锁定识谱期间的鼠标、键盘和业务写入口，以修订检查作最后防线。

| 批次 / 进度 | 实施内容 | 验收条件 |
|---|---|---|
| A1 数据保护 · 本轮样本通过 | F12/F13：识谱覆盖、焦点穿透、单实例、保存修订检查 | 审查 A1/A4 在实际发布包不再复现；原 EXDEV 恢复、快照、重启历史仍通过。 |
| A2 播放与已定位识谱错误 · 本轮样本通过 | F08：暂停回退；F04/F06：逐字符、轮廓休止；F05：泛音数字 | 暂停 tick、显示和恢复实际起音一致；《撒野》双音恢复、旋律在休止 3 拍后进入；《打上花火》首小节 8 个八分组及泛音匹配；原参考不退步。 |
| B 陌生谱候选试验 · 待实施 | 对 TabOMR、oemer_tab 和现有识谱器使用同一新留出集，记录每个失败位置 | 建议首批新增至少 20 首，按来源/字体整首隔离，覆盖纯 TAB、组合谱、扫描、轮廓字形、泛音、多声部；数量是待执行目标。接入取决于漏音、时值、耗时和许可结果。 |
| C 练习与音色 · 仍有待办 | F02/F03/F09/F10/F11：整曲默认、边界循环、变速、全面音色校准 | 50%/75%/100%/自定义速度音高一致；跨页循环、预备拍位置一致；同 MIDI 同音源比较起音、余音、同弦止音和泛音；最终包再做 PCM 压测。 |

留出谱不能从已用于调参的 26 份中随机切几个小节充当“陌生谱”。原有 293 音是开发回归集；12.12 秒 PCM 仅覆盖指定压力片段，均继续保留其验证边界。

demo.4 进度：A1/A2 专项验收已通过，含157项单测、26谱新导入、100段发声高亮、暂停/持续音与预备拍、EXDEV恢复和PCM压测，结果与限制见 [validation.md](validation.md)。本轮11首126区域发生音乐事件变化，尚未全部逐音人工验收；估计节奏小节为709个，数量变化不当作准确率。B 的新识谱候选尚未安装试跑；C 的全面技巧音色校准尚未完成。

调研采用 Exa 四个方向检索 24 条结果，筛去非一手来源，再读取官方文档、源码和 LICENSE。原始证据：`.cache/reference/feature-research-2026-10-24/exa-evidence.json`。许可记录为 2026-10-24 查证结果，实际引入时按固定版本及各依赖复核。
