import os
import subprocess
import httpx


def main() -> None:
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    gh_token = os.getenv("GITHUB_TOKEN", "").strip()
    repo = os.getenv("REPO", "")
    pr_num = os.getenv("PR_NUMBER", "")
    base_sha = os.getenv("BASE_SHA", "HEAD~1")
    head_sha = os.getenv("HEAD_SHA", "HEAD")

    diff = subprocess.check_output(
        ["git", "diff", f"{base_sha}..{head_sha}", "--", "*.py", "*.ts", "*.tsx", "*.c"],
        text=True,
        errors="replace",
    )[:12000]

    if not diff.strip():
        print("No code changes to review.")
        return

    if not groq_key:
        print("GROQ_API_KEY not set in CI secrets; skipping live LLM PR comment.")
        return

    resp = httpx.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json"},
        json={
            "model": "llama-3.3-70b-versatile",
            "temperature": 0.1,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a senior security & code quality reviewer. Review this git diff for security issues (leaks, injection, authz), correctness bugs, and edge cases. Keep feedback concise and actionable.",
                },
                {"role": "user", "content": diff},
            ],
        },
        timeout=30.0,
    )
    resp.raise_for_status()
    review_text = resp.json()["choices"][0]["message"]["content"]

    if gh_token and repo and pr_num:
        httpx.post(
            f"https://api.github.com/repos/{repo}/issues/{pr_num}/comments",
            headers={
                "Authorization": f"Bearer {gh_token}",
                "Accept": "application/vnd.github+json",
            },
            json={"body": f"### Automated AI PR Code Review\n\n{review_text}"},
            timeout=15.0,
        ).raise_for_status()
        print("Posted AI review comment to PR.")


if __name__ == "__main__":
    main()
