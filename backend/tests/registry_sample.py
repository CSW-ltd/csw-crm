"""Korxonalar reestri — SUN'IY namuna (haqiqiy fayllar tuzilishida, ma'lumot to'qima). Testlar va docs/samples/reestr-namuna.xlsx.
Yaratish: `python -m tests.registry_sample ../docs/samples/reestr-namuna.xlsx`"""
import io
import sys
from datetime import date, datetime

from openpyxl import Workbook


def stir(i: int) -> str:
    return f"{300000000 + i}"


def sample_xlsx() -> bytes:
    wb = Workbook()
    # 1) statistika reestri (sarlavha 1-qatorda): faol, faoliyatsiz, tugatilgan, xato STIR, takror
    ws = wb.active
    ws.title = "Asaka tumani"
    ws.append(["OKPO", "INN", "NAME", "SOATO", "ADRES", "PHONE", "OPF", "OKED", "IQTISODIY", "REG_DATA", "BEZD_DATA", "LIK_DATA", "CSDP"])
    ws.append(["10000001", stir(1), "Namuna Savdo MChJ", "1703206", "Namuna ko'chasi 1", "901112233", "152", "47190", "4.Savdo", datetime(2020, 1, 15), None, None, "11"])
    ws.append(["10000002", stir(2), "Namuna Non XK", "1703206", "Namuna ko'chasi 2", None, "152", 1110, None, datetime(2019, 5, 2), None, None, "11"])
    ws.append(["10000003", stir(3), "Namuna Qurilish MChJ", "1703206", "Namuna ko'chasi 3", None, "152", "41200", "3.Qurilish", datetime(2018, 3, 3), datetime(2024, 6, 1), None, "21"])
    ws.append(["10000004", stir(4), "Namuna Yopilgan MChJ", "1703206", "Namuna ko'chasi 4", None, "152", "56100", "6.Yashash", datetime(2017, 1, 1), None, datetime(2023, 2, 2), "11"])
    ws.append(["10000005", "12345", "Namuna Xato STIR", "1703206", "—", None, "152", "47190", "4.Savdo", None, None, None, "11"])
    ws.append(["10000006", stir(1), "Namuna Savdo MChJ (takror)", "1703206", "—", None, "152", "47190", "4.Savdo", None, None, None, "11"])
    ws.append([None] * 13)
    # 2) soliq ro'yxati (sarlavha 2-qatorda, OKED yo'q), varaq nomi kirillcha
    ws = wb.create_sheet("Термиз шаҳри")
    ws.append(["Namuna ro'yxat, 2026"])
    ws.append(["N", "ИНН", "Название", "Директор", "Рабочий телефон", "Домашний телефон", "Адрес", "Махалля", "Ишчилар сони"])
    ws.append([1, int(stir(11)), "Namuna Termiz MChJ", "Namunaviy Rahbar", "761112233", "761114455", "Namuna ko'chasi 11", "Namuna MFY", 7])
    ws.append([2, int(stir(12)), "Namuna Xizmat XK", "Namunaviy Rahbar 2", None, None, "Namuna ko'chasi 12", "Namuna MFY", "3 nafar"])
    # 3) Kitob ko'rinishi: «OKED 1» ustunida soha matni («4-Savdo»)
    ws = wb.create_sheet("Лист1")
    ws.append(["№", "INN", "NAME", "STREET", "PHONE", "OKED 1", "CHISL"])
    ws.append([1, stir(21), "Namuna Do'kon", "Namuna ko'chasi 21", "905556677", "4-Savdo", 2])
    ws.append([2, stir(22), "Namuna Klinika", "Namuna ko'chasi 22", None, "8-Sog'liqni saqlash", 12])
    # 4) yig'ma varaq va sarlavhasi tanilmaydigan varaq (qo'lda moslash uchun)
    ws = wb.create_sheet("Жами")
    ws.append(["Jami", 5])
    ws = wb.create_sheet("Boshqa")
    ws.append(["Soliq raqami", "Korxona", "Faoliyat"])
    ws.append([stir(31), "Namuna Boshqa MChJ", "47190 - Chakana savdo"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


if __name__ == "__main__":
    with open(sys.argv[1], "wb") as f:
        f.write(sample_xlsx())
    print(sys.argv[1], date.today())
