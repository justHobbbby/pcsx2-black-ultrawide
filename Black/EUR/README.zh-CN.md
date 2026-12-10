[English](README.md) | 中文

# BLACK — 21:9 超宽屏 + 实时 FOV（PCSX2）

基于 PCSX2 官方 16:9 宽屏补丁（No.47；PAL 移植：Some Chump），为《BLACK》（欧版）提供 21:9
真宽高比（Hor+）补丁。官方补丁提供宽屏数据字；本项目补充 21:9 投影常数、FOV 调节
以及可选的实时 FOV 工具。

游戏 `SLES-53886` · CRC `ADDFF505` · 补丁文件名必须是 `SLES-53886_ADDFF505.pnach` ·
目标环境 PCSX2 2.8.x（已审计 2.8.2）；运行时检查见 docs/TESTING.md，由用户手动完成。

pnach 可以单独使用。实时调节需要 PINE，且仅支持 Linux/Windows。

## 下载

| 比例 | 分辨率 | 文件 |
| --- | --- | --- |
| 21:9 (UWFHD) | 2560×1080 | [下载](patches/21-9_2560x1080/SLES-53886_ADDFF505.pnach) |
| 21:9 (UWQHD) | 3440×1440（默认） | [下载](patches/21-9_3440x1440/SLES-53886_ADDFF505.pnach) |
| 21:9 (UW4K) | 3840×1600 | [下载](patches/21-9_3840x1600/SLES-53886_ADDFF505.pnach) |
| 21:9 | 2520×1080 | [下载](patches/21-9_2520x1080/SLES-53886_ADDFF505.pnach) |

四个下载都是 **A 方案**（线性 HUD 缩放）。替代方案只提供 3440×1440：

- [B 方案](patches/alt/SLES-53886_ADDFF505_B.pnach) — `1/sqrt(A)` HUD 缩放。
- [社区风格](patches/alt/SLES-53886_ADDFF505_COMMUNITY.pnach) — 保留官方 16:9 投影，
  使用社区 `1.75` FOV 系数，再拉伸到面板。

`patches/alt/` 里的文件名故意**不**匹配可部署名称，避免 PCSX2 意外同时加载两个文件。
要使用时，把它重命名为 `SLES-53886_ADDFF505.pnach`（覆盖原文件）并重启游戏。FOV 对话框
只调整 FOV：它会检测已安装的 pnach，不会改变分辨率或方案；要更换方案请替换 pnach
（或使用命令行）。同一时间只能启用一个超宽屏组。

## 安装

1. 在 PCSX2 中把 **图形 → 宽高比** 设为 **Auto 4:3/3:2**。pnach 会设置
   `gsaspectratio=W:H`；在 `Auto 4:3/3:2` 下，PCSX2 会使用补丁里的目标宽高比。
