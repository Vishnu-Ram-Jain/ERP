"""GST State codes: the first two digits of a GSTIN (a fixed list, so no table)."""

STATES: dict[str, str] = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh", "05": "Uttarakhand",
    "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh", "10": "Bihar", "11": "Sikkim",
    "12": "Arunachal Pradesh", "13": "Nagaland", "14": "Manipur", "15": "Mizoram", "16": "Tripura",
    "17": "Meghalaya", "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha", "22": "Chhattisgarh",
    "23": "Madhya Pradesh", "24": "Gujarat", "26": "Dadra and Nagar Haveli and Daman and Diu", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "31": "Lakshadweep", "32": "Kerala", "33": "Tamil Nadu", "34": "Puducherry",
    "35": "Andaman and Nicobar Islands", "36": "Telangana", "37": "Andhra Pradesh", "38": "Ladakh",
    "97": "Other Territory",
}


def _key(name: str) -> str:
    return "".join(ch for ch in name.casefold().replace("&", "and") if ch.isalpha())


_BY_NAME = {_key(name): code for code, name in STATES.items()} | {
    "orissa": "21", "pondicherry": "34", "uttaranchal": "05", "newdelhi": "07", "nctofdelhi": "07",
    "damananddiu": "26", "dadraandnagarhaveli": "26", "telengana": "36"}


def code_of(name: str | None) -> str | None:
    """The code of a State written by name; None when it is empty or not recognised (never guessed)."""
    return _BY_NAME.get(_key(name or ""))
