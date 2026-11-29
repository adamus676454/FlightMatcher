"""
config.py – FlightMatcher airport dictionaries, origin/destination groups,
             metro groups, and city names.
             All data hard-coded locally (zero external downloads).
"""

import re

# ---------------------------------------------------------------------------
# Currency – hard-wired for the entire application
# ---------------------------------------------------------------------------
CURRENCY = "EUR"

# ---------------------------------------------------------------------------
# Origin groups (Polish airports + nearby hubs)
# ---------------------------------------------------------------------------
ORIGIN_GROUPS = {
    "PL_SOUTH": ["KRK", "KTW"],
    "PL_SOUTH_EXT": ["KRK", "KTW", "RZE", "WRO"],
    "PL_CENTRAL": ["WAW", "WMI", "LCJ", "RDO"],
    "PL_NORTH_WEST": ["GDN", "POZ", "SZZ", "BZG", "IEG", "SZY"],
    "PL_EAST": ["LUZ", "RZE"],
    "PL_ALL": ["KRK", "KTW", "RZE", "WRO", "WAW", "WMI", "LCJ", "RDO", "GDN", "POZ", "SZZ", "BZG", "LUZ", "SZY", "IEG"],
    "NEARBY_HUBS": ["VIE", "BUD", "BTS", "OSR", "PRG", "BER", "KSC", "VNO", "KUN"],
}

# ---------------------------------------------------------------------------
# Metropolitan groups – airports serving the same metro area
# ---------------------------------------------------------------------------
METRO_GROUPS = {
    "MILAN": ["BGY", "MXP", "LIN"],
    "ROME": ["FCO", "CIA"],
    "VENICE": ["VCE", "TSF"],
    "BARCELONA": ["BCN", "GRO", "REU"],
    "ISTANBUL": ["SAW", "IST"],
    "TENERIFE": ["TFS", "TFN"],
    "CYPRUS": ["PFO", "LCA"],
    "SICILY_EAST": ["CTA", "CIY"],
    "SICILY_WEST": ["PMO", "TPS"],
    "UAE_HUB": ["AUH", "DXB", "DWC", "SHJ"],
    "LONDON": ["STN", "LTN", "LGW"],
    "PARIS": ["CDG", "ORY", "BVA"],
    "STOCKHOLM": ["ARN", "NYO"],
    "OSLO": ["OSL", "TRF"],
    "BRUSSELS": ["CRL", "BRU"],
}

# ---------------------------------------------------------------------------
# Destination regions (Southern Europe, Balkans, Caucasus, Middle East,
# Maghreb) – only south-oriented directions
# ---------------------------------------------------------------------------
DESTINATION_REGIONS = {
    "ITALY_NORTH": ["BGY", "MXP", "LIN", "VCE", "TSF", "BLQ", "TRN", "VRN", "GOA", "TRS", "RMI"],
    "ITALY_CENTER_SOUTH": ["FCO", "CIA", "NAP", "BRI", "BDS", "PSR", "PSA", "PEG", "SUF", "QSR"],
    "ITALY_ISLANDS": ["CTA", "CIY", "PMO", "TPS", "CAG", "AHO", "OLB", "LMP"],
    "SPAIN_MAINLAND": ["BCN", "GRO", "REU", "MAD", "AGP", "ALC", "VLC", "SVQ", "LEI", "RMU", "CDT", "SDR", "ZAZ", "BIO", "OVD", "SCQ"],
    "SPAIN_BALEARICS": ["PMI", "IBZ", "MAH"],
    "SPAIN_CANARIES": ["TFS", "TFN", "LPA", "ACE", "FUE", "SPC"],
    "PORTUGAL": ["LIS", "OPO", "FAO", "FNC", "PDL"],
    "FRANCE_SOUTH": ["NCE", "MRS", "MPL", "TLS", "BZR", "PGF", "BIQ", "FSC", "BIA"],
    "GREECE_MAINLAND": ["ATH", "SKG", "PVK", "VOL", "KLX", "GPA"],
    "GREECE_ISLANDS": ["CHQ", "HER", "RHO", "CFU", "ZTH", "KGS", "JTR", "JMK", "EFL", "JSI", "MJT", "SMI"],
    "CYPRUS_MALTA": ["PFO", "LCA", "MLA"],
    "CROATIA_MONTENEGRO_SLOVENIA": ["ZAD", "SPU", "DBV", "PUY", "RJK", "ZAG", "TGD", "TIV", "LJU"],
    "ALBANIA_MACEDONIA_BOSNIA": ["TIA", "SKP", "OHD", "SJJ", "BNX", "TZL", "PRN"],
    "BULGARIA_ROMANIA_BLACK_SEA": ["SOF", "BOJ", "VAR", "PDV", "OTP", "CND"],
    "TURKEY": ["SAW", "IST", "AYT", "DLM", "BJV", "ADB", "ESB", "GZT", "TZX"],
    "CAUCASUS": ["KUT", "TBS", "BUS", "EVN", "GYD"],
    "MIDDLE_EAST_LEVANT": ["AMM", "AQJ", "TLV", "BEY"],
    "MIDDLE_EAST_GULF_EGYPT": ["AUH", "DXB", "DWC", "SHJ", "DOH", "KWI", "BAH", "MCT", "RUH", "JED", "DMM", "SLL", "HRG", "SSH", "SPX", "CAI", "RMF"],
    "MAGHREB_MOROCCO": ["RAK", "AGA", "FEZ", "TNG", "RBA", "NDR", "OUD", "ESU", "CMN", "TTU"],
    "MAGHREB_TUNISIA_ALGERIA": ["TUN", "MIR", "DJE", "NBE", "ALG", "ORN"],
}

