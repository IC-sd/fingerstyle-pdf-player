# 演示版验证与限制

## demo.7 图片谱节奏与滑音

《Call You Tonight》全曲 105 小节，在 `tab-omr-1.14` 识别结果中有 52 小节使用估计节奏，demo.5 为 95 小节。原速 102 BPM，开头四个八分音符占两拍。第 2 小节的空符干延长二弦 1 品，第 3 小节末尾二弦 3 品滑向 5 品。原谱第一音标有人工泛音，当前草稿只读出 5 品。可核听项目中的 `test-results/slide-playback/tonight-slide.wav`。

此次用 15 份原始 PDF 复测了 1,383 小节，需要估计节奏的数量从 429 降至 280。桌面包验证了五首的开头播放和高亮。固定参照来自 14 首曲子的 33 个片段，293 个音符逐个对齐，其中 30 个有完整节奏参照的片段逐拍吻合。报告位于 `test-results/slide-playback`。

## demo.5 历史验证

`0.1.0-demo.5` 使用 `tab-omr-1.12`。该版桌面包重新导入 26 份谱，渲染 116 页。100 个播放段落均发声并高亮，26 份谱默认选中整首。2194 个小节中有 709 个播放时仍需估计节奏。

77 项 TypeScript 和 99 项 Python 测试通过。固定参考的 33 个片段含 293 个音符，另有前后两次审查标注的 8 和 6 个小节。新增的宽字形用例核对《Mr. Broken Heart》第 9 小节的和弦及校正位置。

长音测试覆盖预设百分比、自定义速度、固定 BPM、连续切速、暂停、预备拍、乐曲晚段及循环。9 次持续音观测中，最长连续低于 RMS 阈值的输出为 10.7 ms。60 BPM 中途减半和固定 30 BPM 两项中，下一次实际拨弦分别比按乐谱推算的时刻晚约 52 ms 和 43 ms。测试使用本机 48 kHz 输出、每 128 帧取一次 RMS。详见[修复需求与原谱例子](defect-fixes.md)。

本次识谱相对 demo.4 有 11 首、57 个小节的弦品、技巧或节奏发生变化。原谱参考用例及局部字形已核对，57 个小节尚未全部逐音人工验收。见[逐首变化](../test-results/defect-fixes-2026-11-01/musical-changes-final.json)及[发布验收记录](../test-results/defect-fixes-2026-11-01/release-verification.json)。

历史版本 `0.1.0-demo.4`，内部识谱器 `tab-omr-1.10`。[优化规划](feature-optimization.md) 的 A1 数据保护、A2 播放与已定位识谱错误按下列样本及压力范围验收，汇总见 `test-results/safety-update/release-verification.json`。发布一致性校验严格绑定源码、实际包、worker及证据。

## demo.4 验证记录

- 识谱任务绑定文档和编辑修订，取消后丢弃迟到响应；识谱时背景不可交互，键盘焦点留在模态框。返回结果只合并选区草稿，保留已确认校正、设置和历史。单实例集中写入，保存核对修订号，过期保存报错。
- 按 RAWDICT 字符基线拆分跨弦 `22`，补回《撒野》第二小节末双音；轮廓四分休止恢复后，首小节旋律在前三拍休止后进入。分离弦线与数字，补回《打上花火》的 `2<14>`，首两小节各有8个八分组。
- alphaTab 暂停保留已播放的位置；worker 重建持续音的采样位置和包络，恢复时不再等下一次拨弦才出声。既有原生 Worklet、2000ms 缓冲和谱面优先布局保留。
- 73项 TypeScript、84项 Python 回归通过。期间发现《晴天》第9小节因清除旧提示而被提升状态，已改为准确的轮廓恢复提示，保留待核对；首次失败记录保留在 `test-results/safety-update/first-attempt/`。
- 最终包3次暂停/恢复保留毫秒位置；持续音暂停时RMS为0，恢复后为0.00183且没有新拨弦。181秒位置的暂停确认约217ms，未观测到主线程长任务；4/4、3/4原生预备拍分别约4044ms、3032ms，预备中暂停通过。只覆盖本机与这些片段。
- 最终冻结worker全新导入26份PDF、116页、2194小节通过，只复用OCR文字缓存，未复用旧识谱结果；系统Python设为不可用。逐首首/中/尾及补充段落共100次实际发声并高亮，原始识谱未被听谱改写。
- 旧参考14首33段的293音全部匹配，30个完整时值片段及3组延音关系通过；最终验收另直接重算新增审查8小节。MIDI对照覆盖26首、32个变调夹分组、31262次起音，音高/时序/力度、滑音曲线和终点与原生alphaTab一致。
- 12.12秒原生Worklet PCM压力录音含17次约180ms主线程阻塞及窗口缩放；10ms窗口固定、相对阈值均未检出低RMS中断。桌面冒烟23项、alphaTab专项9项、EXDEV恢复8项、交互5项、识谱缺口9项、依据/历史8项、并发安全5项通过。四份谱在两种窗口下通过10项布局/控制检查，谱面占高度约75.75%–79.79%。播放脚本首轮设置弹层等待不足的失败已归档 `safety-update/first-playback-attempt/`，修正等待后整库重验通过。

