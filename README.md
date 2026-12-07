> **致谢**：感谢 [codeapi.icu](https://codeapi.icu) 提供 API 开发支持：0.12 元人民币即可获得 1 美元额度，原生 Claude 为 0.6 元人民币 1 美元额度，便宜好用。
>
> Thanks to [codeapi.icu](https://codeapi.icu) for API support during development: ¥0.12 per US$1 of API credit, and native Claude at ¥0.6 per US$1. Cheap and reliable.

# codex-to-antigravity

把 **Codex 桌面端**的全部对话迁移到 **Google Antigravity 桌面端**，成为可以直接打开、继续对话的原生会话；并按 Codex 侧边栏的项目和分组，在 Antigravity 里还原出“项目 → 对话”的目录层级。

Migrate every Codex desktop thread into Google Antigravity as native, continuable conversations, and rebuild Codex's sidebar organisation (projects and custom sections) as Antigravity projects. English summary at the end.

> **非官方工具**：与 OpenAI、Google 无关。脚本直接读写 Antigravity 未公开的内部存储格式，只在 Windows 11 + Antigravity（language server 2.38）+ Codex 桌面端（`state_5.sqlite`）上实际跑通过一次完整迁移（231 个用户对话、384 个子代理对话）。其他版本请先用 `--test-dir`、`--dry-run` 或临时目录试跑，**写入前务必备份**。

## 迁移内容

| Codex | Antigravity |
|---|---|
| 用户对话（含已归档） | 原生会话，标题、置顶、归档状态保留，打 `codex-migrated` 标签 |
| 子代理（subagent）对话 | 挂在父会话的 Subagents 面板下 |
| 消息、推理说明、工具调用（命令、补丁、MCP、搜索等） | 用户 / 模型消息和工具步骤；超长输出在数据库里截断，完整内容在 Markdown 存档 |
| 侧边栏项目 | Antigravity 项目（`create_projects.py`） |
| 侧边栏自定义分组 | 各建一个 Antigravity 项目，另配一个文件夹（`regroup_*.py`） |
| 保存过的工作区文件夹 | 各建一个 Antigravity 项目（`regroup_*.py`） |
| 侧边栏顺序、折叠状态 | 侧边栏改为按项目分组，顺序和折叠状态照 Codex |

**不迁移**：Codex guardian 自动审批子线程（无用户内容）、空对话、定时任务（Automations，需在 Antigravity 里重建）、skills / `AGENTS.md` / MCP 配置、任何凭据。`~/.codex` 全程只读，脚本不读 `auth.json`。

转换出的说明文字（如“已截断”“定时任务触发”）是中文。

## 环境

- Python 3.9+，`pip install -r requirements.txt`（protobuf、zstandard）
- 已安装并至少启动过一次 Antigravity
- 默认路径：`~/.codex`、`~/.gemini/antigravity`、`~/.gemini/config`、`%APPDATA%\Antigravity\app_storage.json`；可用环境变量 `CODEX_HOME`、`AG_HOME`、`AG_CONFIG`、`AG_APP_STORAGE` 改，见 `paths.py`
- 报告、Markdown 存档、归组方案默认放在 `~/.gemini/codex_migration`（环境变量 `MIGRATION_DIR`）

## 步骤

凡是写入 Antigravity 数据的步骤，都要求 Antigravity **完全退出**（关窗口后确认没有 `Antigravity` 和 `language_server` 进程），否则脚本拒绝执行。原因是语言服务器把缓存放在内存里，退出时会覆盖改动。

```bash
# 0. 从本机 Antigravity 的语言服务器里提取 protobuf 描述（生成 fds.bin，只在本地用）
python extract_fds.py

# 看一眼 Codex 侧边栏结构（只读）
python codex_state.py

# 1.（建议）为 Codex 侧边栏项目建 Antigravity 项目   —— 需退出 Antigravity
python create_projects.py --dry-run
python create_projects.py

# 2. 转换到暂存目录（不改动 Codex 和 Antigravity）
python migrate.py --out D:/ag_staging --all --include-subagents
#    只试几个：python migrate.py --out D:/ag_test --ids 019a1234,019b5678

# 3. 离线校验暂存目录
python validate.py D:/ag_staging

# 4. 安装   —— 需退出 Antigravity；同 id 的已有会话默认跳过，--overwrite 才覆盖（覆盖前备份）
python install.py D:/ag_staging --backup-dir D:/ag_backup_install --dry-run
python install.py D:/ag_staging --backup-dir D:/ag_backup_install

# 5. 启动 Antigravity，核对
python verify.py --steps 5

# 6.（可选）还原 Codex 侧边栏层级
python regroup_plan.py                                    # 只读，生成方案并打印每个项目会收到哪些对话
python regroup_apply.py --backup-dir D:/ag_backup_regroup # 需退出 Antigravity
#    启动 Antigravity 后：
python regroup_verify.py

# 7.（可选）生成 INDEX.md：按项目列出所有对话，链接到完整存档
python make_index.py
```

### 第 6 步做什么

Codex 可以把对话放进侧边栏“项目”和自定义“分组”，Antigravity 只能按项目分组。`regroup_plan.py` 的规则：

1. 每个 Codex 自定义分组变成一个项目，项目文件夹建在 `~/Documents/Antigravity/<分组名>`（Antigravity 项目必须对应文件夹；可用 `--section-home` 改位置），文件夹里只放一个 README。
2. 每个仍然存在的 Codex 工作区文件夹变成一个项目（`--no-roots` 关闭；`--names names.json` 可按文件夹名改显示名）。
3. 已经在项目里的对话不动；其余用户对话先按 Codex 分组归位，再按工作目录归到包含它的项目；子代理跟随父对话。两条都不满足的对话留在项目外。
4. 侧边栏改为按项目分组：Codex 项目按原顺序在前，然后是其他已有项目、分组项目、工作区项目；Codex 里折叠的分组保持折叠。

已有对话换项目，在 language server 2.38 上通过 API 改不动：请求返回成功，但项目不变。所以 `regroup_apply.py` 在 Antigravity 退出时离线修改四处：每个会话数据库里的元数据、`conversation_summaries.db` 摘要缓存及其全文索引、`agyhub_summaries_proto.pb`、`app_storage.json` 里的侧边栏设置。可以先用 `--test-dir` 在副本上跑：副本目录里放 `antigravity/`、`config/` 和 `app_storage.json`。

注意：项目里没有未归档对话时，Antigravity 侧边栏不显示这个项目。

## 恢复

- `install.py` 只新增文件；覆盖时先把原文件复制到 `--backup-dir`。撤销安装：退出 Antigravity，删掉新增的 `conversations/<id>.db` 和 `annotations/<id>.pbtxt`（id 见 `report.json`）。
- `regroup_apply.py` 的 backup 步骤会复制 `conversations/`、`annotations/`、摘要缓存、项目文件、`config.json` 和 `app_storage.json`。撤销：退出 Antigravity，把它们拷回原位，再删除新建的项目文件。

## 文件

| 文件 | 作用 |
|---|---|
| `paths.py` | 默认路径、环境变量、检测 Antigravity 是否在运行 |
| `extract_fds.py` / `pool.py` | 从语言服务器二进制提取 protobuf 描述并加载消息类型 |
| `codex_state.py` / `codex_read.py` | 只读读取 Codex 的对话库、侧边栏设置和 rollout 记录（JSONL / zstd） |
| `convert.py` | 单个 Codex 对话 → Antigravity 会话数据库 + 注解 + Markdown |
| `ag_projects.py` | 读写 Antigravity 项目文件 |
| `create_projects.py`、`migrate.py`、`validate.py`、`install.py`、`verify.py` | 第 1–5 步 |
| `regroup_plan.py`、`regroup_apply.py`、`regroup_verify.py` | 第 6 步 |
| `make_index.py` | 第 7 步 |
| `rpc.py` | 调用本机运行中的 Antigravity 本地接口（端口和 CSRF 令牌从 `daemon/hub_*.json` 读，不打印） |
| `tools/show_proto.py`、`tools/show_steps.py` | 调试：查看消息字段、查看某个会话的步骤 |

`fds.bin` 由 `extract_fds.py` 从你自己安装的 Antigravity 生成，不随仓库分发。Antigravity 升级后，如果脚本报错，先重新生成它。

## 已知限制

- 只在 Windows 上测过；macOS / Linux 的默认路径是推测的，可用环境变量指定。
- Codex 的工具调用在 Antigravity 里显示为通用步骤，不能“重放”；对话可以继续，但模型只能看到截断后的内容。
- Antigravity 内部格式随版本变化。不同版本请先在 `--test-dir` 或少量 `--ids` 上验证。

## English summary

Unofficial tool, not affiliated with OpenAI or Google. It reads Codex desktop data read-only and writes Antigravity's undocumented storage directly. It was tested on Windows 11 with Antigravity language server 2.38 and Codex `state_5.sqlite`.

1. `python extract_fds.py` builds `fds.bin` from your local Antigravity binary.
2. `create_projects.py` (Antigravity closed) creates Antigravity projects for your Codex sidebar projects.
3. `migrate.py --out STAGING --all --include-subagents` converts threads into a staging folder.
4. `validate.py STAGING` checks it, then `install.py STAGING --backup-dir ...` copies it in (Antigravity closed).
5. Start Antigravity and run `verify.py`.
6. Optional: `regroup_plan.py`, then `regroup_apply.py --backup-dir ...` (Antigravity closed), restart, and run `regroup_verify.py`. This turns Codex custom sections and workspace folders into projects, moves conversations into them, and makes the sidebar group by project in Codex order. Changing a conversation's project through the API is ignored by language server 2.38, so the change is applied offline to the conversation DBs, both summary caches, the search index and the UI preferences.

Every step that writes refuses to run while Antigravity or its language server is alive. Back up before writing.

## License

MIT