# ---------------------------------------------------------------------------
# Human-readable city names for IATA codes
# ---------------------------------------------------------------------------
AIRPORT_CITY_NAMES = {
    # Poland
    "KRK": "Kraków",
    "KTW": "Katowice",
    "RZE": "Rzeszów",
    "WRO": "Wrocław",
    "WAW": "Warszawa Chopin",
    "WMI": "Warszawa Modlin",
    "GDN": "Gdańsk",
    "POZ": "Poznań",
    # Nearby hubs
    "VIE": "Wiedeń",
    "BUD": "Budapeszt",
    "BTS": "Bratysława",
    "OSR": "Ostrawa",
    # Italy North
    "BGY": "Mediolan Bergamo",
    "MXP": "Mediolan Malpensa",
    "LIN": "Mediolan Linate",
    "VCE": "Wenecja Marco Polo",
    "TSF": "Wenecja Treviso",
    "BLQ": "Bolonia",
    "TRN": "Turyn",
    "VRN": "Werona",
    "GOA": "Genua",
    "TRS": "Triest",
    "RMI": "Rimini",
    # Italy Center/South
    "FCO": "Rzym Fiumicino",
    "CIA": "Rzym Ciampino",
    "NAP": "Neapol",
    "BRI": "Bari",
    "BDS": "Brindisi",
    "PSR": "Pescara",
    "PSA": "Piza",
    "PEG": "Perugia",
    "SUF": "Lamezia Terme",
    "QSR": "Salerno",
    # Italy Islands
    "CTA": "Katania",
    "CIY": "Comiso",
    "PMO": "Palermo",
    "TPS": "Trapani",
    "CAG": "Cagliari",
    "AHO": "Alghero",
    "OLB": "Olbia",
    "LMP": "Lampedusa",
    # Spain Mainland
    "BCN": "Barcelona El Prat",
    "GRO": "Barcelona Girona",
    "REU": "Barcelona Reus",
    "MAD": "Madryt",
    "AGP": "Malaga",
    "ALC": "Alicante",
    "VLC": "Walencja",
    "SVQ": "Sewilla",
    "LEI": "Almeria",
    "RMU": "Murcia",
    "CDT": "Castellón",
    "SDR": "Santander",
    "ZAZ": "Saragossa",
    "BIO": "Bilbao",
    "OVD": "Oviedo/Asturia",
    "SCQ": "Santiago de Compostela",
    # Spain Balearics
    "PMI": "Palma de Mallorca",
    "IBZ": "Ibiza",
    "MAH": "Menorca",
    # Spain Canaries
    "TFS": "Teneryfa Południe",
    "TFN": "Teneryfa Północ",
    "LPA": "Gran Canaria",
    "ACE": "Lanzarote",
    "FUE": "Fuerteventura",
    "SPC": "La Palma",
    # Portugal
    "LIS": "Lizbona",
    "OPO": "Porto",
    "FAO": "Faro",
    "FNC": "Madera Funchal",
    "PDL": "Azory Ponta Delgada",
    # France South
    "NCE": "Nicea",
    "MRS": "Marsylia",
    "MPL": "Montpellier",
    "TLS": "Tuluza",
    "BZR": "Béziers",
    "PGF": "Perpignan",
    "BIQ": "Biarritz",
    "FSC": "Figari (Korsyka)",
    "BIA": "Bastia (Korsyka)",
    # Greece Mainland
    "ATH": "Ateny",
    "SKG": "Saloniki",
    "PVK": "Preveza/Lefkada",
    "VOL": "Wolos",
    "KLX": "Kalamata",
    "GPA": "Patras/Araxos",
    # Greece Islands
    "CHQ": "Chania (Kreta)",
    "HER": "Heraklion (Kreta)",
    "RHO": "Rodos",
    "CFU": "Korfu",
    "ZTH": "Zakynthos",
    "KGS": "Kos",
    "JTR": "Santorini",
    "JMK": "Mykonos",
    "EFL": "Kefalonia",
    "JSI": "Skiathos",
    "MJT": "Lesbos",
    "SMI": "Samos",
    # Cyprus & Malta
    "PFO": "Pafos",
    "LCA": "Larnaka",
    "MLA": "Malta",
    # Croatia, Montenegro, Slovenia
    "ZAD": "Zadar",
    "SPU": "Split",
    "DBV": "Dubrownik",
    "PUY": "Pula",
    "RJK": "Rijeka",
    "ZAG": "Zagrzeb",
    "TGD": "Podgorica",
    "TIV": "Tivat",
    "LJU": "Lublana",
    # Albania, North Macedonia, Bosnia, Kosovo
    "TIA": "Tirana",
    "SKP": "Skopje",
    "OHD": "Ohrid",
    "SJJ": "Sarajewo",
    "BNX": "Banja Luka",
    "TZL": "Tuzla",
    "PRN": "Prisztina",
    # Bulgaria, Romania, Black Sea
    "SOF": "Sofia",
    "BOJ": "Burgas",
    "VAR": "Warna",
    "PDV": "Płowdiw",
    "OTP": "Bukareszt",
    "CND": "Konstanca",
    # Turkey
    "SAW": "Stambuł Sabiha",
    "IST": "Stambuł",
    "AYT": "Antalya",
    "DLM": "Dalaman",
    "BJV": "Bodrum",
    "ADB": "Izmir",
    "ESB": "Ankara",
    "GZT": "Gaziantep",
    "TZX": "Trabzon",
    # Caucasus
    "KUT": "Kutaisi",
    "TBS": "Tbilisi",
    "BUS": "Batumi",
    "EVN": "Erywań",
    "GYD": "Baku",
    # Middle East Levant
    "AMM": "Amman",
    "AQJ": "Akaba",
    "TLV": "Tel Awiw",
    "BEY": "Bejrut",
    # Middle East Gulf & Egypt
    "AUH": "Abu Zabi",
    "DXB": "Dubaj",
    "DWC": "Dubaj Al Maktoum",
    "SHJ": "Szardża",
    "DOH": "Doha",
    "KWI": "Kuwejt",
    "BAH": "Bahrajn",
    "MCT": "Maskat",
    "RUH": "Rijad",
    "JED": "Dżudda",
    "DMM": "Dammam",
    "SLL": "Salalah",
    "HRG": "Hurghada",
    "SSH": "Sharm el-Sheikh",
    "SPX": "Sfinks (Kair)",
    "CAI": "Kair",
    "RMF": "Marsa Alam",
    # Maghreb Morocco
    "RAK": "Marrakesz",
    "AGA": "Agadir",
    "FEZ": "Fez",
    "TNG": "Tanger",
    "RBA": "Rabat",
    "NDR": "Nador",
    "OUD": "Oudja",
    "ESU": "Essaouira",
    "CMN": "Casablanca",
    "TTU": "Tetouan",
    # Maghreb Tunisia & Algeria
    "TUN": "Tunis",
    "MIR": "Monastir",
    "DJE": "Dżerba",
    "NBE": "Enfidha",
    "ALG": "Algier",
    "ORN": "Oran",
    # Additional Poland airports
    "LCJ": "Łódź",
    "SZZ": "Szczecin",
    "BZG": "Bydgoszcz",
    "LUZ": "Lublin",
    "SZY": "Olsztyn-Mazury",
    "IEG": "Zielona Góra",
    "RDO": "Warszawa Radom",
    # Additional Nearby hubs
    "PRG": "Praga",
    "BER": "Berlin",
    "KSC": "Koszyce",
    "VNO": "Wilno",
    "KUN": "Kowno",
    # Additional European low-cost airports
    "AOI": "Ankona",
    "CUF": "Cuneo",
    "PMF": "Parma",
    "REG": "Reggio Calabria",
    "XRY": "Jerez",
    "VGO": "Vigo",
    "GRX": "Granada",
    "GZP": "Alanya Gazipasa",
    "BVA": "Paryż Beauvais",
    "CDG": "Paryż CDG",
    "ORY": "Paryż Orly",
    "LYS": "Lyon",
    "NTE": "Nantes",
    "BOD": "Bordeaux",
    "CRL": "Bruksela Charleroi",
    "BRU": "Bruksela Zaventem",
    "EIN": "Eindhoven",
    "BSL": "Bazylea",
    "GVA": "Genewa",
    "ZRH": "Zurych",
    "STN": "Londyn Stansted",
    "LTN": "Londyn Luton",
    "LGW": "Londyn Gatwick",
    "DUB": "Dublin",
    "EDI": "Edynburg",
    "BLL": "Billund",
    "CPH": "Kopenhaga",
    "NYO": "Sztokholm Skavsta",
    "ARN": "Sztokholm Arlanda",
    "TRF": "Oslo Torp",
    "OSL": "Oslo",
    "RIX": "Ryga",
    "TLL": "Tallinn",
    "HEL": "Helsinki",
    "KEF": "Reykjavik Keflavik",
    "CLJ": "Kluż-Napoka",
    "IAS": "Jassy",
    "TSR": "Timisoara",
    "CRA": "Krajowa",
}

