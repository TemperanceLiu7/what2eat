# src/api —— 前端唯一的数据出口

页面不直接写 `fetch`，也不 import 具体实现，只从 `@/api` 拿函数：

```js
import { pickRandom, addCheckin } from '@/api'

const dish = await pickRandom('canteen')
const res = await addCheckin({ content: '好吃', dishName: dish.name })
if (!res.ok) toast(res.message)
```

## 文件职责

| 文件 | 作用 |
|---|---|
| `index.js` | 对外出口。所有页面用的函数都在这里定义，内部转调 `client` |
| `client.js` | HTTP 细节：base URL、JWT、超时、错误归一化成 `ApiError` |
| `errors.js` | 把后端 `{ok:false, code, message}` 翻译成用户能看懂的中文 |

## 两类返回形状

- **`{ ok, message }` 型**（核验 / 打卡 / 投票 / 举报）：失败不抛异常，返回 `{ok:false, code, message}`，
  页面里 `if (!res.ok) toast(res.message)` 即可。
- **直接返回数据型**（列表 / 随机推荐 / 收藏）：失败抛 `ApiError`，用 `try/catch` 接。

## 后端地址

构建时由 `VITE_API_BASE` 决定（见根目录 `.env.example`）。不配时打同域 `/api`。

## 认证

登录 / 核验成功后 token 自动存进 `localStorage['what2eat:token']`，
之后所有请求由 `client.js` 自动带上 `Authorization: Bearer …`。
401 时页面会跳登录页。
