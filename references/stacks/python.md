# Python 技术栈减法参考

## 1. 唯一静态检查命令（极速优先）
先检测环境是否已安装 `ruff`；**若未安装则跳过并在报告中标注 `未验证（缺少 ruff）`，严禁擅自安装**。

```powershell
ruff check --no-cache --select F,ARG,ERA,SIM,RET,PIE "<目标路径>"
```
规则含义速查：
- `F`：未用导入、未用变量、重复定义
- `ARG`：未使用的函数/方法参数
- `ERA`：被注释掉的死代码
- `SIM` / `RET` / `PIE`：可化简分支、多余 `else/return`、冗余语法结构

## 2. 局部验证命令（只跑受影响范围）
优先使用项目虚拟环境（如 `.venv`）；若未安装 `pytest`，标注 `未验证（缺少 pytest）` 不擅自安装：
```powershell
ruff check --no-cache "<受影响路径>"   # 若环境已安装 ruff
pytest "<受影响测试文件>"
```

## 3. 高频误报白名单（严禁直接标删除）
以下场景常被静态工具或肉眼误判为“未使用”，默认标 `保留/待人工核实`：
1. **Web 框架隐式调用**：FastAPI / Flask / Django 的路由视图函数、`Depends` 依赖函数、中间件、Django Signal / Admin / Migration。
2. **模型与校验定义**：Pydantic `BaseModel` / `dataclass` / SQLAlchemy / Django ORM 字段、`field_validator`、`model_validator`、`model_config`。
3. **测试基础设施**：Pytest `fixture`、`conftest.py` 钩子函数、`@pytest.mark.parametrize` 注入参数（常触发 `ARG` 误报）。
4. **包对外导出**：`__all__` 中声明的符号，以及 `__init__.py` 中用于外部调用方的重导出（re-export）。
5. **动态调度与任务入口**：`importlib` / `getattr` 动态加载目标、Celery / RQ 任务函数、Click / Typer / argparse 注册的 CLI 命令。
6. **外部边界抽象与兜底**：隔离外部 IO（DB/HTTP/第三方 SDK）的 `Protocol` / `ABC`，以及跨进程/网络边界的异常保护。
