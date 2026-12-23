# 贡献指南

欢迎提交 Issue 和 Pull Request。Issues and pull requests in English are welcome too.

## 隐私红线

这个项目处理的是私人聊天记录，以下几条没有例外：

- 不要提交真实聊天数据，编辑过的也不行。测试数据必须是虚构的，放在 `backend/tests/fixtures/`。
- 不要在代码、配置或测试里写入本机个人路径、用户名或密钥。
- 提交 Issue 时，请先去掉日志里的路径和对话内容。

## 开发环境

安装步骤见 [README](README.md#快速开始)。提交前请运行 CI 会执行的全部检查：

```bash
cd backend
ruff check .
ruff format --check .
pytest

cd ../frontend
npm run lint
npm run typecheck
npm run build
```

## 代码约定

- **不删除历史。** 同步逻辑不能删除对话、消息或附件，源端消失时只能设置 `source_missing`。
- **数据库变更写成新的迁移脚本**，放在 `backend/app/db/migrations/`，按 `0002_说明.sql` 编号。
  已经发布的脚本不要再修改。
- **修改 API 模型时同步更新** `frontend/src/api/types.ts`，`backend/tests/test_contract.py`
  会检查两边的字段名是否一致。

## 新增或完善 Adapter

1. 继承 `backend/app/adapters/base.py` 中的 `BaseProviderAdapter`，并在
   `backend/app/adapters/__init__.py` 注册。
2. 以只读方式访问源目录，打开任何文件之前先调用 `is_sensitive_path()`。
3. `scan_incremental()` 必须报告源端现有的每一段对话。没有变化的用 `UnchangedConversation`，
   读取失败的用 `ScanWarning`。没有被报告的对话会被标记为源端已消失，只要出现过
   `ScanWarning`，这次同步就不会标记任何对话。
4. 跳过未变化的会话时，给出的 `external_id` 必须与完整解析时的一致，否则每次都会触发全量扫描。
5. 读取本地文件时使用 `backend/app/adapters/local_files.py` 里的函数，它们处理了坏行、压缩文件和
   SQLite 只读访问。警告信息里不能包含对话内容。
6. `external_id` 必须稳定，否则重复同步会产生重复数据。
