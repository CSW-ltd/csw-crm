"""python -m app.scenarios [--list] [--all] [nom ...] [--reset] — qarang: app/scenarios/__init__.py."""
import asyncio
import sys

from app.db.session import SessionLocal, engine
from app.scenarios import allowed, registry

USAGE = "Foydalanish: python -m app.scenarios --list | --all | <nom> [<nom> ...] [--reset]"


async def run(names: list[str], reset: bool) -> int:
    reg = registry()
    try:
        for name in names:
            mod = reg[name]
            print(f"▶ {name} — {mod.TITLE}")
            async with SessionLocal() as db:
                try:
                    for line in await mod.apply(db, reset=reset):
                        print(line)
                except Exception as e:  # noqa: BLE001 — bitta ssenariy xatosi boshqalarini to'xtatmaydi
                    await db.rollback()
                    print(f"  ✗ xato: {e}", file=sys.stderr)
                    return 1
    finally:
        await engine.dispose()
    return 0


def main(argv: list[str]) -> int:
    reg = registry()
    if "--list" in argv:
        for name, mod in reg.items():
            print(f"{name}: {mod.TITLE}")
        return 0
    names = [a for a in argv if not a.startswith("--")]
    flags = {a for a in argv if a.startswith("--")}
    if unknown := (flags - {"--all", "--reset"}) | {n for n in names if n not in reg}:
        print(f"Noma'lum: {' '.join(sorted(unknown))}. {USAGE}", file=sys.stderr)
        return 2
    if "--all" in flags:
        names = list(reg)
    if not names:
        print(USAGE, file=sys.stderr)
        return 2
    if not allowed():
        print("XATO: ssenariylar faqat test serverda (CSW_SCENARIOS=1) yoki demo / lokal muhitda ishlaydi", file=sys.stderr)
        return 1
    return asyncio.run(run(names, "--reset" in flags))


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