# ---------------------------------------------------------------------------
# Country names (EN, PL) per IATA code for country-based airport search
# ---------------------------------------------------------------------------
_COUNTRY_IATA_GROUPS: list[tuple[str, str, list[str]]] = [
    ("Poland", "Polska", ["KRK", "KTW", "RZE", "WRO", "WAW", "WMI", "GDN", "POZ", "LCJ", "SZZ", "BZG", "LUZ", "SZY", "IEG", "RDO"]),
    ("Austria", "Austria", ["VIE"]),
    ("Hungary", "Węgry", ["BUD"]),
    ("Slovakia", "Słowacja", ["BTS", "KSC"]),
    ("Czechia", "Czechy", ["OSR", "PRG"]),
    ("Germany", "Niemcy", ["BER"]),
    ("Lithuania", "Litwa", ["VNO", "KUN"]),
    ("Italy", "Włochy", [
        "BGY", "MXP", "LIN", "VCE", "TSF", "BLQ", "TRN", "VRN", "GOA", "TRS", "RMI",
        "FCO", "CIA", "NAP", "BRI", "BDS", "PSR", "PSA", "PEG", "SUF", "QSR",
        "CTA", "CIY", "PMO", "TPS", "CAG", "AHO", "OLB", "LMP",
        "AOI", "CUF", "PMF", "REG",
    ]),
    ("Spain", "Hiszpania", [
        "BCN", "GRO", "REU", "MAD", "AGP", "ALC", "VLC", "SVQ", "LEI", "RMU", "CDT", "SDR", "ZAZ", "BIO", "OVD", "SCQ",
        "PMI", "IBZ", "MAH",
        "TFS", "TFN", "LPA", "ACE", "FUE", "SPC",
        "XRY", "VGO", "GRX",
    ]),
    ("Portugal", "Portugalia", ["LIS", "OPO", "FAO", "FNC", "PDL"]),
    ("France", "Francja", ["NCE", "MRS", "MPL", "TLS", "BZR", "PGF", "BIQ", "FSC", "BIA", "BVA", "CDG", "ORY", "LYS", "NTE", "BOD"]),
    ("Greece", "Grecja", [
        "ATH", "SKG", "PVK", "VOL", "KLX", "GPA",
        "CHQ", "HER", "RHO", "CFU", "ZTH", "KGS", "JTR", "JMK", "EFL", "JSI", "MJT", "SMI",
    ]),
    ("Cyprus", "Cypr", ["PFO", "LCA"]),
    ("Malta", "Malta", ["MLA"]),
    ("Croatia", "Chorwacja", ["ZAD", "SPU", "DBV", "PUY", "RJK", "ZAG"]),
    ("Montenegro", "Czarnogóra", ["TGD", "TIV"]),
    ("Slovenia", "Słowenia", ["LJU"]),
    ("Albania", "Albania", ["TIA"]),
    ("North Macedonia", "Macedonia Północna", ["SKP", "OHD"]),
    ("Bosnia & Herzegovina", "Bośnia i Hercegowina", ["SJJ", "BNX", "TZL"]),
    ("Kosovo", "Kosowo", ["PRN"]),
    ("Bulgaria", "Bułgaria", ["SOF", "BOJ", "VAR", "PDV"]),
    ("Romania", "Rumunia", ["OTP", "CND", "CLJ", "IAS", "TSR", "CRA"]),
    ("Turkey", "Turcja", ["SAW", "IST", "AYT", "DLM", "BJV", "ADB", "ESB", "GZT", "TZX", "GZP"]),
    ("Georgia", "Gruzja", ["KUT", "TBS", "BUS"]),
    ("Armenia", "Armenia", ["EVN"]),
    ("Azerbaijan", "Azerbejdżan", ["GYD"]),
    ("Jordan", "Jordania", ["AMM", "AQJ"]),
    ("Israel", "Izrael", ["TLV"]),
    ("Lebanon", "Liban", ["BEY"]),
    ("UAE", "ZEA", ["AUH", "DXB", "DWC", "SHJ"]),
    ("Qatar", "Katar", ["DOH"]),
    ("Kuwait", "Kuwejt", ["KWI"]),
    ("Bahrain", "Bahrajn", ["BAH"]),
    ("Oman", "Oman", ["MCT", "SLL"]),
    ("Saudi Arabia", "Arabia Saudyjska", ["RUH", "JED", "DMM"]),
    ("Egypt", "Egipt", ["HRG", "SSH", "SPX", "CAI", "RMF"]),
    ("Morocco", "Maroko", ["RAK", "AGA", "FEZ", "TNG", "RBA", "NDR", "OUD", "ESU", "CMN", "TTU"]),
    ("Tunisia", "Tunezja", ["TUN", "MIR", "DJE", "NBE"]),
    ("Algeria", "Algieria", ["ALG", "ORN"]),
    ("Belgium", "Belgia", ["CRL", "BRU"]),
    ("Netherlands", "Holandia", ["EIN"]),
    ("Switzerland", "Szwajcaria", ["BSL", "GVA", "ZRH"]),
    ("United Kingdom", "Wielka Brytania", ["STN", "LTN", "LGW", "EDI"]),
    ("Ireland", "Irlandia", ["DUB"]),
    ("Denmark", "Dania", ["BLL", "CPH"]),
    ("Sweden", "Szwecja", ["NYO", "ARN"]),
    ("Norway", "Norwegia", ["TRF", "OSL"]),
    ("Latvia", "Łotwa", ["RIX"]),
    ("Estonia", "Estonia", ["TLL"]),
    ("Finland", "Finlandia", ["HEL"]),
    ("Iceland", "Islandia", ["KEF"]),
]

