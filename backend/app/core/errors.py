from fastapi import Request
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Biznes qoidasi buzilganda tashlanadi.

    `code` — frontend tarjima uchun ishlatadigan barqaror kalit,
    `message` — o'zbek tilidagi tushuntirish (log va Postman uchun).
    """

    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        self.status = status
        self.code = code
        self.message = message
        self.details = details


def not_found(what: str) -> AppError:
    return AppError(404, f"{what}_not_found", f"{what} topilmadi")


def forbidden(message: str = "Bu amal uchun ruxsat yo'q") -> AppError:
    return AppError(403, "forbidden", message)


def conflict(code: str, message: str) -> AppError:
    return AppError(409, code, message)


def invalid(code: str, message: str) -> AppError:
    return AppError(422, code, message)


async def app_error_handler(_: Request, exc: AppError) -> JSONResponse:
    err = {"code": exc.code, "message": exc.message}
    if exc.details:
        err["details"] = exc.details
    return JSONResponse(status_code=exc.status, content={"error": err})


# E2: pydantic tekshiruvi (422) — umumiy «Kutilmagan xato» emas, maydon va sabab: value_required / value_too_long / value_invalid
_VALIDATION = {"missing": "value_required", "string_too_long": "value_too_long", "too_long": "value_too_long",
               "less_than": "value_out_of_range", "less_than_equal": "value_out_of_range",
               "greater_than": "value_out_of_range", "greater_than_equal": "value_out_of_range"}


async def validation_error_handler(_: Request, exc) -> JSONResponse:
    errs = exc.errors()
    fields = []
    for e in errs:
        loc = [str(x) for x in e.get("loc", ()) if not isinstance(x, int) and x not in ("body", "query", "path")]
        fields.append({"field": loc[-1] if loc else "", "type": e.get("type", "")})
    first = fields[0] if fields else {"field": "", "type": ""}
    code = _VALIDATION.get(first["type"], "value_invalid")
    return JSONResponse(status_code=422, content={"error": {"code": code, "message": f"{code}: {first['field']}",
                                                            "details": {"field": first["field"], "fields": fields[:10]}}})
