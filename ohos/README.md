# 开鸿 / OpenHarmony

开鸿端可以控制 Windows，也可以把开鸿主屏共享给 Windows 浏览器和 Android 客户端。作为主控时，客户端使用本仓库的 `nn1:` 配对码、NNP2 直连协议和 NNF2/NNF3 画面格式，适配键盘、鼠标与触屏。Windows 主机和中继沿用本仓库的实现。

## 构建

需要 DevEco Studio、OpenHarmony API 24 SDK（ArkTS、Native、Toolchains）、JDK 17 和 CMake/Ninja。工程目标和最低版本为 API 23，包含 `x86_64` 与 `arm64-v8a` 两个 ABI。首次构建会下载校验过 SHA-256 的 cpp-httplib、nlohmann/json 和 LibVNCClient 源码。

在 DevEco Studio 中打开 `ohos/`，选择 `default` 产品并构建 HAP。若已将 DevEco Studio 的 `ohpm`、`hvigorw` 和内置 Node/JDK 放入环境，在 `ohos/` 下也可执行：

```powershell
ohpm install --all
hvigorw --mode module -p product=default -p module=entry@default -p buildMode=debug assembleHap --no-daemon
```

命令行需要 DevEco Studio 能找到 OpenHarmony SDK，例如在本机 `local.properties` 中设置 `sdk.dir`。HAP 输出在 `entry/build/default/outputs/default/`。仓库不附带签名；安装前在 DevEco Studio 选择设备可用的调试签名。

## 连接

1. 运行同一版本仓库中的 Windows 主机。从主机启动终端复制 `nn1:` 配对码；也可在主机本机打开 `http://127.0.0.1:48080/pair`。
2. 在开鸿端粘贴配对码并连接。勾选保存后，配对数据会进入系统资产存储，下次打开可直接连接。可以更换主机、忘记配对，或编辑已保存的中继地址。
3. 画面出现后点击远程画面，将键盘焦点交给远程桌面。可使用鼠标移动、点击、拖动、滚动；需要输入中文时，可以通过「发文字」使用本地输入法。断开或失焦时客户端会尝试释放已按下的键和按钮。

客户端优先尝试 UDP P2P。局域网信令、公网 IPv6 候选和 IPv4 STUN 并行进行；跨网候选通过配对中继交换。客户端的 STUN 查询失败时，仍可尝试主机已公布的公网 IPv4 地址。候选地址回包后先试播，只有解码器输出可用的 H.264 画面才确认线路并启用控制。回包却没有画面时优先试其它有响应的 UDP 线路；直连失败后，依次尝试同一子网的 WebSocket 和配对中继的 WSS，显示 JPEG 全帧和增量补丁。

解码来不及时会等待新关键帧，避免继续处理积压画面。空闲时立即发送鼠标位置；忙时只保留最新位置，键和按钮的按下、释放仍按顺序发送。

跨网部署见 [自建中继](../docs/relay.md)。中继需要与 Windows 主机使用同一个令牌，HTTPS 证书需要受开鸿设备信任并与地址匹配。开鸿端没有内置公共中继；配置了中继却无法打洞时仍可走 WSS。局域网回退和 NNP2 直连继承本项目的传输协议，请在信任的环境使用并保护好配对码。

## Windows 和 Android 控制开鸿

1. 在开鸿本机开启已有 VNC 服务，确认 `127.0.0.1:5900` 可用。NN Remote 打开「共享这台开鸿」。本机 VNC 有密码就填入密码，没有就留空，点「开始共享」。密码只用于本机 VNC 握手，不保存或写入配对码。
2. 看到「正在共享画面」后，Windows 在浏览器打开「复制 Windows 链接」得到的地址。Android 打开本仓库构建的 NN Remote，在配对设置粘贴「复制 Android 配对码」得到的 `nn1:` 码，进入远程桌面。
3. 控制端接入后，在开鸿点「允许键鼠」。输入由现有的本机 VNC 服务执行。Windows 点一下画面后可以使用实体键盘和鼠标；Android 使用触控和远程键盘。文本回退限于 ASCII 键盘字符。
4. 两端依次验收：看到画面后，点击「键鼠测试」的计数按钮，拖动 NN Remote 窗口，在测试框输入 `123`。断开第一端后，再连第二端并重新允许键鼠。「停止共享」会关闭 NN Remote 会话并撤销本次键鼠权限。

NN Remote 只连接开鸿本机的 VNC，支持无密码和经典 VNC 密码认证。开鸿被控端通过同一子网的 IPv4 HTTP/WebSocket 发送画面，配对使用随机会话密钥。一次允许一名控制者。VNC 画面以 NNF2 JPEG 发送。1080p 桌面按 1920 × 1080 原尺寸传输；更大的桌面按原比例缩到长边 1920，较小的桌面不放大。编码只保留最新待处理帧，慢连接会跳过旧帧。开鸿被控方向暂未接入 UDP 打洞或中继，请在可信局域网使用。音频、文件、剪贴板、中文文本转发和多屏控制也暂未接入。既有开鸿主控方向的 P2P 和中继仍沿用原路径。

## 验证与范围

在仓库根目录运行下面两条命令。客户端测试使用模拟的 SDK 和 NNP2/NNF2/NNF3 报文，不需要连接主机，也不会注入本机输入。

```powershell
node --test ohos/tests/client.test.mjs ohos/tests/share-viewer.test.mjs  # Node.js 24+
python -m unittest discover -s tests
```

完成 HAP 构建后，可在电脑上运行原生键码回归测试。测试复用 HAP 构建下载的头文件，把键鼠事件发送给模拟的 VNC 接收端。若使用其它构建配置，将 `$deps` 改为对应 ABI 的 `_deps` 目录。

```powershell
$deps = (Resolve-Path ohos/entry/.cxx/default/default/debug/x86_64/_deps).Path
cmake -S ohos/tests -B ohos/build/share-input-tests "-DNN_SHARE_DEPS_DIR=$deps"
cmake --build ohos/build/share-input-tests --config Release
ctest --test-dir ohos/build/share-input-tests -C Release --output-on-failure
```

开鸿开始共享后，把「复制 Windows 链接」得到的链接放在 Windows 剪贴板。在仓库根目录用 PowerShell 7 跑实机重连验收：

```powershell
pwsh -File ohos/tests/verify-share-stream.ps1 -Rounds 20
pwsh -File ohos/tests/verify-share-stream.ps1 -UntilFailure
```

每轮重新连接视频 WebSocket，读取完整帧，校验 NNF2 帧头和 JPEG 解码后的像素尺寸。默认要求 1920 × 1080，可用 `-Width` 和 `-Height` 改为预期尺寸。`-UntilFailure` 会循环到首个失败或按 `Ctrl+C` 停止。脚本不输出配对密钥，不发送键鼠事件。静止画面可能多轮返回同一帧；首帧时间是从发起连接到收到完整帧的用时，不能用于判断浏览器渲染、动态帧率或键鼠延迟。

测试覆盖配对解析、STUN 事务和来源校验、分片乱序、XOR 恢复、NACK、关键帧恢复、IPv6 和 IPv4 候选切换、渲染首帧门控、输入坐标以及断开键鼠释放。验证跨网时，请让 Windows 和开鸿接入不同的互联网网络，观察「UDP P2P · IPv6」「UDP P2P · 跨网」或「HTTPS 中继」的实际线路，并验证画面、拖动、键盘和输入法。代码测试和打包不代表已经测得穿透率、画面延迟或键鼠延迟。
