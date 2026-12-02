# 架构

```
 ┌──────────── 手机（android/）────────────┐            ┌──────────── Windows 电脑（host/）────────────┐
 │ MainActivity  设备列表 / 设置 / 配对      │  HTTP/WS   │ server.py      FastAPI：REST + 控制 WebSocket  │
 │ StreamActivity 串流页                     │◄─────────►│ webrtc_stream  采集 → 编码 → 帧中心 LiveFrameHub│
 │  ├ NativeFrameStreamEngine 收流 + 控制    │            │ dxgi_capture   DXGI 桌面复制（mss 兜底）       │
 │  ├ UdpP2PClient  NNP2 UDP 传输           │◄═ UDP ═══►│ udp_p2p        NNP2 UDP：FEC / NACK / BWE      │
 │  ├ H264HardwareDecoder  MediaCodec 解码  │            │ win_input      SendInput 键鼠注入              │
 │  └ NnGestureEngine / 虚拟鼠标 / 键盘      │            │ win_display    多显示器 / 分辨率 / 隐私屏      │
 └──────────────────────────────────────────┘            │ win_ime_watch  电脑输入框获得焦点 → 手机弹键盘 │
                     ▲                                    └────────────────────────────────────────────────┘
                     │ 外网时                                               ▲
                     ▼                                                      │ 出站 WebSocket（主机主动连）
            ┌──────── relay/（可选）────────┐                               │
            │ relay_server.py  /nn/*         │◄──────────────────────────────┘
            │  信令转发 / 画面中转 / 网页端   │
            └────────────────────────────────┘
```

## 连接建立

1. **配对**：主机端首次启动生成访问令牌，并把「令牌 + 局域网 IP + 中继地址 + EasyTier 配置 + `secure` 标记」打包成配对码（`nn1:` + base64url JSON，见 `host/nn_config.py::pair_code`）。手机粘贴后写入本地配置（`NnConfig.applyPairCode`）。升级后重新配对一次，手机端才会启用加密控制。
2. **选路**（`P2PRouteManager`）：并发探测以下几条路径，取最快的一条：
   - 配对码里的局域网 IP 和手动填写的 IP（HTTP 48080）
   - 中继 `/nn/api/info`
   - 可选的 EasyTier 虚拟 IP
3. **P2P 打洞**（`UdpP2PClient` ↔ `udp_p2p.py`）：
   - 双方都向 STUN 服务器探测自己的公网地址。
   - 手机通过控制 WebSocket 或中继发送 `p2p_offer`，里面带上自己的候选地址。
   - 主机回 PUNCH，HELLO/PONG 往返测出 RTT。
   - 局域网候选（UDP 48082）始终并行保留；局域网通了会自动迁移过去。
4. **串流**：P2P 通了就走 UDP；没通时画面经 HTTP 长连接或中继 WebSocket 传输（`/nn/ws-stream`）。

## 视频管线

```
DXGI 桌面复制 ─► BGRA 帧 ─► NVENC h264（超低延迟，p3，空间 AQ，无 B 帧，VBV≈1.5 帧）
                          └► 无 H.264 解码能力的客户端：NNF2 脏矩形 JPEG
```

- **码率**：取手机所选画质档位的目标码率、带宽估计、分辨率上限三者中最小的值。码率变化 ≥35%（间隔 1 s）或 ≥15%（间隔 3 s）才重配编码器，因为重配会插入关键帧。
- **半分辨率**：
  - 广域网带宽估计低于 4.5 Mbps 且持续 2 秒，切到 GPU 半分辨率。
  - 回升到 7 Mbps 以上且持续 3 秒，再切回原生分辨率。
  - 局域网始终使用原生分辨率。
- **带宽估计**：
  - RTT 比基线高出 24 ms 以上，或丢包率超过 5.5% 时，按 ×0.85 下调；情况更严重时按 ×0.72 下调。
  - 链路平稳时每 0.8 秒按 +8% 探测上调。
  - 上限是 min(目标码率×1.1, 30 Mbps)。
