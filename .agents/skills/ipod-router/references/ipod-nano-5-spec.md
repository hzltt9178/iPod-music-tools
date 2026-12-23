# iPod nano 5 与 MP3 元数据约束

本文件解释"为什么必须这样写标签"，以及出问题时如何定位。SKILL.md 只保留操作步骤，字节级细节集中在这里。

## 1. 设备基线

| 项目 | iPod nano 5（2009，带摄像头/FM） |
|---|---|
| 容量 | 8 / 16 GB（本项目目标 16 GB，已用约 2.4 GiB） |
| 屏幕 | 2.2 英寸，240 × 376 |
| 音频格式 | MP3、AAC、ALAC、AIFF、WAV、Audible |
| MP3 上限 | 32–320 kbps（CBR/VBR 均可），采样率 32/44.1/48 kHz |
| 元数据 | 只读文件内嵌标签，不读外部 `.lrc`、不读同目录图片 |
| 歌词 | 读 ID3 的 `USLT`（无时间轴），播放页长按中键切换 |
| 封面 | 读 `APIC`，优先 `type=3`（front cover） |

结论：**一切显示问题都发生在文件里，不在 iPod 上**。先把文件做对，再谈同步。

## 2. 为什么固定 ID3v2.3 + UTF-16

- iPod 这一代固件对 ID3v2.4 的 UTF-8 解码不完整，中文常见两种故障：全角乱码、整段空白。
- v2.3 的文本帧用 `encoding=1`（UTF-16 with BOM），是 iTunes 当年写库的实际格式，兼容性最好。
- 转成 v2.3 时，v2.4 的 `TDRC` 会被 mutagen 自动降级为 `TYER`，不需要手工处理。
- 附带清理：源文件常带 `TSSE=Lavf58.76.100`（ffmpeg 写的编码器标记），一并删掉，避免 iTunes 把它当异常标签。

## 3. 字段映射

| ID3 帧 | 含义 | iPod 上的表现 |
|---|---|---|
| `TIT2` | 标题 | 歌曲名 |
| `TPE1` | 艺人 | 艺人列 / Cover Flow 副标题 |
| `TPE2` | 专辑艺人 | **决定专辑分组**：同 `TALB` 但 `TPE2` 不同，会被拆成多张同名专辑 |
| `TALB` | 专辑 | 专辑名 |
| `TRCK` | 音轨 `n` 或 `n/N` | 专辑内排序；有 `N` 才显示 "3 of 12" |
| `TPOS` | 碟号 | 多碟专辑分组 |
| `TDRC`/`TYER` | 年份 | 专辑年份 |
| `TCON` | 流派 | 流派分类（`(17)Rock` 这类引用编号会被清成 `Rock`） |
| `TCOM` | 作曲 | 简介页 |
| `TCMP` | 合辑标记 `1` | iTunes/iPod 归入 Various Artists |
| `APIC` | 封面 | 正在播放页 / Cover Flow |
| `USLT` | 歌词 | 歌词页（纯文本） |

要点：
- **`TPE2` 比 `TPE1` 更容易被忽略却更影响观感**。合辑请显式用 `--compilation`（脚本会写 `TPE2=Various Artists` + `TCMP=1`），否则每个艺人的曲目会散成独立专辑。
- `TRCK` 写 `n/N` 需要 `N` 真实可信。脚本只在"编号连续覆盖整张专辑"时才补 `N`，避免出现 `323/323` 这种失真数据。

## 4. 封面规则

| 项 | 取值 | 原因 |
|---|---|---|
| 帧类型 | `APIC type=3` | iTunes/iPod 只把 front cover 当专辑封面；`type=0`（OTHER）常被判为"内页图"而不显示 |
| 文本编码 | `encoding=0`（Latin-1） | 仅影响 `desc` 字段，用 ASCII 空串最稳 |
| 格式 | JPEG（baseline） | PNG 体积大且部分固件不解析；带透明通道的 PNG 转 JPEG 会变黑底 |
| 尺寸 | 边长 ≤ 600 px | 屏幕 240×376，600 已足够；超过 1024 会显著拖慢 Cover Flow |
| 体积 | < 400 KB | 每首歌都存一份，10 MB 的无损大图会让 350 首歌多占 3 GB |