2. 把对应分辨率的 pnach 放进 PCSX2 的 `patches` 目录，文件名保持为
   `SLES-53886_ADDFF505.pnach`。

   **小提示：** 在 PCSX2 中打开 **工具 → 打开数据文件夹**，`patches` 文件夹就在里面。

   - Flatpak：`~/.var/app/net.pcsx2.PCSX2/config/PCSX2/patches/`
   - Linux：`~/.config/PCSX2/patches/`
   - Windows：`Documents\PCSX2\patches\`
3. 在游戏补丁列表中：
   - **取消勾选**官方 `Widescreen 16:9` 组。
   - **只勾选一个** `Ultrawide 21:9 <分辨率>` 组。
   - 第一轮测试保持 `[60 FPS]`、`[Video Mode]`、`[No Blur While Reload]` 关闭。

> 官方 `Widescreen 16:9` 组会被全局「启用宽屏补丁」设置自动启用，并写入相同地址。
> 在游戏补丁列表里取消勾选即可屏蔽。同时启用官方组和超宽屏组会造成宽高比/HUD 数据字
> 冲突。

如果替换 pnach 或改变组名（分辨率或社区方案），PCSX2 可能会丢失该游戏的补丁选择；
请在修改后重新勾选对应的组。

## 实时 FOV

实时调节会改变运行中游戏的 FOV 基准值，并把同一个值写入 pnach，供下次启动使用。
运行时的修改只做**数据写入**：pnach 在启动时安装一次静态桥接，之后游戏直接读取共享的
FOV 浮点槽。没有 PINE 时，工具仍会修改 pnach：重启游戏后生效。

对话框只调整 FOV。它会读取已安装的 pnach 并显示
`Patch: 3440x1440 · method A`（或检测到的分辨率/方案）。如果没有安装本项目的 pnach，
或文件属于其他项目/不完整，对话框会显示提示并禁用 **Apply**；请安装或替换
`SLES-53886_ADDFF505.pnach` 后重新打开工具。对话框不会更改分辨率、方案，也不会重建
pnach。

### 启用 PINE

1. PCSX2 → **设置 → 高级 → 启用 PINE**；把 **PINE 端口（Slot）** 设为 **28011**。
2. **完全退出 PCSX2 再重新启动**（或重新加载/切换游戏）。仅点击「应用设置」不会启动
   PINE 监听。
3. 启动《BLACK》，然后打开 FOV 工具。

> **安全提示：** PINE 是未认证的本地调试端口。启用期间，任何以你的用户身份运行的程序
> 都可以读写模拟器内存并请求存档状态。只在使用 FOV 工具时启用，用完请关闭。

### 启动工具

手动运行 `tools/fov-linux.sh`（Linux）或 `tools/fov-win.bat`（Windows）即可。没有
全局热键，也没有系统服务：对话框只在你想用的时候打开。

- 如果《BLACK》已在 PCSX2 中加载且 PINE 已开启，**Apply** 会实时写入游戏，并把同一个
  值保存到 pnach。新版补丁在启动时安装静态 `lui/lwc1` 桥接：游戏改为读取一个共享的
  FOV 浮点槽，不再每帧从旧的 `lui` 立即数生成 FOV。实时 Apply 会同时更新该浮点槽和
  玩家 FOV 字段，因此不会在变更前后的值之间来回闪烁，也不需要 25 Hz keeper。
- 否则 **Apply** 只修改 pnach，新的 FOV 在下次启动时生效。

对话框已经打开时再次启动，会直接把已有窗口提到前面。

在 GNOME Wayland 下，对话框可能会出现在全屏游戏后面（第一阶段限制）。如果发生这种
情况，用 **Alt-Tab** 或 **Super** 把它切到前面。Windows 通常会把对话框置前；独占全屏
游戏仍可能被最小化。

### 一次 Apply

**Apply** 会重新探测 PINE 并选择模式：

| 情况 | Apply 的行为 |
| --- | --- |
| PINE 已连接到《BLACK》，游戏运行/暂停，CRC/序列号匹配，且未瞄准 | **实时 + 补丁文件。** 把新基准写入运行中的游戏，并把同一 FOV 保存到 pnach。标题：`Applied live and updated the patch file.` |
| PCSX2 未运行 | **仅补丁文件。** `Updated the patch file only.` 下次启动生效。 |
| PINE 已关闭 | **仅补丁文件。** `Updated the patch file only.` 启用 PINE 并完全重启 PCSX2。 |
| PINE 已启用但未监听 | **仅补丁文件。** `Updated the patch file only.` 完全重启 PCSX2 或重新加载游戏。 |
| 未加载游戏 | **仅补丁文件。** `Updated the patch file only.` 启动《BLACK》。 |
| 其他游戏 / CRC 或序列号不匹配 | **仅补丁文件。** `Updated the patch file. No game memory was touched.` |
| 正在瞄准（ADS） | **仅补丁文件。** `Patch file updated. Live FOV was skipped while aiming.` 松开瞄准后再按 Apply。 |
| 玩家/相机指针未就绪（菜单、过场、加载中） | **仅补丁文件。** `Patch file updated. Live FOV was skipped.` 进入游戏玩法后再试。 |
| 实时写入回读不一致 | **Patch file updated, but the live write could not be verified.** pnach 是正确的；重启游戏。 |

结果一定会说明实际运行的模式。实时状态徽标只是提示；Apply 会重新探测。

## A / B / 社区方案：对比什么

A 和 B 都使用真宽高比和 Hor+：垂直 FOV 与垂直构图不变，水平视野变宽。两者只有 HUD
缩放字不同。

| 方案 | HUD 缩放 | 组名 | 用途 |
| --- | --- | --- | --- |
| **A**（默认） | `k=(4/3)/A`（线性） | `Ultrawide 21:9 WxH` | 默认。HUD 更靠画面中央。 |
| **B** | `k2=1/sqrt(A)` | 与 A 相同 | HUD 比 A 更宽。觉得 A 太窄时使用。 |
| **社区** | `k=0.75`（保留 16:9） | `21:9 community-style WxH` | 兜底：16:9 渲染后拉伸到面板。HUD 会被拉开。 |

手动流程：

1. 用 **A** 截取同一个场景（圆形物体加门框最直观）。
2. 把已安装的 pnach 替换为 **B**（将 `patches/alt/SLES-53886_ADDFF505_B.pnach`
   重命名为 `SLES-53886_ADDFF505.pnach`，或使用命令行）并重启游戏，截取同一场景。
3. 对比 HUD 位置/裁切、物体圆度、垂直构图和边缘剔除。A 太窄就试 B；B 太宽或被裁切
   就保留 A。
4. 如果 A/B 出现剔除、突然出现或不可接受的 HUD，再试社区兜底。它不是真宽高比：
   物体可能看起来更宽，HUD 会被拉开。

完整手动流程见 [docs/TESTING.md](docs/TESTING.md)。

## 注意事项

- **存档状态（savestate）会携带旧的 FOV 指令。** 加载旧存档可能让 pnach 的 FOV 回退。
  检查 FOV 持久化时请使用全新启动。
- **从旧补丁升级后需要重新启动一次游戏。** 无闪烁桥接由 `patch=0` 在启动时安装；工具
  会自动迁移补丁文件，如果当前运行的仍是旧立即数代码，会提示重启一次。
- **关卡加载、重生、ADS 和武器切换都读取同一个实时浮点槽。** 它们不再恢复不同的启动
  FOV，也不会与周期性 keeper 互相覆盖。
- **60 FPS 是可选项，与 21:9/FOV 无关。** 可能需要 EE 超频（约 180%）。请单独测试；
  如果速度、物理或音调发生变化，请关闭。
- **真宽高比可能暴露剔除或 pop-in**，这些在 16:9 相机下被遮住了。无法接受时使用社区
  兜底。
- **同一时间只允许一个 PINE 客户端。** 使用 FOV 工具时请关闭其他 PINE 工具。
- **没有 macOS 实时工具。** pnach 文件与平台无关；实时调节仅支持 Linux/Windows。
- **运行时检查由用户手动完成。** 本 README 描述的是预期行为，不声称 C0–C12 已通过。
  这些检查由用户执行。

## 工具与文档

- Linux 对话框：`tools/fov-linux.sh`（需要 Python 3 + Tkinter；仅调整 FOV，检测已安装的 pnach）。
- Windows 对话框：`tools/fov-win.bat`（使用系统自带 PowerShell 5.1，无需安装；仅调整 FOV）。
- 命令行：`tools/advanced/apply.sh` / `tools/advanced/apply.bat`（仅 pnach）；
  `tools/advanced/apply-live.sh` / `tools/advanced/apply-live.bat`（pnach + 实时）。
- 用户设置：`tools/config.ini`。
- 推导与常数：[docs/FOV.md](docs/FOV.md)。
- PINE、指针链与实时算法：[docs/LIVE_FOV.md](docs/LIVE_FOV.md)。
- 手动测试流程 C0–C12：[docs/TESTING.md](docs/TESTING.md)。
- 致谢：[CREDITS.md](CREDITS.md) · 许可证：[LICENSE](LICENSE)。