原审查 A1–A6 的复现与位置保留在 [审查报告](../test-results/overall-audit-2026-10-24/审查报告.md)。此次修复记录不改写原审查结果。

## 能力边界与后续

26份谱、原有33个参考片段和新增审查8小节均已用于开发；它们是回归集，不能代表陌生字体、扫描件或复杂指弹谱的准确率。demo.4 的字形/逐字符修改使11首的126个区域发生音乐事件变化，净增371个音符，尚未对全部变化逐音人工核验；不能将新增数当作修复正确数。估计节奏小节从770降至709，减少61个同样不等于准确率提升61个。变化明细见 `test-results/safety-update/corpus-change-summary.json`。

按整首及排版来源隔离至少20首新留出谱、对照 TabOMR/oemer_tab 的批次 B 尚未执行，新候选未集成到发布包。

复杂休止、弱起、模糊泛音、多声部和小节边界仍可能需要校正；完整时值与正确音符是不同指标。375段钢弦真实采样保持原样，击勾弦、滑音、闷音仍由引擎近似，没有这些技巧的专用录音，也未实现 Guitar Pro 完整 RSE。批次 C 的全面音色校准仍待完成。

## 历史基线与复现

demo.3（2026-10-24，识谱器1.9）曾全新导入26份PDF、116页、2194小节，98段实际发声/高亮、57项TypeScript及77项Python测试通过；固定参考293音、30个完整片段、3个仅印刷音符片段及3组延音通过。仍有770小节依赖估计节奏。12.12秒PCM指定压力片段未检出断音，四份谱在两种窗口尺寸下谱面占高度约76%–80%；这些结果不自动延用为demo.4验收。归档见 `test-results/baseline-demo3-before-fixes/`，原汇总为 `recognition-release-verification.json`。

既有未经修改的 PDF-to-GP5 对照：26份均生成GP5，相同30个完整参考片段中10个音符、时值完全吻合，因此保留局部节奏代码，未整体替换识谱器。详情见 `test-results/upstream-comparison/report.json`。

```powershell
node scripts/validate-units.mjs
$env:GUITAR_CORPUS_WORKERS='1'
node scripts/recognize-corpus.mjs
$env:GUITAR_PLAYBACK_LIBRARY=(Get-Content test-results/playback-corpus/current-run.json -Raw | ConvertFrom-Json).library
node --import tsx scripts/corpus-playback.mjs
python -B scripts/benchmark_scores.py --scores test-results/playback-corpus/scores
node --import tsx scripts/audit-guitar-midi.mjs
node scripts/continuity-desktop.mjs
node scripts/compact-score-desktop.mjs
$env:GUITAR_TEST_PACKAGE='1'
node scripts/pause-desktop.mjs
node scripts/safety-desktop.mjs
foreach ($check in @('smoke','alphatab-desktop','storage-desktop','features-desktop','gaps-desktop','research-desktop')) { node "scripts/$check.mjs" }
node scripts/speed-continuity-desktop.mjs
python -B scripts/verify_release.py --defect-fixes
```

最终验收入口严格核对源码、包、worker、参考数据及录音哈希；缺少当前版本报告会失败。所有测试使用隔离数据目录，`D:\yingyong\吉他` 及用户研究资料保持只读。
