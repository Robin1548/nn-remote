# 自建中继（外网访问）

手机和电脑在同一局域网时不需要中继。中继只在**跨网络**时使用，它做三件事：

1. 转发信令和 API 请求。电脑主动向中继建立出站 WebSocket，所以电脑不需要公网 IP，也不需要端口映射。
2. P2P 打洞失败时，中转画面。
3. 提供网页端：浏览器打开 `https://<中继>:34433/nn/` 即可访问。

另外建议在同一台服务器上部署 STUN/TURN（推荐 [coturn](https://github.com/coturn/coturn)），用于 P2P 打洞。

## 1. 准备

- 一台有公网 IP 的 Linux 服务器，安装 Python 3.10+（中继只用标准库，不需要任何第三方依赖）。
- 防火墙放行 TCP 34433（中继），以及 UDP/TCP 3478（STUN）。
- 与电脑端相同的访问令牌，在电脑的 `host/data/certs/agent_token.txt` 里。

## 2. 证书

中继使用 TLS。有域名的话用 Let's Encrypt 申请证书；只有 IP 的话可以用自签证书（客户端默认不校验中继证书，但传输仍是加密的）：

```bash
mkdir -p relay/certs
openssl req -x509 -newkey rsa:2048 -nodes -days 3650 \
  -keyout relay/certs/relay.key -out relay/certs/relay.crt \
  -subj "/CN=nn-relay" -addext "subjectAltName=IP:<你的公网IP>"
```

## 3. 运行

```bash
export NN_TOKEN='<与电脑端相同的令牌>'
python3 relay/relay_server.py
```

| 环境变量 | 默认值 | 说明 |
|---|---|---|
| `NN_TOKEN` | （必填） | 访问令牌，没有设置时拒绝启动 |
| `NN_RELAY_PORT` | 34433 | 监听端口 |
| `NN_CERT_FILE` / `NN_KEY_FILE` | `relay/certs/relay.crt` / `.key` | TLS 证书 |
| `NN_PWA_ROOT` | `web/` | 网页端静态文件目录 |
| `NN_DERP_PORT` | 0（关闭） | 可选：把非 `/nn` 的流量透传给同机的 Tailscale derper |

systemd 示例（`/etc/systemd/system/nn-relay.service`）：

```ini
[Unit]
Description=nn-remote relay
After=network-online.target

[Service]
WorkingDirectory=/opt/nn-remote
Environment=NN_TOKEN=<令牌>
ExecStart=/usr/bin/python3 relay/relay_server.py
Restart=always
User=nobody

[Install]
WantedBy=multi-user.target
```

## 4. STUN / TURN（coturn）

```bash
sudo apt install coturn
# /etc/turnserver.conf 最小配置：
#   listening-port=3478
#   fingerprint
#   lt-cred-mech
#   user=<用户名>:<密码>
#   realm=nn-remote
sudo systemctl enable --now coturn
```

只需要 P2P 打洞的话，任何公共 STUN 服务器都可以用（在电脑端 `stun.host` 里填写）。TURN 只有网页端 WebRTC 会用到。

## 5. 电脑端配置

在电脑上把 `host/config.example.json` 复制为 `host/config.json`，然后填写：

```json
{
  "relay": { "host": "<中继公网IP或域名>", "port": 34433, "insecure_tls": false, "ca_file": "" },
  "stun":  { "host": "<STUN 主机，留空则使用中继主机>", "port": 3478 },
  "turn":  { "urls": ["turn:<主机>:3478?transport=udp"], "username": "<用户名>", "credential": "<密码>" }
}
```

> TLS 校验说明：如果中继使用的是域名 CA 证书（如 Let's Encrypt），建议显式设置 `"insecure_tls": false`；如果使用自签证书，可以把中继的 `relay.crt` 复制到电脑端并把路径填到 `"ca_file"`（支持相对 `host/` 的路径），主机端会自动启用证书校验。两项都留空时默认保持兼容自签证书的行为。

改完后重启主机端，打开 <http://127.0.0.1:48080/pair> 获取新的配对码（现在会包含中继地址），再到手机上粘贴一次。