- **发送节奏**：令牌桶。大帧按码率×2.2 发送、突发 10 个包；小帧按码率×1.8 发送、突发 6 个包，让帧在半个帧间隔内发完。

## NNP2 UDP 协议

每个包以 4 字节魔数 `NNP2` 开头，后跟 1 字节类型：

| 类型 | 值 | 说明 |
|---|---|---|
| HELLO / PONG | 0x01 / 0x02 | 保活与 RTT 测量；HELLO 尾部附带 QoS 遥测（minRtt / curRtt / 丢包率） |
| PUNCH | 0x03 | 打洞 |
| CTRL / CTRL_ACK | 0x10 / 0x11 | 键鼠等控制消息（JSON），可靠投递；旧客户端兼容 |
| CTRL_ENC | 0x15 | AES-256-GCM 加密的控制消息（JSON），头部 28 字节作 AAD |
| PLI | 0x12 | 请求关键帧（最小间隔 200 ms） |
| SERVER_EVENT | 0x13 | 主机事件：输入框获得焦点、光标形状变化等 |
| NACK | 0x14 | 单包重传请求 |
| FRAME_FRAG | 0x20 | 视频帧分片（`FLAG_RTX` 0x80 = 重传包） |
| FEC | 0x21 | 分组 XOR 校验包（每 4 个分片 1 个） |
| BYE | 0x1F | 断开 |

包的认证标签是 `sha256("nnp2:" + 令牌)` 的前 8 字节，这样不知道令牌的人发来的包会被直接丢弃。

配对码带 `secure: 1` 时，安卓端控制包改用 `CTRL_ENC`：每会话密钥 `key = SHA256("nnp2-ctrl-v1:" + 令牌 + sid)`，nonce 为 8 字节 0 + 4 字节序号，AES-GCM tag 128 bit，28 字节 CTRL 头作为 AAD。HELLO flags 的 `0x04` 位声明要求加密，主机收到后拒绝该会话的明文 CTRL。未知 sid 的 `CTRL` / `CTRL_ENC` 一律丢弃，客户端必须先发 HELLO 建立会话。

默认仍接受明文 `CTRL`，以兼容旧版安卓和开鸿客户端；因此默认只保证控制内容保密，不防伪造/降级。开启 `nnp2.require_secure_ctrl`（或环境变量 `NN_NNP2_REQUIRE_SECURE_CTRL=1`）后，主机会拒绝所有明文控制，包括不带 `0x04` 标志的 HELLO 会话；旧客户端将无法控制，修改后需重启主机端。`CTRL_ACK` 的响应体仍为明文，当前只加密控制请求。当前视频帧仍为明文。

## 视频帧封装

- `NNF3`：H.264 Annex-B 帧，带序号、宽高、光标 ID、关键帧标志。
- `NNF2`：脏矩形 JPEG（`!4sI6HBBI` 头 + 数据），供网页端或无硬件解码时使用。

## 输入

- 手机端在本地完成全部手势识别（`NnGestureEngine`、`NnThumbMouseView`、三键层），然后把结果发给主机：绝对坐标、相对位移、按键、滚轮。
- 主机端 `win_input.py` 调用 `SendInput` 注入。按键名映射到 VK 码见 `resolve_vk`，手机端发送的是 Android `KeyEvent` 键码或键名。
- 电脑上输入框获得焦点时，`win_ime_watch.py` 发出事件，手机端会自动弹出输入法。

## 备用引擎（Sunshine）

安卓端内置 Moonlight 协议栈（`com.limelight.*`）。在设置里选「局域网硬件流」时，改为连接电脑上的 [Sunshine](https://github.com/LizardByte/Sunshine)，此时原生引擎仍保持一条低码率连接，用来传控制消息和输入法事件。

Sunshine 需要先信任手机的客户端证书：手机配对后会自动上传证书，然后在电脑上运行 `scripts/register_sunshine_client.py`。
