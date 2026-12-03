# 安全策略

nn 远程可以完全控制一台电脑，请妥善保护访问令牌并了解当前安全边界：

- **访问令牌与配对码**：令牌在主机首次启动时随机生成（`host/data/certs/agent_token.txt`），`nn1:` 配对码包含该令牌。**切勿把配对码、令牌或未脱敏的日志发到公开场合。**
- **令牌轮换**：怀疑令牌泄露时，删除 `agent_token.txt` 并重启主机端即可重新生成，随后在各控制端重新导入配对码。
- **`/pair` 本机同源防护**：主机端 `/pair` 配对页仅允许本机 `Host` 头（`127.0.0.1` / `localhost` / `[::1]`）访问，拒绝跨站 `Origin`/`Referer` 请求且不返回 `Access-Control-Allow-Origin`，页面二维码在本地离线生成、零外部域名请求。请仅在被控机本机打开该页面。
- **NNP2 控制通道加密**：新配对码默认启用每会话 AES-256-GCM 控制加密（`CTRL_ENC`）。如需阻止旧版客户端明文降级，请在 `host/config.json` 中设置 `nnp2.require_secure_ctrl: true`（或环境变量 `NN_NNP2_REQUIRE_SECURE_CTRL=1`）。视频帧与 `CTRL_ACK` 目前仍为明文，请勿将主机端口直接暴露在不可信公网中。
- **自建中继**：中继必须配置 `NN_TOKEN` 才能启动，仅转发持有有效令牌的连接；对 `/nn/api/` RPC 路径实施防路径穿越校验与请求体限流。免鉴权探针 `/nn/healthz` 仅返回 `{"ok": true, "host_connected": bool}`，不泄露主机名、IP 或令牌。
- **网络暴露范围**：主机端 API 默认监听所有网卡（`0.0.0.0`），请只在可信局域网/VPN 中使用，并配合系统防火墙限制来源。

## 报告漏洞

请不要在公开 Issue 中披露安全漏洞细节。请通过仓库的 [GitHub Security Advisories](https://github.com/Robin1548/nn-remote/security/advisories/new)（"Report a vulnerability"）私下提交，注明受影响版本、影响范围与复现步骤。我们会尽快确认并修复。
