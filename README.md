# 🍅 番茄计时器（Windows 本地版）

一款在 PC 本地运行的轻量级番茄计时工具，支持自定义计时时长、定时中途提醒，并在计时结束时调用 Windows 10 原生通知提示。

---

## ✨ 功能特性

- ⏱️ **自定义时长**：番茄时间长度可自由设定
- 🔔 **中途提醒**：计时过程中每 10 分钟自动提醒一次（该间隔可在代码中修改）
- 🪟 **系统原生通知**：计时结束后调用 Windows 10 原生 Toast 提醒，无需额外弹窗
- 🚀 **一键启动**：双击 `start_timer.bat` 即可运行
- 🎨 **自定义图标**：支持为桌面快捷方式设置 `.ico` 自定义图标

---

## 🧩 环境要求

- **Python 3 或更高版本**

## 📦 安装依赖

安装好 Python 环境后，运行以下命令安装所需的运行库：

```bash
python -m pip install windows-toasts
```

## 相关截图
- 开始界面
<img src="Start.png" alt="开始界面" width="300">
- 计时结束
<img src="EndTime.png" alt="开始界面" width="300">
- 系统消息提醒
<img src="SysMessage.png" alt="开始界面" width="300">
- 软件图标替换
<img src="番茄时间.ico" alt="开始界面" width="300">
