# 弦间 0.1.0-demo.8 识谱与播放验收

这次对同一批 30 份 PDF 分别运行原版识谱器 1.14 和新版 1.15。两个版本的识谱结果均用新版播放器的同一套校验规则统计。原谱按只读方式打开，测试使用独立乐谱库。

| 检查内容 | 1.14 | 1.15 |
| --- | ---: | ---: |
| 小节数 | 2,398 | 2,398 |
| 时值完整、无需估拍 | 1,881 | 2,119 |
| 需要估拍 | 516 | 279 |
| 无法生成试听 | 1 | 0 |
| 起始速度与页首参考相符 | 19 / 30 | 30 / 30 |
| 起始变调夹与参考相符 | 28 / 30 | 30 / 30 |
| 六弦调弦与参考相符 | 28 / 30 | 30 / 30 |

时值完整表示各声部可按已读取的时值组成小节，允许弱起和装饰音。即使拍数正确，仍可能读错音高、弦位、滑音、击勾弦、拍弦或延音。页首对照按未注明变调夹时为 0 品、未注明特殊调弦时为标准调弦计算。没有测算整曲逐音准确率。

## 实际改善与需复核处

- 《Sincerely》按谱面第 8、22、36、54、66、73 小节的变调夹切换音高。局部练习从当前段落的夹位开始。重复经过同一小节时回到该处的夹位。
- 《打上花火》采用全弦降半音。《静悄悄》从一弦到六弦依次为 E♭、B♭、F、E♭、G、C。特殊调弦会影响整首音高，建议播放前先看设置。
- 《诀别书》恢复靠近左边线的起始和弦，需估拍从 27 小节降至 7 小节。《撒野》识别第 47–48 小节的三连音，需估拍从 19 小节降至 4 小节。
- 《愿与愁》第 61 小节是跨小节延续的三弦空弦全音符。《The Way I Still Love You》开头有两处无品位数字的延音拍，MIDI 不应重复拨弦。
- 《拼凑的断音》还需复核 33 个小节。第 8 和 46 小节以前拍数凑齐，却存在多余休止或漏读延音。新版将这两处列为估拍，五线谱与六线谱对齐仍有改进空间。
- 音符和节奏的固定标注来自 14 份 PDF 的 33 段。30 段有完整音符和时值标注，另 3 段只标了印出的品位数字。后一组单独列出新增的 2 个无数字延音，不把它们计为重新拨弦。原有标注和源文件哈希不变。

## 开源方案与取舍

- [PDF-to-GP5](https://github.com/F100Pilot/PDF-to-GP5) 的符干、符梁与延音读取已在项目中使用。新版保留包含附点的原有读法，只有读法不完整时才尝试用矢量符梁补回时值。两种渲染尺寸要一致，结果仍可核对。
- [scan-to-gp](https://github.com/caoterry/scan-to-gp) 的重复读取思路用于交叉核对。图片谱按不同尺寸读取，相同位置、弦号与品位互相印证后才采用补读结果，分歧保留在候选列表。
- [guitar-tab-omr](https://github.com/LIU9293/guitar-tab-omr) 保留为用户可选的本地整行模型。行内小节数不能对齐时保留已有谱面。基础播放不需要下载权重，也不上传 PDF。
- [alphaTab](https://github.com/CoderLine/alphaTab) 负责数字谱、连音和 MIDI。每次开始播放前给六弦各音轨重新应用段落夹位，保留谱上原品位，同时按调弦和夹位计算实际音高。
- [TabScribe](https://github.com/ejq17/tabscribe) 提供了按小节评估的开源参考。这里将页首、固定片段、全曲 MIDI 与桌面音频分开检查，避免仅凭能播放就推断识谱正确。

## 在开发机上复测

先用 `npm run build`、`npm run build:worker` 和 `npm run package` 生成桌面版。运行以下 PowerShell 命令会新建测试乐谱库，保留已有校正。完整语料测试依赖本机原 PDF 和测试目录下的标注。

```powershell
npm test
node scripts/recognize-corpus.mjs
$library = (Get-Content -Raw test-results/playback-corpus/current-run.json | ConvertFrom-Json).library
npm run test:transcription -- --scores "$library"
python -X utf8 -B scripts/benchmark_scores.py --scores "$library" --baseline .cache/omr-eval/before
$env:GUITAR_PLAYBACK_LIBRARY = $library
npm run test:packaged-audio
npm run verify:release
```

如保留了旧版识谱结果，可以给 `test:transcription` 增加 `--baseline .cache/omr-eval/before`。新版检查逐曲生成 MIDI 并验证每个小节都有播放位置，默认按纸面顺序。反复、跳转和特殊演奏技法请对照原谱检查。输出包括 `test-results/识谱核对清单.md`、`test-results/transcription.json` 和 `test-results/recognition-benchmark.json`。
