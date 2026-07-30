# AiMenu 智能点餐 Agent - 前端

这是一个基于 Vue 3 + Element Plus 的智能点餐 Agent 调用流演示前端。

## 当前可用功能

- 智能对话：向 Agent 发送一个自然语言问题，并展示完整回答。
- 菜品推荐：Agent 可以调用 `search_menu` 工具查询当前可供应菜品。
- 中文错误提示：后端异常会优先使用安全的中文 `message` 展示。

页面保留了菜单、预约等初步布局，但相关独立接口当前暂未启用。本阶段不包含完整点餐、购物车、支付或订单提交。

## 技术栈

- **Vue 3**: 渐进式JavaScript框架
- **Element Plus**: Vue 3 UI组件库
- **Axios**: HTTP客户端
- **Vite**: 前端构建工具

## 项目结构

```
ui/
├── src/
│   ├── api/           # API服务层
│   ├── components/    # Vue组件
│   ├── assets/        # 静态资源
│   ├── App.vue        # 根组件
│   └── main.js        # 应用入口
├── package.json       # 项目配置
├── vite.config.js     # Vite配置
└── index.html         # HTML模板
```

## 安装依赖

```bash
cd ui
npm install
```

## 运行项目

### 开发模式

先在项目根目录启动 FastAPI：

```powershell
.\.venv\Scripts\python.exe -m uvicorn api.main:app --reload
```

再打开另一个 PowerShell 窗口启动前端：

```bash
cd ui
npm run dev
```

访问：`http://127.0.0.1:3000`

### 生产构建

```bash
cd ui
npm run build
```

### 预览构建结果
```bash
npm run preview
```

## API对接

当前聊天流只调用：

```text
POST /api/chat
请求：{"message": "推荐一道30元以内的素菜"}
成功：{"success": true, "answer": "自然语言回答"}
失败：{"success": false, "error": "异常类别", "message": "中文提示"}
```

## 代理配置

开发环境下，Vite 会把 `/api/chat` 改写为 `/chat`，并代理到 `http://127.0.0.1:8000`。

## 使用说明

### 智能对话

1. 在文本框中输入需求，例如“推荐一道30元以内、最多微辣的素菜”。
2. 点击“询问”按钮或按 Enter。
3. 页面显示等待状态，并在接口完成后加入助手回答。
4. 请求失败时，错误提示也会作为助手消息加入聊天区域。

## 验证命令

在项目根目录运行前端契约测试：

```powershell
node --test ui/tests/chat-contract.test.mjs
```

在 `ui` 目录验证生产构建：

```powershell
npm.cmd run build
```

PowerShell 如果因执行策略阻止 `npm.ps1`，请使用 `npm.cmd`。
