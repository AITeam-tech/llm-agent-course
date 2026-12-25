# 飞书文档上传经验手册

> 基于 `ch04` 课程文档（09_RAG全景.md ~ 12_证据驱动的RAG问答.md）上传飞书 wiki 的实战总结。
>
> 更新日期：2026-08-17 · 场景：Markdown 课程文档 → 飞书 Wiki 子页面

---

## 目录

0. [Quick Start — LLM 执行入口](#0-quick-start--llm-执行入口)
1. [整体流程](#1-整体流程)
2. [内容一致性](#2-内容一致性)
3. [图片上传与排版](#3-图片上传与排版)
4. [ASCII 图转画布](#4-ascii-图转画布)
5. [常见问题与解决方案](#5-常见问题与解决方案)
6. [检查清单](#6-检查清单)

---

## 0. Quick Start — LLM 执行入口

> 用户发出一条简洁指令时，LLM 按此 SOP 展开执行。

### 输入格式

用户只需要提供：
```
根据手册，上传以下文件到飞书：
- 本地文件路径列表（每行一个）
- 飞书父节点 URL 或 token
```

LLM 自动补充：
- **图片目录** — 扫描本地 Markdown 文件中的 `![...](img/dify/xxx.png)` 引用，自动定位 `img/dify/` 目录
- **图片尺寸** — 从 `_img_cache/` 读取或 `sips -g` 实时获取
- **排除保留为 ASCII 的图** — "本节导图"、"源码结构"类目录树不做 Mermaid 转换

### 执行步骤速查

| 步骤 | 操作 | 命令 |
|------|------|------|
| 1 | 创建 Wiki 子节点（返回 `obj_token` 即文档 ID） | `wiki +node-create --parent-node-token <token> --title "<章节标题>" --format json` |
| 2 | 用 overwrite 写入 Markdown 内容到 wiki 关联文档 | `docs +update --doc <obj_token> --command overwrite --doc-format markdown --content "$(cat <file.md>)"` |
| 3 | 上传图片到文档末尾 | `docs +media-insert --doc <doc_id> --file <img_path> --width <w> --height <h>`（每张图一次） |
| 4 | 用 str_replace 定位图片 | `docs +update --command str_replace --doc-format markdown --pattern "锚点前文本...锚点后文本" --content "锚点前文本\n\n![](图片URL)\n\n锚点后文本"` |
| 5 | ASCII 图转 Mermaid 画布 | `docs +update --command block_replace --doc-format xml --block-id "doxcn..." --content '<whiteboard type="mermaid">...Mermaid代码...</whiteboard>'`（或 `overwrite` 全量覆盖） |
| 6 | 保留特定 ASCII 图 | "本节导图"、"源码结构"等目录树不做转换，跳过 |
| 7 | 清理末尾重复图片 | 末尾残留的 `![](...)`（空 alt text）用 str_replace 删掉，保留 `![img-1](...)`（有 alt text 的已定位图片） |
| 8 | 验证 | `docs +fetch --doc-format markdown` 对比内容、图片数量、mermaid 块数 |

### 关键规则（必须遵守）

1. **⚠️ 不要用 `docs +create`！** — `wiki +node-create` 返回的 `obj_token` 就是文档 ID。始终用 `docs +update --command overwrite` 向它写入内容。`docs +create` 创建的是独立文档，与 Wiki 无关
2. **图片定位用 str_replace，不用 block_move_after** — 在 markdown 模式下，用锚点文本前后包裹插入图片 URL
3. **ASCII 图转换** — 用 `block_replace` XML 模式直接创建 `<whiteboard type="mermaid">` 画布；或用 `overwrite` 全量覆盖触发自动渲染。不要用 `str_replace` 替换 ` ```text ` → ` ```mermaid `，不会触发渲染
4. **保留 ASCII 的图** — "本节导图"、"源码结构"等目录树改回 ` ```text ` 不做转换
5. **清理末尾图片区分 alt text** — 只删除空 `![](...)`（media-insert 残留），保留 `![img-1](...)`（已定位图片）
6. **Unicode 引号** — 中文 `"` `"`（U+201C/U+201D）与 ASCII `"` 不同，用 Python 脚本传递字符串避免 bash 转义问题
7. **先 fetch 再操作** — 每次操作前先 `docs +fetch` 获取最新内容，确保 pattern 能匹配

---

## 1. 整体流程

```
本地 Markdown 文件
    │
    ├── 1. 创建 Wiki 子节点并用 overwrite 写入内容 ──→ wiki +node-create → docs +update --command overwrite
    │
    ├── 2. 上传截图图片 ──→ docs +media-insert（先上传到末尾，后期用 str_replace 定位）
    │
    ├── 3. 截图图片定位 ──→ docs +update --command str_replace（markdown 模式，在锚点文本间插入图片 URL）
    │
    ├── 4. 处理 ASCII 图 ──→ 批量或逐个替换 ```text 为 ```mermaid（str_replace markdown 模式）
    │
    ├── 5. 保留特定 ASCII 图 ──→ 某些图（如本节导图、目录结构）按需保留为文本代码块
    │
    ├── 6. 清理末尾重复图片 ──→ str_replace 删除文档末尾残留的 media-insert 图片
    │
    ├── 7. 补充遗漏文本 ──→ docs +update --command str_replace (markdown 模式)
    │
    └── 8. 检查整体效果 ──→ docs +fetch 验证
```

### 1.1 前置条件

- 已安装 `lark-cli` 并完成 `auth login`
- 已创建飞书 Wiki 页面作为父节点
- 本地 Markdown 文件已准备好（图片路径为 `img/dify/*.png`）

### 1.2 创建 Wiki 子节点并写入文档

```bash
# 创建 Wiki 子节点（返回 obj_token —— 即 wiki 关联的文档 ID）
lark-cli wiki +node-create \
  --parent-node-token "<parent_token>" \
  --title "10｜索引构建" \
  --format json
# 输出示例：{"node_token":"...", "obj_token":"VYI3dGK9doMhJUx8m7Ecqo6lnOg"}

# 用 overwrite 写入 Markdown 内容到 wiki 关联的文档
# ⚠️ 不要用 docs +create！它会创建独立文档，与 wiki 无关
lark-cli docs +update \
  --doc "VYI3dGK9doMhJUx8m7Ecqo6lnOg" \
  --command overwrite \
  --doc-format markdown \
  --content "$(cat 10_索引构建.md)" \
  --format json
```

---

## 2. 内容一致性

### 2.1 初始写入

创建 Wiki 子节点后，使用 `docs +update --doc <obj_token> --command overwrite --doc-format markdown` 将 Markdown 内容写入与 Wiki 关联的文档。飞书会解析 Markdown 语法（标题、表格、列表、代码块等）并转换为飞书原生块。

**⚠️ 关键陷阱：** `wiki +node-create` 返回的 `obj_token` 就是文档 ID。不要用 `docs +create` 创建新文档——它创建的是独立文档，不会出现在 Wiki 中。**始终使用 `docs +update --command overwrite` 向 `obj_token` 写入内容。**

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

### 3.6 另一种更稳定的方法：str_replace 定位图片

实践中发现，`block_move_after` 需要获取 block ID，且操作较复杂。更稳定的方法是**直接用 `str_replace` 在 markdown 模式中插入图片 URL**：

```bash
# 1. 先用 docs +media-insert 上传图片到文档末尾（获取图片 URL）
lark-cli docs +media-insert --doc "<doc_id>" --file xxx.png --width 1267 --height 767

# 2. 用 docs +fetch 获取图片 URL
# 3. 使用 str_replace 在锚点文本间插入图片
lark-cli docs +update --doc "<doc_id>" \
  --command str_replace \
  --doc-format markdown \
  --pattern "锚点前文本...锚点后文本" \
  --content "锚点前文本\n\n![](图片URL)\n\n锚点后文本"
```

**关键技巧：**
- 锚点文本选择目标位置前后各一段独特文本，确保唯一匹配
- 图片 URL 需要用 `\n\n` 包裹，形成独立段落
- 替换后文档末尾会残留 `media-insert` 的原始图片，需要后续清理

### 3.7 清理文档末尾重复图片

使用 `str_replace` 插入图片后，文档末尾会残留 `media-insert` 追加的原始图片。需要清理：

```bash
# 1. 获取文档末尾的图片块
# 2. 用 str_replace 替换为空
lark-cli docs +update --doc "<doc_id>" \
  --command str_replace \
  --doc-format markdown \
  --pattern "![](...末尾图片URL...)" \
  --content ""
```

**注意：** 如果末尾有多张图片，需要逐张或批量删除。

### 3.8 图片数量核对

上传完成后，核对本地图片数量与飞书文档图片数量是否一致：

```python
# 本地图片数
grep -c '!\[.*\](img/' local_file.md
# 飞书图片数
grep -c 'download/authcode' feishu_markdown.md
```

---

## 4. ASCII 图转画布

### 4.1 转换策略

将 Markdown 中的 ASCII 图（`│├──└──` 等字符组成的流程图）转换为飞书画布可以大幅提升视觉效果。

**推荐方案：** 使用 `block_replace` 在 XML 模式下直接将代码块替换为 `<whiteboard type="mermaid">` 元素（见 4.7），或使用 `overwrite` 全量覆盖文档（见 4.8）。**

**⚠️ 关键陷阱：不要用 `str_replace` 在 markdown 模式下替换 ` ```text ` → ` ```mermaid `。**`str_replace` 和 `block_replace` 单独插入的 ` ```mermaid ` 代码块不会触发飞书自动渲染为画布，会保持为纯文本代码块。自动渲染只在文档创建或 `overwrite` 全量覆盖时发生。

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

### 4.3 批量转换命令

**⚠️ 注意：** 以下使用 `str_replace` 替换 ` ```text ` → ` ```mermaid ` 的方法**不会触发飞书自动渲染**，结果仍是纯文本代码块。正确的做法见 4.7 和 4.8。

```bash
# ❌ 错误做法：str_replace 替换后不会自动渲染为画布
lark-cli docs +update --doc "<doc_id>" \
  --command str_replace \
  --doc-format markdown \
  --pattern '```text\n...原ASCII内容...\n```' \
  --content '```mermaid\n...Mermaid代码...\n```'
```

### 4.4 批量转换工作流

当有大量 ASCII 图（如 20+ 个）需要转换时，使用 Workflow 并行处理：

1. 先提取所有文档中带 `│├→▼` 等字符的代码块
2. 并行调用 agent 将每个 ASCII 图转为 Mermaid
3. 汇总后逐个用 `str_replace` 替换

### 4.5 保留特定图为 ASCII

并非所有 ASCII 图都适合转为 Mermaid。以下情况建议保留为 ASCII：

- **本节导图/目录树**：层级较多的思维导图，ASCII 树形结构更清晰
- **目录结构**（如 `src/ch04_rag/├── models.py`）：文件树结构
- **简单线性流程**（3-4 步的箭头流程）：ASCII 简单直观

转换前先确认用户意图，或转换后用户可要求将特定图改回 ASCII。

### 4.7 正确做法一：`block_replace` 直接创建 whiteboard 画布

在 XML 模式下用 `block_replace` 将代码块直接替换为 `<whiteboard type="mermaid">` 元素，飞书会直接渲染为可编辑画布：

```bash
# 1. 先获取代码块的 block_id
lark-cli docs +fetch --doc "<doc_id>" --detail with-ids

# 2. 用 block_replace 替换为 whiteboard 画布
lark-cli docs +update --doc "<doc_id>" \
  --command block_replace \
  --doc-format xml \
  --block-id "doxcn..." \
  --content '<whiteboard type="mermaid">flowchart TD
    A["节点1"]
    B["节点2"]
    A --> B</whiteboard>'
```

**注意：** `--content` 参数中的内容直接是 XML 元素，不是 markdown 代码块。`<br/>` 用于换行。

### 4.8 正确做法二：`overwrite` 全量覆盖文档

当文档中 Mermaid 数量较多（4+ 个）时，使用 `overwrite` 全量覆盖文档，让飞书在解析 markdown 时自动将所有 ` ```mermaid ` 渲染为画布：

```bash
# 1. 先用本地 markdown 文件替换所有 ```text 为 ```mermaid
sed 's/```text/```mermaid/g' source.md > converted.md

# 2. 用 overwrite 全量写入，触发自动渲染
lark-cli docs +update --doc "<doc_id>" \
  --command overwrite \
  --doc-format markdown \
  --content "$(cat converted.md)" \
  --format json
```

**优点：** 一次性处理所有 Mermaid 图，自动渲染为画布。
**缺点：** 会覆盖文档全部文本内容，但已上传的图片文件（`file_token`）不会丢失，只需重新插入图片 URL。

### 4.9 ASCII 图转换注意事项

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

### 5.7 Unicode 智能引号导致 str_replace 匹配失败

中文文档中常见 `"`（U+201C）和 `"`（U+201D）智能引号，与 ASCII 直引号 `"`（U+0022）不同。在 str_replace 中如果用了错误的引号，会返回 `degrade_code=1013`。

**解决方案：**

```python
# 用 Python 脚本精确控制字符串，避免 bash 转义问题
pattern = '文本中的“智能引号”内容'  # Python 字符串直接包含 Unicode 字符
```

**检测方法：** 用 Python 检查字符的 Unicode 编码：

```python
for ch in text:
    if ord(ch) in [0x201C, 0x201D, 0x2018, 0x2019]:
        print(f'U+{ord(ch):04X} {repr(ch)}')
```

### 5.8 str_replace 在 XML 模式中匹配失败

当 markdown 模式的 `str_replace` 因特殊字符（如代码块内容、Unicode 符号）匹配失败时，可改用 **XML 模式 + block_replace**：

```bash
# 1. 获取文档的 XML 内容，找到目标块的 ID
lark-cli docs +fetch --doc "<doc_id>" --detail with-ids

# 2. 用 block_replace 替换目标块
lark-cli docs +update --doc "<doc_id>" \
  --command block_replace \
  --doc-format xml \
  --block-id "doxcny5kMyOvJnXnrRyLmaGUCbf" \
  --content '<whiteboard type="mermaid">flowchart LR ...</whiteboard>'
```

**注意：** `block_replace` 需要 block ID，只能从 `--detail with-ids` 的 XML 输出中获取。

### 5.9 首段代码块语言标记差异

飞书导入 markdown 时，` ```text ` 和 ` ``` `（无语言标记）的代码块均被渲染为纯文本代码块。但在 `str_replace` 匹配时，需要区分文档中实际使用的是哪种格式。先 `docs +fetch` 查看实际内容，再确定 pattern。

### 5.10 连续操作间 revision 变化

每次 `docs +update` 操作后文档的 `revision_id` 会递增。连续操作时，前一次操作的结果可能影响后一次操作的 pattern 匹配（如插入了图片会改变周围文本的布局）。建议每次操作后重新 fetch 确认最新内容。

### 5.11 ⚠️ 严重错误：`docs +create` 创建的是独立文档，与 Wiki 无关

**这是整个上传过程中最严重的错误，会导致文档看起来为空。**

#### 现象

创建 Wiki 子节点并写入内容后，用户在飞书 Wiki 中看到文档是空的（标题存在，但正文空白）。

#### 根本原因

| 命令 | 作用 | 与 Wiki 的关系 |
|------|------|---------------|
| `wiki +node-create` | 创建 Wiki 子节点，并返回 `obj_token`（关联的空白文档 ID） | ✅ Wiki 中可见 |
| `docs +create` | 创建一个**全新的独立文档**，不关联任何 Wiki 节点 | ❌ 不在 Wiki 中 |
| `docs +update --doc <obj_token> --command overwrite` | 向 Wiki 关联的文档写入内容 | ✅ Wiki 中可见 |

`wiki +node-create` 执行后，飞书会自动创建一个空白文档并关联到该 Wiki 节点（`obj_token`）。如果此时再用 `docs +create` 创建文档，这个新文档是完全独立的，不会出现在 Wiki 中。**正确做法是直接向 `obj_token` 指向的文档写入内容。**

#### 正确流程

```bash
# 1. 创建 Wiki 子节点，获取 obj_token
lark-cli wiki +node-create \
  --parent-node-token "<parent_token>" \
  --title "10｜索引构建" \
  --format json
# → {"data":{"node_token":"BLik...","obj_token":"VYI3dGK9doMhJUx8m7Ecqo6lnOg"}}

# 2. ⭐ 用 overwrite 向 obj_token 文档写入内容（不要用 docs +create）
lark-cli docs +update \
  --doc "VYI3dGK9doMhJUx8m7Ecqo6lnOg" \
  --command overwrite \
  --doc-format markdown \
  --content "$(cat 10_索引构建.md)" \
  --format json
```

#### 如何确认文档 ID 是正确的

```bash
# 查看 Wiki 节点信息，确认 obj_token 就是文档 ID
lark-cli wiki +node-list --space-token "<space_token>" --format json
# 或直接 fetch 文档内容验证
lark-cli docs +fetch --doc "VYI3dGK9doMhJUx8m7Ecqo6lnOg" --doc-format markdown
# 如果返回空内容，说明文档 ID 错误
```

#### 补救方法

如果不小心用 `docs +create` 创建了独立文档，可以用 `docs +delete` 删除它，然后重新用 `docs +update --command overwrite` 向 `obj_token` 写入内容。不需要重新创建 Wiki 节点。

### 5.12 str_replace 换行符和前缀精确匹配

#### 现象

`str_replace` 返回 `degrade_code=1013`，但肉眼看起来 pattern 和文档内容一致。

#### 原因 1：换行符数量不匹配

飞书文档中的换行符数量可能和预期不同。例如，pattern 写了 `\n\n\n`（3 个换行）但实际内容只有 `\n\n`（2 个换行），或者反过来。

**解决方案：** 先 `docs +fetch` 获取精确内容，再用 Python 检查换行符：

```python
# 检查实际换行符
content = fetch_result  # 从 docs +fetch 获取
for i, ch in enumerate(content):
    if ch == '\n':
        print(f"pos {i}: \\n, context: {repr(content[max(0,i-5):i+5])}")
```

#### 原因 2：blockquote `>` 前缀被剥离

飞书在 markdown 输出中可能会剥离 blockquote 的 `>` 前缀，导致直接使用源文件中的 `>` 行作为 pattern 时匹配失败。

**解决方案：** 始终从 `docs +fetch` 的输出中复制 pattern 文本，而不是从源 Markdown 文件复制。先 fetch 获取飞书实际存储的文本格式，再基于它构造 pattern。

### 5.13 图片清理时 alt text 区分

#### 现象

用 `str_replace` 清理末尾残留图片时，把已定位到正确位置的图片也删除了。

#### 原因

文档末尾有两类图片标记：
- `![img-1](media-url)` — 有 alt text（如 `img-1`），表示已通过 `str_replace` 定位到正确位置的图片
- `![](...)` — 空 alt text，表示 `media-insert` 追加到末尾的原始图片（需要清理的）

如果用 `![]` 作为 pattern 匹配，会同时匹配两类图片。

#### 正确做法

```bash
# ✅ 正确：只删除空 alt text 的图片标记
lark-cli docs +update --doc "<doc_id>" \
  --command str_replace \
  --doc-format markdown \
  --pattern "![](...图片URL...)" \
  --content ""

# ❌ 错误：不要用无区分的匹配
lark-cli docs +update --doc "<doc_id>" \
  --command str_replace \
  --doc-format markdown \
  --pattern "![](...)" \
  --content ""
```

**最佳实践：** 插入图片时使用有意义的 alt text（如 `![img-1](url)`），清理时只匹配空 alt text 的 `![](...)` 块。

### 5.14 计算机休眠导致长时间操作失败

#### 现象

后台运行的 agent（如同时上传多个文档的图片）在执行过程中因计算机休眠而失败，报错：`API Error: Your computer went to sleep mid-response.`

#### 影响

- 后台 agent 无法自动恢复，需要手动重试
- 已经上传成功的图片（`media-insert`）不会丢失，但后续的 `block_move_after` 移动操作未执行
- 涉及大量图片的文档（如 8 张图片）最容易受影响

#### 解决方案

1. **避免长时间后台操作** — 对于需要多步操作（上传 → 移动）的文档，优先在主会话中逐个执行
2. **分拆任务** — 每个文档独立处理，不要在一个 agent 中处理多个文档
3. **重试时先检查已有状态** — 重新执行前先 `docs +fetch` 检查哪些图片已上传、哪些已移动，只处理未完成的部分
4. **使用 `overwrite` 作为回退方案** — 如果图片移动操作复杂，可以重新 `overwrite` 整个文档内容，然后重新上传图片并移动（见 5.15）

### 5.15 回退方案：`overwrite` 覆盖写入

当 `str_replace` 因各种原因（特殊字符、复杂格式、多次修改后文本不一致）反复匹配失败时，可以使用 `overwrite` 命令直接覆盖整个文档内容。

#### 适用场景

- `str_replace` 多次重试仍匹配失败
- 文档内容需要整体替换（如修正了大量格式问题）
- 图片移动操作复杂，重新写入再重新定位更高效

#### 命令

```bash
# 直接覆盖写入整个文档（不影响已有图片的 file_token）
lark-cli docs +update \
  --doc "<obj_token>" \
  --command overwrite \
  --doc-format markdown \
  --content "$(cat <file.md>)" \
  --format json
```

#### 注意

- `overwrite` 会替换文档全部文本内容，但已上传的图片文件（通过 `media-insert` 上传的）不会丢失，其 `file_token` 仍然有效
- 图片 URL 会变化，需要重新获取并插入
- 操作后文档的 revision 会大幅增加，但不会影响后续操作

---

## 6. 检查清单

### 上传前

- [ ] 确认本地 Markdown 文件内容完整
- [ ] 检查图片分辨率，记录原始宽高
- [ ] 将图片复制到 cwd 下的临时目录

### 上传中

- [ ] ⚠️ 确认使用的是 `wiki +node-create` 返回的 `obj_token`，而非 `docs +create` 创建的新文档 ID
- [ ] 创建文档时使用 `--doc-format markdown`
- [ ] 图片上传指定 `--width` 和 `--height`
- [ ] 用 `str_replace` 在锚点文本间插入图片到正确位置（而非 `block_move_after`）
- [ ] ASCII 图转换为 Mermaid 画布（` ```text` → ` ```mermaid`）
- [ ] 确认"本节导图"等目录类图是否保留为 ASCII
- [ ] 补充缺失的文本段落
- [ ] 检查 Unicode 智能引号是否影响 str_replace 匹配
- [ ] 检查换行符数量是否与 `docs +fetch` 输出一致
- [ ] 清理末尾图片时区分 `![](...)`（空 alt text）和 `![img-x](...)`（有 alt text）

### 上传后

- [ ] 使用 `docs +fetch --doc-format markdown` 对比内容完整性
- [ ] 检查图片数量是否与本地一致
- [ ] 清理文档末尾残留的 `media-insert` 重复图片
- [ ] 检查图片顺序是否正确
- [ ] 检查图片是否清晰
- [ ] 检查 Mermaid 画布是否渲染正确
- [ ] 检查表格、代码块、列表是否正确渲染
- [ ] 清理临时目录

---

## 附录：常用命令速查

```bash
# 创建 Wiki 子节点（获取 obj_token — wiki 关联的文档 ID）
lark-cli wiki +node-create \
  --parent-node-token "<token>" --title "标题" --format json

# ⭐ 向 wiki 关联文档写入 Markdown 内容（不要用 docs +create）
lark-cli docs +update --doc "<obj_token>" \
  --command overwrite --doc-format markdown \
  --content "$(cat file.md)"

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