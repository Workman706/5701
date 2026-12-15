"""Run from a checkout without installing the package. The default path is offline."""

import argparse
import json
import sys
import sysconfig
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from beam5701.evaluation.replay import replay
from beam5701.io import below, check


def main():
    ap = argparse.ArgumentParser(description="AIMS5701 · 三轮代码修复实验")
    commands = ap.add_subparsers(dest="command")
    prepare_cmd = commands.add_parser("prepare", help="从校验过的数据文件构建公开题目")
    prepare_cmd.add_argument("--data", type=Path, required=True)
    prepare_cmd.add_argument("--out", default="fixtures/public")
    view = commands.add_parser("replay", help="从公开轨迹重算选路和标签，不访问网络")
    view.add_argument("--out", help="另存到 local/ 下的新目录")

    def sandbox(cmd):
        cmd.add_argument(
            "--site",
            type=Path,
            default=Path(sysconfig.get_path("purelib")),
            help="包含可信 pytest 的 site-packages",
        )

    def generation(cmd):
        sandbox(cmd)
        cmd.add_argument("--public", type=Path, default=ROOT / "local/fixtures/public")
        cmd.add_argument("--tokenizers", type=Path, required=True)

    strict = commands.add_parser("regenerate", help="离线重建所有提示词，应用归档回复")
    generation(strict)
    test = commands.add_parser("recheck", help="还原版本，重新执行公开或完整测试")
    sandbox(test)
    test.add_argument("--snapshots", type=Path, required=True)
    test.add_argument("--full", action="store_true", help="仅限本地可信判分环境")
    test.add_argument("--out", default="review/recheck-latest.json")
    fresh = commands.add_parser("collect", help="付费采集，必须显式授权及限额")
    generation(fresh)
    fresh.add_argument("--name", required=True)
    fresh.add_argument("--manifest", type=Path, required=True)
    fresh.add_argument("--max-cny", required=True, type=float)
    fresh.add_argument("--allow-paid", action="store_true")
    args = ap.parse_args()
    dest = below(ROOT / "local", args.out) if getattr(args, "out", None) else None
    if args.command in (None, "replay"):
        result = replay(ROOT, dest)
    elif args.command == "prepare":
        from beam5701.environment.prepare import prepare

        result = prepare(ROOT, args.data, dest)
    elif args.command == "regenerate":
        from beam5701.rollout.regenerate import regenerate

        result = regenerate(ROOT, args.public, args.tokenizers, args.site)
    elif args.command == "recheck":
        from beam5701.evaluation.recheck import recheck

        check(not dest.exists(), "Choose an unused --out path under local/")
        result = recheck(
            ROOT / "datasets/rollouts/beam5", args.snapshots, args.site, dest, args.full
        )
    else:
        from beam5701.rollout.collect import collect

        result = collect(
            ROOT,
            args.name,
            args.manifest,
            args.public,
            args.tokenizers,
            args.site,
            args.max_cny,
            args.allow_paid,
        )
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