实现方式：内嵌 APIC → 同目录 `cover/folder/front/album/封面` 图或目录内唯一一张图 → iTunes 搜索接口。
缩放与转码交给 ffmpeg（`scale=600:600:force_original_aspect_ratio=decrease`），不依赖 Pillow。

## 5. 歌词规则

- 帧：`USLT`，`encoding=1`，`desc=""`，`lang` 按内容选（含 CJK 用 `chi`，否则 `eng`）。
- 内容必须是**纯文本**：`[mm:ss.xx]` 时间轴、`[ti:]/[ar:]/[by:]` 元数据行、`<00:12.00>` 逐字标记全部剔除。
- 保留行序与空行语义；双语歌词（原文 + 译文两行）原样保留，不要"去重"整首。
- 只压掉**紧邻重复**的行，副歌重复属于正常歌词。

## 6. 体积与容量估算

16 GB nano，系统与已有 2.4 GiB 曲库约占 3 GiB，可用约 13 GB。

| 码率 | 每分钟 | 4 分钟单曲 | 350 首约 |
|---|---|---|---|
| 192 kbps | 1.4 MB | 5.6 MB | 2.0 GB |
| 256 kbps | 1.9 MB | 7.7 MB | 2.7 GB |
| 320 kbps | 2.4 MB | 9.6 MB | 3.4 GB |

默认 256 kbps CBR：与 320 kbps 的听感差异在 nano 原配耳塞上基本不可辨，体积省 20%。

## 7. 排查矩阵

| 现象 | 根因 | 定位 / 修法 |
|---|---|---|
| 歌名/艺人乱码 | 标签是 ID3v2.4 + UTF-8，或文本帧编码为 0 | `--verify-only` 看 ID3 版本；重跑本技能即重写为 2.3 |
| 有封面文件但 iPod 不显示 | `APIC type≠3`、PNG、或图 > 1024 px | `--verify-only` 报"封面帧不是 front cover"；`--fix-cover` 原位修 |
| 歌词页空白 | 只有外部 `.lrc`，没写 `USLT`；或 `USLT` 内容是时间轴原文 | 确认 `.lrc` 与 mp3 同名同目录；`--verify-only` 看 USLT |
| 专辑被拆成好几张 | 同 `TALB` 但 `TPE2` 不一致 | 合辑加 `--compilation`；非合辑确认源标签 `TPE2` 统一 |
| 专辑内顺序乱 | `TRCK` 缺失或失真（如顺延编号 166） | 加 `--renumber` 按文件名重排 |
| 时长异常短 | 网易云试听片段（30–60 秒） | 报告备注会给出源时长；重下完整版 |
| 同步后曲目翻倍 | iOpenPod 判重失效 | Sync 前看右上角 Net 值，异常时不要点 Sync |

## 8. 已知边界

- 不支持带 DRM 的 `.ncm`（会员加密格式之外的私有变体）与 `.ape/.wma`。
- 不抓在线歌词：歌词来源只有外部 `.lrc` 或源文件内嵌的 `USLT`，避免匹配错歌。
- 不做响度归一化（会改变动态，且 iPod 无 ReplayGain 支持）。
- 不自动识别多碟：碟号只从源 `TPOS` 读取，缺失时按单碟处理。
- iTunes 接口只用于补封面，命中失败就当"无封面"处理，不阻断流程。

## 9. 外部工具

| 工具 | 用途 | 许可 / 来源 |
|---|---|---|
| `ncmdump.exe` v1.5.1 | `.ncm` 解密 | MIT，github.com/taurusxin/ncmdump |
| `ffmpeg` / `ffprobe` 9.1 | 转码、探测、图片缩放 | LGPL/GPL，本机为 WinGet 安装 |
| `mutagen` | ID3/FLAC/MP4 读写 | GPL-2.0 |
| `iOpenPod` | 写入 iPod 数据库 | GPL-3.0，github.com/TheRealSavi/iOpenPod |
