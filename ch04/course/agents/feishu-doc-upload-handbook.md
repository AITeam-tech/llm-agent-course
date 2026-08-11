# 飞书文档上传经验手册

> 基于 `ch04` 课程文档（09_RAG全景.md、10_索引构建.md）上传飞书 wiki 的实战总结。
>
> 日期：2026-08-06 · 场景：Markdown 课程文档 → 飞书 Wiki 子页面

---

## 目录

1. [整体流程](#1-整体流程)
2. [内容一致性](#2-内容一致性)
3. [图片上传与排版](#3-图片上传与排版)
4. [ASCII 图转画布](#4-ascii-图转画布)
5. [常见问题与解决方案](#5-常见问题与解决方案)
6. [检查清单](#6-检查清单)

---

## 1. 整体流程

```
本地 Markdown 文件
    │
    ├── 1. 创建飞书文档 ──→ lark-cli docs +create --doc-format markdown
    │
    ├── 2. 处理 ASCII 图 ──→ 转换为 Mermaid → whiteboard +update
    │
    ├── 3. 上传截图图片 ──→ docs +media-insert --file <path> --width --height
    │
    ├── 4. 调整图片位置 ──→ docs +update --command block_move_after
    │
    ├── 5. 补充遗漏文本 ──→ docs +update --command str_replace (markdown 模式)
    │
    └── 6. 检查整体效果 ──→ docs +fetch 验证
```

### 1.1 前置条件

- 已安装 `lark-cli` 并完成 `auth login`
- 已创建飞书 Wiki 页面作为父节点
- 本地 Markdown 文件已准备好（图片路径为 `img/dify/*.png`）

### 1.2 创建 Wiki 子节点并写入文档

```bash
# 创建 Wiki 子节点（返回 doc_id）
lark-cli wiki +node-create \
  --parent-node-token "<parent_token>" \
  --title "10｜索引构建" \
  --format json

# 创建飞书文档（从 Markdown 文件内容）
lark-cli docs +create \
  --doc-format markdown \
  --title "10｜索引构建" \
  --content "$(cat 10_索引构建.md)" \
  --format json
```

---

## 2. 内容一致性

### 2.1 初始写入

使用 `docs +create --doc-format markdown` 可以将 Markdown 内容直接写入飞书文档。飞书会解析 Markdown 语法（标题、表格、列表、代码块等）并转换为飞书原生块。

**注意：** 图片链接（`![](img/dify/xxx.png)`）不会被自动上传，飞书只会保留原始 URL 为文本链接，不会插入图片。需要后续单独上传图片。

### 2.2 补充遗漏文本

初始写入后，飞书可能会丢失部分复杂文本内容（如列表与段落之间的过渡段落）。使用 `str_replace` 模式补充：

```bash
# 基本用法：替换精确文本
lark-cli docs +update --doc "<doc_id>" \
  --command str_replace \
  --doc-format markdown \
  --pattern "旧文本..." \
  --content "新文本（包含旧文本+补充内容）..." \
  --format json
```

**关键技巧：** `--pattern` 参数必须精确匹配文档中的现有文本（大小写、空格、换行符都敏感）。如果匹配失败（返回 `degrade_code=1013`），先 `docs +fetch` 查看实际内容，再复制精确文本用于匹配。

### 2.3 表格内容

飞书对 Markdown 表格的支持较好，但复杂表格（带中文、多行内容）可能需要手动调整。建议在 `docs +create` 时直接写入完整表格语法。

### 2.4 代码块

代码块内容需要保持原始缩进。飞书支持 Markdown 的 ` ``` ` 语法，会渲染为带代码块样式的块。

---

## 3. 图片上传与排版

### 3.1 核心命令

```bash
lark-cli docs +media-insert \
  --doc "<doc_id>" \
  --file "<相对路径>" \
  --width <原始宽度> \
  --height <原始高度> \
  --format json
```

### 3.2 关键规则

#### 3.2.1 文件路径限制

`--file` 参数**只接受相对路径**（相对于当前工作目录 cwd），传绝对路径会报 `unsafe file path` 错误。

```bash
# ❌ 错误：使用绝对路径
lark-cli docs +media-insert --file /Users/xxx/xxx/xxx.png

# ✅ 正确：先复制到 cwd 下，再使用相对路径
cp /path/to/source/xxx.png ./_img_upload/
lark-cli docs +media-insert --file _img_upload/xxx.png
```

#### 3.2.2 必须指定原始尺寸

**这是最重要的经验教训：** 不传 `--width` 和 `--height` 时，飞书会按文档宽度渲染图片，导致截图被放大后变模糊。

```bash
# ❌ 错误：图片会被放大到文档宽度，模糊
lark-cli docs +media-insert --file xxx.png

# ✅ 正确：指定原始分辨率，保留清晰度
# 先查看图片分辨率
sips -g pixelWidth -g pixelHeight xxx.png
# 输出：pixelWidth: 1267, pixelHeight: 767
lark-cli docs +media-insert --file xxx.png --width 1267 --height 767
```

#### 3.2.3 图片插入位置

`docs +media-insert` 默认将图片追加到文档末尾。需要后续移动到正确位置。

### 3.3 移动图片到正确位置

```bash
# 使用 block_move_after 将图片移动到目标块后方
# 目标块可以是文本段落、表格等
lark-cli docs +update --doc "<doc_id>" \
  --command block_move_after \
  --block-id "doxcnxxx" \
  --target-block-id "doxcnyyy" \
  --format json
```

**注意：** 如果源块已经在目标块之后，`block_move_after` 会返回 "no changes"。

### 3.4 图片顺序管理

排版图片时务必按顺序逐个操作：

```bash
# 1. 先插入图片 01（在文档末尾）
# 2. 获取目标块 ID（如表格 "5.3" 对应的块）
# 3. 将图片 01 移动到表格 5.3 下方
# 4. 插入图片 02，移动到图片 01 下方
# 5. 依此类推...
```

**经验：** 先确定所有图片的目标位置顺序，再逐一插入和移动，避免顺序混乱后反复调整。

### 3.5 替换已存在的图片

如果图片已插入但需要替换（如原图分辨率不对）：

```bash
# 1. 重新上传图片（带正确尺寸）
lark-cli docs +media-insert --file xxx.png --width 1267 --height 767

# 2. 获取新图片的 URL
docs +fetch 获取文档内容，提取新图片 URL

# 3. 用 str_replace 替换旧图片 URL
lark-cli docs +update --command str_replace \
  --doc-format markdown \
  --pattern "![旧图片名](旧URL)" \
  --content "![旧图片名](新URL)"

# 4. 删除旧图片对应的空标记（如果有多余的 `![](...)` 块）
```

### 3.6 图片格式

飞书建议使用 PNG 格式。截图图片建议保留原始分辨率，不要缩小后再上传。

---

## 4. ASCII 图转画布

### 4.1 转换策略

将 Markdown 中的 ASCII 图（`│├──└──` 等字符组成的流程图）转换为飞书画布可以大幅提升视觉效果。

**推荐方案：** 转换为 Mermaid 语法，插入到 `<whiteboard type="mermaid">` 标签中，然后使用 `whiteboard +update` 渲染。

### 4.2 Mermaid 转换示例

```
# ASCII 原图
订单状态
    │
    ▼
┌──────────────┐
│ 查询 API      │
└──────┬───────┘
       │
       ▼
    返回结果

# 转换为 Mermaid
```mermaid
flowchart TD
    A["订单状态"] --> B["查询 API"]
    B --> C["返回结果"]
```
```

### 4.3 渲染 Mermaid 画布

```bash
# 1. 在文档中插入 Mermaid 白板标记
# 2. 获取白板块 ID
# 3. 渲染
lark-cli whiteboard +update \
  --whiteboard-token "<block_token>" \
  --input_format mermaid \
  --overwrite \
  --format json
```

### 4.4 ASCII 图转换注意事项

- **树形结构**（目录、思维导图）→ `flowchart TB` 或 `flowchart LR`
- **流程步骤**（带箭头）→ `flowchart TD` / `flowchart LR`
- **对比布局**（左右分栏）→ `flowchart LR` 多子图
- 中文内容需要用双引号包裹：`A["中文内容"]`
- 特殊字符（如 `#`、`(`、`)`）需要转义或用引号包裹

---

## 5. 常见问题与解决方案

### 5.1 图片模糊

| 原因 | 解决方案 |
|------|---------|
| 未指定 `--width`/`--height` | 上传时传入原始分辨率 |
| 图片本身分辨率低 | 截取更高分辨率的截图 |
| 图片被放大显示 | 限制 `--width` 不超过原始宽度 |

### 5.2 文本缺失

飞书解析 Markdown 时可能丢失某些段落（尤其是列表与表格之间的过渡段落）。

**解决方案：** 使用 `str_replace` 补充。先 `docs +fetch` 查看文档内容，找到缺失文本位置的上下文，然后用 `前缀...后缀` 方式定位插入点。

### 5.3 str_replace 匹配失败

```
degrade_code=1013,msg=str_replace pattern was not found in the document
```

**可能原因：**
- 大小写不一致（中文全角/半角符号）
- 空格或换行符不匹配
- 文本已被之前的操作修改

**解决方案：** 先 `docs +fetch --doc-format markdown` 获取精确文本，复制后用于匹配。

### 5.4 图片顺序错误

插入多张图片后顺序混乱。

**解决方案：** 使用 `block_move_after` 逐张调整。先确定目标块在文档中的位置，再将图片移动到目标块后方。

### 5.5 文档中残留多余图片

上传测试或替换操作后，文档末尾可能残留空 `![](...)` 图片标记。

**解决方案：** 使用 `str_replace` 将空图片标记替换为空字符串。

### 5.6 图片 URL 不一致

`docs +fetch` 返回的图片 URL 包含 `authcode` 参数，每次插入会生成不同的 URL。

**解决方案：** 不要硬编码图片 URL，始终通过 `docs +fetch` 获取当前 URL 后再进行操作。

---

## 6. 检查清单

### 上传前

- [ ] 确认本地 Markdown 文件内容完整
- [ ] 检查图片分辨率，记录原始宽高
- [ ] 将图片复制到 cwd 下的临时目录

### 上传中

- [ ] 创建文档时使用 `--doc-format markdown`
- [ ] 图片上传指定 `--width` 和 `--height`
- [ ] ASCII 图转换为 Mermaid 并渲染画布
- [ ] 图片按顺序插入到正确位置
- [ ] 补充缺失的文本段落

### 上传后

- [ ] 使用 `docs +fetch --doc-format markdown` 对比内容完整性
- [ ] 检查图片顺序是否正确
- [ ] 检查图片是否清晰
- [ ] 检查表格、代码块、列表是否正确渲染
- [ ] 清理临时目录

---

## 附录：常用命令速查

```bash
# 创建文档
lark-cli docs +create --doc-format markdown --title "标题" --content "$(cat file.md)"

# 获取文档内容
lark-cli docs +fetch --doc "<doc_id>" --doc-format markdown

# 插入图片（带原始尺寸）
lark-cli docs +media-insert --doc "<doc_id>" --file xxx.png --width 1267 --height 767

# 替换文本
lark-cli docs +update --doc "<doc_id>" --command str_replace \
  --doc-format markdown \
  --pattern "旧文本" --content "新文本"

# 移动块
lark-cli docs +update --doc "<doc_id>" \
  --command block_move_after \
  --block-id "doxcnA" --target-block-id "doxcnB"

# 渲染 Mermaid 画布
lark-cli whiteboard +update \
  --whiteboard-token "<token>" \
  --input_format mermaid --overwrite

# 创建 Wiki 子节点
lark-cli wiki +node-create \
  --parent-node-token "<token>" --title "标题"
```