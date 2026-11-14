import argparse
import ast
import io
import json
import re
import tokenize
import urllib.parse
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--forbid", action="append", default=[])
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    files = [path for path in root.rglob("*") if path.is_file() and not any(part in {".git", "build", "dist", "__pycache__"} or part.startswith(".venv") or part.endswith(".egg-info") for part in path.relative_to(root).parts)]
    links = 0
    python_files = 0
    for path in files:
        content = path.read_text()
        if any(term.casefold() in content.casefold() for term in args.forbid):
            raise ValueError(f"excluded name found in {path.relative_to(root)}")
        if re.search(r"/(?:Users|home)/[A-Za-z0-9_.-]+/|/srv/[A-Za-z0-9_.-]+/", content):
            raise ValueError(f"private filesystem path in {path.relative_to(root)}")
        if re.search(r"sk-(?:proj-)?[A-Za-z0-9_-]{24,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----", content):
            raise ValueError(f"possible credential in {path.relative_to(root)}")
        if path.suffix == ".py":
            python_files += 1
            tree = ast.parse(content, str(path))
            for token in tokenize.generate_tokens(io.StringIO(content).readline):
                if token.type == tokenize.COMMENT and not token.string.startswith("#!"):
                    raise ValueError(f"explanatory comment in {path.relative_to(root)}")
            for node in ast.walk(tree):
                if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(node):
                    raise ValueError(f"docstring in {path.relative_to(root)}")
        if path.suffix == ".md":
            for target in re.findall(r"\[[^\]]*\]\(([^)]+)\)", content):
                if target.startswith(("https:", "http:", "#", "mailto:")):
                    continue
                target = urllib.parse.unquote(target.strip("<>").split("#")[0])
                if not (path.parent / target).exists():
                    raise ValueError(f"missing document link in {path.relative_to(root)}: {target}")
                links += 1
    print(json.dumps({"files_checked": len(files), "python_files_checked": python_files, "local_document_links_checked": links, "passed": True}))


if __name__ == "__main__":
    main()
