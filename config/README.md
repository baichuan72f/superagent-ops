# 配置说明

本目录保存可提交的配置副本，不包含任何真实密钥。

## 文件

- `dsh/cordis.patch.yml`：DSH `superagent` profile 的模型、端口、权限、Super Agent dataDir 配置
- `dsh/package.json`：profile 依赖与 bundle 列表
- `dsh/feishu-workspaces.json`：飞书 bot 工作区和访问策略
- `dsh/wecom-workspaces.json`：企业微信 bot 工作区和访问策略
- `orchestrator/config.json`：需求编排器配置

## 不提交

以下内容必须只存在于运行机器：

```text
~/.dsh/.credentials.yaml
~/.dsh/integrations/**/config.json 中涉及 secretRef 的真实值
.env
*.token
*.secret
```

`config/orchestrator/config.json` 中的 `api_key_ref` 只是凭据引用名，不是密钥。

## 部署时

1. 复制配置到目标路径
2. 在 DSH 凭据服务中写入对应密钥
3. 按目标环境替换工作区路径、群 ID、知识库 ID
4. 不要把真实凭据写回本仓库
