# ygokit

共享的 YGOPro / `ocgcore` / WindBot 基础设施与进程内端到端残局单测框架，为工作区内的 `DuelMind`、`MyDeck/*` 等游戏王实验项目提供统一底座。

## 目录结构

```text
ygokit/
├── csrc/
│   └── ocgcore_bridge.cpp     # 薄 C++ 桥接，编译为 ygokit/libocgcore_bridge.so
├── patches/
│   └── windbot-mono.patch     # WindBot 在 Ubuntu Mono 下的编译补丁
├── scripts/
│   └── bootstrap.sh           # 拉取并编译固定版本的 ygopro / windbot / libocgcore_bridge.so
├── third_party/               # (.gitignore 忽略) ygopro / windbot / ygopro-server / tools
└── ygokit/
    ├── paths.py               # 统一引擎与资产路径（支持 YGOKIT_THIRD_PARTY 覆盖）
    ├── cards.py               # 只读 CardDB（支持官方 cards.cdb + DIY .cdb/strings.conf 叠加）
    ├── decision.py            # 决策协议边界（DecisionError / DecisionPolicy）
    ├── protocol.py            # ocgcore / YGOPro 0x1362 二进制协议解码与响应校验
    ├── client.py              # YGOPro TCP 客户端适配器（供 DuelMind / WindBot 对战使用）
    ├── ocgcore.py             # ctypes 直连进程内 ocgcore + 完整消息帧拆包
    └── testing.py             # 面向 pytest 的语义化端到端残局测试框架（DuelSession）
```

## 安装与构建

```bash
# 1. 拉取并编译 ygopro、windbot 与 libocgcore_bridge.so
./scripts/bootstrap.sh

# 2. 本地可编辑安装（供 DuelMind 与各 DIY 卡组直接 import ygokit）
pip install --no-build-isolation --no-deps -e .
```

## 端到端残局单测示例

```python
from ygokit import DuelSession

with DuelSession.for_deck("/path/to/MyDeck/Infernacryz") as duel:
    duel.setup(
        p0={"hand": ["Infernacryz Beatals"], "deck": ["Infernacryz Rokkyst"]},
        p1={"deck": [89631139, 89631139]},
    )
    duel.p0.summon("Infernacryz Beatals")
    duel.p0.chain("Infernacryz Beatals", option="Draw 1 card")
    duel.resolve()
    assert "Infernacryz Rokkyst" in duel.p0.hand
    duel.assert_no_errors()
```

## 进展记录

### 2026-12-20
- 从 `DuelMind` 抽离公共底座（`third_party/`、`cards.py`、`protocol.py`、`decision.py`、`client.py`、`bootstrap.sh`、`windbot-mono.patch`），建立独立可编辑安装的 `ygokit` 包。
- 扩展 `CardDB` 支持 `extra_dbs` / `extra_strings` 叠加与 `find_code()` 卡名反查。
- 新增 `csrc/ocgcore_bridge.cpp` + `ygokit/ocgcore.py` + `ygokit/testing.py`，实现零网络开销的进程内 `ocgcore` 端到端残局测试设施（支持 `Debug.ReloadField*` 精准摆局、自动跳过空连锁与默认选格、按卡名/选项文本驱动交互及实时盘面查询）。
- 已通过 `DuelMind` 全量离线回归（41/41）及 `MyDeck/Infernacryz` 端到端场景单测（13/13）。