AIRPORT_COUNTRIES: dict[str, tuple[str, str]] = {
    code: (en_name, pl_name)
    for en_name, pl_name, codes in _COUNTRY_IATA_GROUPS
    for code in codes
}


def get_country_name(iata_code: str, lang: str = "EN") -> str:
    """Return localized country name ('EN' or 'PL') for an IATA code, or empty string if unknown."""
    pair = AIRPORT_COUNTRIES.get(iata_code.upper())
    if not pair:
        return ""
    return pair[1] if lang == "PL" else pair[0]

# ---------------------------------------------------------------------------
# Localized City Names Map (PL -> EN)
# ---------------------------------------------------------------------------
CITY_PL_TO_EN = {
    "Kraków": "Krakow",
    "Warszawa Chopin": "Warsaw Chopin",
    "Warszawa Modlin": "Warsaw Modlin",
    "Wrocław": "Wroclaw",
    "Gdańsk": "Gdansk",
    "Poznań": "Poznan",
    "Rzeszów": "Rzeszow",
    "Wiedeń": "Vienna",
    "Budapeszt": "Budapest",
    "Bratysława": "Bratislava",
    "Ostrawa": "Ostrava",
    "Mediolan Bergamo": "Milan Bergamo",
    "Mediolan Malpensa": "Milan Malpensa",
    "Mediolan Linate": "Milan Linate",
    "Wenecja Marco Polo": "Venice Marco Polo",
    "Wenecja Treviso": "Venice Treviso",
    "Turyn": "Turin",
    "Werona": "Verona",
    "Genua": "Genoa",
    "Triest": "Trieste",
    "Rzym Fiumicino": "Rome Fiumicino",
    "Rzym Ciampino": "Rome Ciampino",
    "Neapol": "Naples",
    "Piza": "Pisa",
    "Katania": "Catania",
    "Madryt": "Madrid",
    "Walencja": "Valencia",
    "Sewilla": "Seville",
    "Castellón": "Castellon",
    "Saragossa": "Zaragoza",
    "Oviedo/Asturia": "Oviedo/Asturias",
    "Teneryfa Południe": "Tenerife South",
    "Teneryfa Północ": "Tenerife North",
    "Lizbona": "Lisbon",
    "Madera Funchal": "Madeira Funchal",
    "Azory Ponta Delgada": "Azores Ponta Delgada",
    "Nicea": "Nice",
    "Marsylia": "Marseille",
    "Tuluza": "Toulouse",
    "Béziers": "Beziers",
    "Figari (Korsyka)": "Figari (Corsica)",
    "Bastia (Korsyka)": "Bastia (Corsica)",
    "Ateny": "Athens",
    "Saloniki": "Thessaloniki",
    "Wolos": "Volos",
    "Chania (Kreta)": "Chania (Crete)",
    "Heraklion (Kreta)": "Heraklion (Crete)",
    "Rodos": "Rhodes",
    "Korfu": "Corfu",
    "Pafos": "Paphos",
    "Larnaka": "Larnaca",
    "Dubrownik": "Dubrovnik",
    "Zagrzeb": "Zagreb",
    "Lublana": "Ljubljana",
    "Sarajewo": "Sarajevo",
    "Prisztina": "Pristina",
    "Warna": "Varna",
    "Płowdiw": "Plovdiv",
    "Bukareszt": "Bucharest",
    "Konstanca": "Constanta",
    "Stambuł Sabiha": "Istanbul Sabiha",
    "Stambuł": "Istanbul",
    "Erywań": "Yerevan",
    "Akaba": "Aqaba",
    "Tel Awiw": "Tel Aviv",
    "Bejrut": "Beirut",
    "Abu Zabi": "Abu Dhabi",
    "Dubaj": "Dubai",
    "Dubaj Al Maktoum": "Dubai Al Maktoum",
    "Szardża": "Sharjah",
    "Kuwejt": "Kuwait",
    "Bahrajn": "Bahrain",
    "Maskat": "Muscat",
    "Rijad": "Riyadh",
    "Dżudda": "Jeddah",
    "Sfinks (Kair)": "Sphinx (Cairo)",
    "Kair": "Cairo",
    "Marrakesz": "Marrakesh",
    "Tanger": "Tangier",
    "Dżerba": "Djerba",
    "Algier": "Algiers",
    "Łódź": "Lodz",
    "Szczecin": "Szczecin",
    "Lublin": "Lublin",
    "Zielona Góra": "Zielona Gora",
    "Warszawa Radom": "Warsaw Radom",
    "Praga": "Prague",
    "Koszyce": "Kosice",
    "Wilno": "Vilnius",
    "Kowno": "Kaunas",
    "Ankona": "Ancona",
    "Paryż Beauvais": "Paris Beauvais",
    "Paryż CDG": "Paris CDG",
    "Paryż Orly": "Paris Orly",
    "Bruksela Charleroi": "Brussels Charleroi",
    "Bruksela Zaventem": "Brussels Zaventem",
    "Bazylea": "Basel",
    "Genewa": "Geneva",
    "Zurych": "Zurich",
    "Londyn Stansted": "London Stansted",
    "Londyn Luton": "London Luton",
    "Londyn Gatwick": "London Gatwick",
    "Edynburg": "Edinburgh",
    "Kopenhaga": "Copenhagen",
    "Sztokholm Skavsta": "Stockholm Skavsta",
    "Sztokholm Arlanda": "Stockholm Arlanda",
    "Ryga": "Riga",
    "Kluż-Napoka": "Cluj-Napoca",
    "Jassy": "Iasi",
    "Krajowa": "Craiova",
}


