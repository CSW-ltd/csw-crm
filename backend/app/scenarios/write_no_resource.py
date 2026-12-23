"""Ssenariy `write_no_resource` (2026-12-23): yozish tokeni ulangan, lekin resursi hali tanlanmagan ulanish.

Shu holatda Admin › GPS geozonalar oppoq bo'lib qolar edi. Tumansiz, faolsiz soxta ulanish qo'shiladi: worker unga umuman chiqmaydi,
boshqa ma'lumotga ta'siri yo'q. `--reset` — resurs tanlovini bekor qiladi. FAQAT SUN'IY MA'LUMOT."""
from __future__ import annotations

import json

from sqlalchemy import select

from app.models import GpsSource

TITLE = "Yozish tokeni bor, resursi tanlanmagan ulanish"
ACCOUNT = "[TEST] resurs tanlanmagan"


async def apply(db, reset: bool = False, *, transport=None) -> list[str]:
    src = (await db.execute(select(GpsSource).where(GpsSource.account == ACCOUNT))).scalar_one_or_none()
    if src is None or reset:
        if src is None:
            src = GpsSource(system="smartgps", server="http://gps-mock:8765", account=ACCOUNT, is_active=False)
            db.add(src)
        src.write_token_enc, src.write_token_status, src.write_token_user = "test", "ok", ACCOUNT
        src.write_resource_id = src.write_resource_name = None
        src.settings = json.dumps({"write_resources": [{"id": 1, "name": "[TEST] resurs 1"}, {"id": 2, "name": "[TEST] resurs 2"}]}, ensure_ascii=False)
        await db.commit()
    return [f"  «{ACCOUNT}» ulanishi: yozish tokeni bor, resurs tanlanmagan", "  ko'rish: Admin › GPS geozonalar"]
