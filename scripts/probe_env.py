"""阶段3自测辅助：探测外部工具/服务可用性（带超时，避免卡死）。"""
import subprocess


def run(label, cmd, timeout=25):
    try:
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        out = (p.stdout or "").strip().replace("\n", " ")[:200]
        err = (p.stderr or "").strip().replace("\n", " ")[:200]
        print(f"{label}: rc={p.returncode} | out={out!r} | err={err!r}")
    except subprocess.TimeoutExpired:
        print(f"{label}: TIMEOUT > {timeout}s")
    except Exception as exc:  # noqa: BLE001
        print(f"{label}: EXC {exc!r}")


if __name__ == "__main__":
    run("node --version", "node --version")
    run("npm --version", "npm --version", 30)
    run("docker server", "docker info --format {{.ServerVersion}}", 30)
    run("npx tsc", "npx --no-install tsc --version", 40)