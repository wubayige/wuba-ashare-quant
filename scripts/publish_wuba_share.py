#!/usr/bin/env python3
"""
雾吧组合 · 对外公开分享版 GitHub Pages 自动发布脚本
安全边界：
  - 仅通过当前已登录的 gh CLI (wubayige) 将脱敏后的单页 HTML 上传为 index.html。
  - 不初始化本地 git，绝不上传任何 Python 源码、策略配置文件或个人台账。
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import shutil
import subprocess
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_HTML = ROOT_DIR / "雾吧每日策略分享版.html"
DEFAULT_OWNER = "wubayige"
DEFAULT_REPO = "wuba-daily"


def _gh_bin() -> str:
    return shutil.which("gh") or "/opt/homebrew/bin/gh"


def _run_gh(args: list[str], input_json: dict | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    cmd = [_gh_bin(), *args]
    stdin_text = json.dumps(input_json, ensure_ascii=False) if input_json is not None else None
    return subprocess.run(
        cmd,
        input=stdin_text,
        text=True,
        capture_output=True,
        check=check,
    )


def ensure_public_repo(owner: str, repo: str) -> str:
    """确认公开仓库存在；不存在时自动创建并返回默认分支名。"""
    full_name = f"{owner}/{repo}"
    view = _run_gh(["repo", "view", full_name, "--json", "defaultBranchRef"], check=False)
    if view.returncode == 0:
        try:
            info = json.loads(view.stdout)
            ref = info.get("defaultBranchRef") or {}
            return ref.get("name") or "main"
        except Exception:
            return "main"

    _run_gh(
        [
            "repo",
            "create",
            full_name,
            "--public",
            "--description",
            "雾吧组合 · A股每日量化观察看板（公开分享版）",
        ]
    )
    return "main"


def _put_repo_file(owner: str, repo: str, branch: str, path: str, content_bytes: bytes, message: str) -> None:
    """通过 GitHub Contents API 安全覆盖上传单个静态文件。"""
    full_name = f"{owner}/{repo}"
    sha = None
    get_res = _run_gh(["api", f"repos/{full_name}/contents/{path}?ref={branch}"], check=False)
    if get_res.returncode == 0:
        try:
            sha = json.loads(get_res.stdout).get("sha")
        except Exception:
            sha = None

    payload: dict[str, str] = {
        "message": message,
        "content": base64.b64encode(content_bytes).decode("ascii"),
        "branch": branch,
    }
    if sha:
        payload["sha"] = sha

    _run_gh(["api", "-X", "PUT", f"repos/{full_name}/contents/{path}", "--input", "-"], input_json=payload)


def ensure_pages_enabled(owner: str, repo: str, branch: str) -> str:
    """检查并启用 GitHub Pages，返回公开访问 URL。"""
    full_name = f"{owner}/{repo}"
    pages_res = _run_gh(["api", f"repos/{full_name}/pages"], check=False)
    if pages_res.returncode != 0:
        _run_gh(
            ["api", "-X", "POST", f"repos/{full_name}/pages", "--input", "-"],
            input_json={"source": {"branch": branch, "path": "/"}},
            check=False,
        )
        pages_res = _run_gh(["api", f"repos/{full_name}/pages"], check=False)

    if pages_res.returncode == 0:
        try:
            url = json.loads(pages_res.stdout).get("html_url")
            if url:
                return url
        except Exception:
            pass
    return f"https://{owner}.github.io/{repo}/"


def publish_share_html(
    html_path: Path = DEFAULT_HTML,
    owner: str = DEFAULT_OWNER,
    repo: str = DEFAULT_REPO,
) -> str:
    """将本地脱敏分享 HTML 发布为 GitHub Pages 在线网页并返回公网链接。"""
    if not html_path.exists():
        raise FileNotFoundError(f"未找到分享版 HTML：{html_path}")

    branch = ensure_public_repo(owner, repo)
    # 先确保 .nojekyll 存在（仅创建一次，避免 GitHub Pages 走 Jekyll 编译）
    nojekyll_chk = _run_gh(["api", f"repos/{owner}/{repo}/contents/.nojekyll?ref={branch}"], check=False)
    if nojekyll_chk.returncode != 0:
        _put_repo_file(owner, repo, branch, ".nojekyll", b"", "chore: add .nojekyll for static html")

    today = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    content_bytes = html_path.read_bytes()
    _put_repo_file(owner, repo, branch, "index.html", content_bytes, f"Update wuba daily public board ({today})")
    public_url = ensure_pages_enabled(owner, repo, branch)
    return public_url


def main() -> None:
    parser = argparse.ArgumentParser(description="发布脱敏版雾吧每日看板至 GitHub Pages")
    parser.add_argument("--html", type=Path, default=DEFAULT_HTML)
    parser.add_argument("--owner", default=DEFAULT_OWNER)
    parser.add_argument("--repo", default=DEFAULT_REPO)
    args = parser.parse_args()

    url = publish_share_html(args.html, owner=args.owner, repo=args.repo)
    print(f"公开分享网址已更新：{url}")


if __name__ == "__main__":
    main()