def get_metro_group(iata_code: str) -> str:
    """Return the metro-group name for an airport code.

    If the airport belongs to a defined METRO_GROUP (e.g. BGY → MILAN),
    return that group name.  Otherwise the airport IS its own group.
    """
    code_up = (iata_code or "").strip().upper()
    for group_name, codes in METRO_GROUPS.items():
        if code_up in codes:
            return group_name
    return code_up


def get_city_name(iata_code: str) -> str:
    """Return a human-readable city name for an IATA code, or the code itself."""
    return AIRPORT_CITY_NAMES.get(iata_code, iata_code)


def normalize_iata_code(val: str) -> str:
    """Extract clean 3-letter uppercase ASCII IATA code from 'City (IATA)', city name, or raw code."""
    if not val:
        return ""
    s = str(val).strip()
    m = re.search(r"\(([A-Za-z]{3})\)\s*$", s)
    if m:
        return m.group(1).upper()
    s_up = s.upper()
    if s_up in AIRPORT_CITY_NAMES:
        return s_up
    # Reverse lookup by Polish or English city name (handles 3-letter cities like 'Kos' -> 'KGS')
    s_low = s.lower()
    for code, city_pl in AIRPORT_CITY_NAMES.items():
        if city_pl.lower() == s_low:
            return code
        city_en = CITY_PL_TO_EN.get(city_pl)
        if city_en and city_en.lower() == s_low:
            return code
    if len(s_up) == 3 and s_up.isascii() and s_up.isalpha():
        return s_up
    return s_up


def normalize_iata_list(codes: list[str] | None) -> list[str]:
    """Return deduplicated list of clean 3-letter uppercase ASCII IATA codes."""
    if not codes:
        return []
    result: list[str] = []
    for c in codes:
        norm = normalize_iata_code(c)
        if len(norm) == 3 and norm.isascii() and norm.isalpha() and norm not in result:
            result.append(norm)
    return result


def expand_with_metro_siblings(airports: list[str]) -> list[str]:
    """For a given list of IATA codes, return the list expanded with all sibling airports
    from the same METRO_GROUPS entries (preserving order, no duplicates)."""
    airports = normalize_iata_list(airports)
    result: list[str] = list(airports)
    for code in airports:
        for group_codes in METRO_GROUPS.values():
            if code in group_codes:
                for sibling in group_codes:
                    if sibling not in result:
                        result.append(sibling)
    return result
