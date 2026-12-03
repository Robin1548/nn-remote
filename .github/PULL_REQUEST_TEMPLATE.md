## 改动说明 / Summary

<!-- 简述本次 PR 解决了什么问题、核心实现思路以及是否涉及协议或配置变更。 -->

关联 Issue：#

## 改动范围 / Scope

- [ ] 主机端（`host/`）
- [ ] 桌面控制中心（`desktop/`）
- [ ] Android 客户端（`android/`）
- [ ] OpenHarmony 客户端（`ohos/`）
- [ ] Web PWA 客户端（`web/`）
- [ ] 中继服务（`relay/`）
- [ ] 脚本 / 安装包 / CI（`scripts/`、`packaging/`、`.github/`）
- [ ] 文档（`README.md`、`docs/`、`CHANGELOG.md`）

## 验证方式 / Verification

<!-- 请列出实际运行过的命令与验证环境，未验证的项请如实说明。 -->

- [ ] Python 单元测试：`python -m unittest discover -s tests -v`
- [ ] Node 单元测试：`node --test ohos/tests/client.test.mjs`（及 `tests/*.mjs` 如有）
- [ ] Shell 语法与 LF 换行符校验（如改动 `.sh`）：`bash -n scripts/*.sh packaging/linux/*.sh`
- [ ] Android 构建（如改动 `android/`）：`./gradlew assembleDebug`
- [ ] 空白字符检查：`git diff --check`

## 提交前自查 / Checklist

- [ ] 未提交 `host/config.json`、`host/data/`、证书、密钥、`local.properties`、APK/EXE 等敏感或构建产物文件
- [ ] 若改动 NNP2 / NNF2 / NNF3 协议或键码约定，已核对主机端、Android、OpenHarmony、Web 兼容性并同步更新 `docs/architecture.md`
- [ ] 新增图标/素材来源合法且已登记至 `docs/ASSETS.md` / `THIRD_PARTY_NOTICES.md`
- [ ] 同意本贡献按项目 GPL-3.0 协议发布
