"""Made up messages in the same shape as the real ones. No real card,
amount, balance or merchant from anyone's account."""

HALK_OK = ("USPESNA TRN so VISA*0000 na iznos 480,00 MKD Raspolozlivo saldo "
           "12.345,00 MKD 10.12.2026 god 19:30h MOVIE THEATER 1")
HALK_BIG = ("USPESNA TRN so Mastercard Debit na iznos 1.234,50 MKD Raspolozlivo saldo "
            "100.000,00 MKD 03.01.2027 god 08:05h CORNER MARKET 7")
HALK_EUR = ("USPESNA TRN so VISA*0000 na iznos 9,99 EUR Raspolozlivo saldo "
            "5.000,00 MKD 11.12.2026 god 02:10h EXAMPLE STREAMING")
HALK_FAILED = ("Transakcijata e neuspesna so VISA*0000 na iznos od 1,00 EUR na POS "
               "SOME HOSTING* HOLD ONLY - BERLIN/ na 10.12.2026 19:31")
HALK_HOLD = ("USPESNA TRN so VISA*0000 na iznos 1,00 EUR Raspolozlivo saldo "
             "5.000,00 MKD 10.12.2026 god 19:32h SOME HOSTING* HOLD ONLY")
UNI_OK = ("USPESNO plakanje so Mastercard **0000 karticka, iznos 215,00 MKD, "
          "CORNER SHOP 12 SKOPJE MKDMK. Info na 020000000")

OTP = "Vasiot kod za plakanje e 123456. Ne go spodeluvajte."
OTP_IN_TEMPLATE = ("USPESNA TRN so VISA*0000 kod 1234 na iznos 480,00 MKD Raspolozlivo saldo "
                   "12.345,00 MKD 10.12.2026 god 19:30h MOVIE THEATER 1")
FULL_CARD = ("USPESNA TRN so 4000000000000000 na iznos 480,00 MKD Raspolozlivo saldo "
             "12.345,00 MKD 10.12.2026 god 19:30h MOVIE THEATER 1")
CYRILLIC = "Вашата картичка е додадена во Apple Pay."
MARKETING = "Iskoristete go popustot od 20% vo nasata aplikacija!"


def halk(amount: str, time: str, merchant: str = "CORNER MARKET 7", day: str = "12.12.2026") -> str:
    return (f"USPESNA TRN so VISA*0000 na iznos {amount} MKD Raspolozlivo saldo "
            f"8.765,00 MKD {day} god {time}h {merchant}")
