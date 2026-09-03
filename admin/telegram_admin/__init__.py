from __future__ import annotations

import argparse
import json
import sys

from common.settings import load_settings
from common.telegram_subscribers import (
    load_subscribers,
    remove_subscriber,
    set_enabled,
)


def _print_list() -> None:
    settings = load_settings()
    data = load_subscribers(settings)
    subs = data.get("subscribers", {})
    if not subs:
        print("구독자 없음")
        return
    print(f"구독자 {len(subs)}명 (last_update_id={data.get('last_update_id', 0)})")
    print(f"{'chat_id':<16} {'enabled':<8} {'username':<20} {'first_seen':<22} {'last_seen'}")
    print("-" * 90)
    for cid, info in subs.items():
        print(
            f"{cid:<16} "
            f"{'Y' if info.get('enabled') else 'N':<8} "
            f"{info.get('username', ''):<20} "
            f"{info.get('first_seen', ''):<22} "
            f"{info.get('last_seen', '')}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(description="Telegram subscriber management")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--list", action="store_true", help="구독자 목록 출력")
    group.add_argument("--enable", metavar="CHAT_ID", help="구독자 활성화")
    group.add_argument("--disable", metavar="CHAT_ID", help="구독자 비활성화")
    group.add_argument("--remove", metavar="CHAT_ID", help="구독자 삭제")
    group.add_argument("--dump", action="store_true", help="JSON 원본 출력")
    args = parser.parse_args()

    settings = load_settings()

    if args.list:
        _print_list()
        return 0

    if args.dump:
        data = load_subscribers(settings)
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0

    if args.enable:
        if set_enabled(settings, args.enable, True):
            print(f"{args.enable} 활성화 완료")
        else:
            print(f"{args.enable} 구독자를 찾을 수 없습니다")
            return 1

    if args.disable:
        if set_enabled(settings, args.disable, False):
            print(f"{args.disable} 비활성화 완료")
        else:
            print(f"{args.disable} 구독자를 찾을 수 없습니다")
            return 1

    if args.remove:
        if remove_subscriber(settings, args.remove):
            print(f"{args.remove} 삭제 완료")
        else:
            print(f"{args.remove} 구독자를 찾을 수 없습니다")
            return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
