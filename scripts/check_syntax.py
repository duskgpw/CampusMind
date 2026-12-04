"""阶段3自测辅助：对后端源码做纯语法检查（ast.parse，不写磁盘）。

不依赖第三方库，仅使用标准库读取 .py 文件并解析语法树，
避免 compileall 强制重写 __pycache__ 在慢 IO 环境下的超时问题。
"""
import ast
import os
import sys

ROOTS = ["backend/app", "backend/alembic", "backend/tests"]


def check_root(root):
    total = 0
    errors = []
    for dirpath, dirnames, filenames in os.walk(root):
        # 跳过缓存与虚拟环境目录
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", ".venv", "venv", ".git")]
        for name in filenames:
            if not name.endswith(".py"):
                continue
            total += 1
            path = os.path.join(dirpath, name)
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    source = fh.read()
                ast.parse(source, filename=path)
            except SyntaxError as exc:
                errors.append((path, exc.lineno, exc.msg))
            except Exception as exc:  # 读取/解码异常也计入
                errors.append((path, "?", str(exc)))
    return total, errors


def main():
    grand_total = 0
    grand_errors = []
    for root in ROOTS:
        if not os.path.isdir(root):
            print(f"[SKIP] {root} 不存在")
            continue
        total, errors = check_root(root)
        grand_total += total
        grand_errors.extend(errors)
        status = "OK" if not errors else f"{len(errors)} ERROR(S)"
        print(f"[{status}] {root}: {total} 个 .py 文件")
        for path, line, msg in errors:
            print(f"    {path}:{line}: {msg}")
    print("=" * 50)
    print(f"合计 {grand_total} 个文件，语法错误 {len(grand_errors)} 个")
    return 1 if grand_errors else 0


if __name__ == "__main__":
    sys.exit(main())