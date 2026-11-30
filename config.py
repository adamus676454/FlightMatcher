"""
config.py – FlightMatcher airport dictionaries, compact 3-8 airport destination regions,
             metro groups, EN/PL city & country mappings, and optional custom CSV loader.
             All core data hard-coded locally (zero external downloads).
"""

from __future__ import annotations

import csv
import os
import re
import unicodedata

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
    "PL_ALL": [
        "KRK", "KTW", "RZE", "WRO", "WAW", "WMI", "LCJ", "RDO",
        "GDN", "POZ", "SZZ", "BZG", "LUZ", "SZY", "IEG",
    ],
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
    "GLASGOW": ["GLA", "PIK"],
    "PARIS": ["CDG", "ORY", "BVA"],
    "STOCKHOLM": ["ARN", "NYO"],
    "OSLO": ["OSL", "TRF"],
    "BRUSSELS": ["CRL", "BRU"],
    "CAIRO": ["CAI", "SPX"],
}

# ---------------------------------------------------------------------------
# Tactical Destination Regions (compact 3–8 low-cost airports per region so
# each preset maps cleanly to 1 SerpApi chunk of <=6, or at most 2 chunks).
# Custom CSV airports are intentionally NEVER auto-injected into these presets.
# ---------------------------------------------------------------------------
DESTINATION_REGIONS = {
    # Italy (3–6 per group)
    "ITALY_NORTH": ["BGY", "MXP", "LIN", "VCE", "TSF", "BLQ"],
    "ITALY_NORTH_WEST_ADRIATIC": ["TRN", "VRN", "GOA", "TRS", "RMI", "AOI"],
    "ITALY_CENTER": ["FCO", "CIA", "PSA", "PEG", "PSR"],
    "ITALY_SOUTH": ["NAP", "BRI", "BDS", "SUF", "QSR", "REG"],
    "ITALY_SICILY": ["CTA", "CIY", "PMO", "TPS", "LMP"],
    "ITALY_SARDINIA": ["CAG", "AHO", "OLB"],
    # Spain & Portugal (3–6 per group)
    "SPAIN_EAST_CATALONIA": ["BCN", "GRO", "REU", "VLC", "CDT", "ALC"],
    "SPAIN_SOUTH_CENTRAL": ["MAD", "AGP", "SVQ", "LEI", "RMU", "GRX"],
    "SPAIN_NORTH": ["SDR", "ZAZ", "BIO", "OVD", "SCQ", "VGO"],
    "SPAIN_BALEARICS": ["PMI", "IBZ", "MAH"],
    "SPAIN_CANARIES": ["TFS", "TFN", "LPA", "ACE", "FUE", "SPC"],
    "PORTUGAL": ["LIS", "OPO", "FAO", "FNC", "PDL"],
    # France, Benelux, Alpine & West Germany (5–6 per group)
    "FRANCE_RIVIERA_CORSICA": ["NCE", "MRS", "MPL", "FSC", "BIA"],
    "FRANCE_SOUTHWEST": ["TLS", "BZR", "PGF", "BIQ", "BOD"],
    "FRANCE_NORTH_BENELUX": ["BVA", "CDG", "ORY", "CRL", "BRU", "EIN"],
    "ALPINE_GERMANY_WEST": ["BSL", "GVA", "ZRH", "FMM", "DTM", "CGN"],
    # UK & Ireland Low-Cost (5–6 per group)
    "UK_SCOTLAND_NORTH": ["EDI", "GLA", "PIK", "ABZ", "NCL", "BFS"],
    "UK_ENGLAND_MIDLANDS_NORTH": ["MAN", "LPL", "BHX", "EMA", "LBA"],
    "UK_LONDON_SOUTH": ["STN", "LTN", "LGW", "BRS", "BOH"],
    "IRELAND": ["DUB", "SNN", "ORK", "NOC", "KIR"],
    # Nordics, Baltics & Iceland Low-Cost (5–6 per group)
    "NORWAY_WEST_FJORDS": ["SVG", "BGO", "TRD", "AES", "HAU", "TOS"],
    "NORWAY_EAST_DENMARK": ["OSL", "TRF", "CPH", "BLL", "AAR"],
    "SWEDEN_FINLAND": ["ARN", "NYO", "GOT", "MMX", "HEL", "TKU"],
    "BALTICS_ICELAND": ["RIX", "TLL", "VNO", "KUN", "KEF"],
    # Greece, Cyprus & Malta (3–6 per group)
    "GREECE_MAINLAND": ["ATH", "SKG", "PVK", "VOL", "KLX", "GPA"],
    "GREECE_CRETE_SOUTH_ISLANDS": ["CHQ", "HER", "RHO", "KGS", "JTR", "JMK"],
    "GREECE_IONIAN_NORTH_AEGEAN": ["CFU", "ZTH", "EFL", "JSI", "MJT", "SMI"],
    "CYPRUS_MALTA": ["PFO", "LCA", "MLA"],
    # Balkans & Romania/Bulgaria (4–7 per group)
    "CROATIA_NORTH_SLOVENIA": ["ZAD", "PUY", "RJK", "ZAG", "LJU"],
    "DALMATIA_MONTENEGRO": ["SPU", "DBV", "TGD", "TIV"],
    "ALBANIA_MACEDONIA_BOSNIA": ["TIA", "SKP", "OHD", "SJJ", "BNX", "TZL", "PRN"],
    "BULGARIA_ROMANIA_SOUTH": ["SOF", "BOJ", "VAR", "PDV", "OTP", "CND"],
    "ROMANIA_TRANSYLVANIA_EAST": ["CLJ", "IAS", "TSR", "CRA"],
    # Turkey, Caucasus, Middle East & Maghreb (4–6 per group)
    "TURKEY_WEST_RIVIERA": ["SAW", "IST", "AYT", "DLM", "BJV", "ADB"],
    "TURKEY_CENTRAL_EAST": ["ESB", "GZT", "TZX", "GZP"],
    "CAUCASUS": ["KUT", "TBS", "BUS", "EVN", "GYD"],
    "MIDDLE_EAST_LEVANT": ["AMM", "AQJ", "TLV", "BEY"],
    "EGYPT": ["HRG", "SSH", "SPX", "CAI", "RMF"],
    "MIDDLE_EAST_GULF": ["AUH", "DXB", "DWC", "SHJ", "DOH", "MCT"],
    "ARABIAN_PENINSULA": ["KWI", "BAH", "RUH", "JED", "DMM", "SLL"],
    "MOROCCO_SOUTH_CENTRAL": ["RAK", "AGA", "ESU", "CMN", "RBA"],
    "MOROCCO_NORTH_EAST": ["FEZ", "TNG", "NDR", "OUD", "TTU"],
    "MAGHREB_TUNISIA_ALGERIA": ["TUN", "MIR", "DJE", "NBE", "ALG", "ORN"],
}

# ---------------------------------------------------------------------------
# Built-in human-readable city names for IATA codes (Polish primary)
# ---------------------------------------------------------------------------
_BASE_AIRPORT_CITY_NAMES: dict[str, str] = {
    # Poland
    "KRK": "Kraków",
    "KTW": "Katowice",
    "RZE": "Rzeszów",
    "WRO": "Wrocław",
    "WAW": "Warszawa Chopin",
    "WMI": "Warszawa Modlin",
    "GDN": "Gdańsk",
    "POZ": "Poznań",
    "LCJ": "Łódź",
    "SZZ": "Szczecin",
    "BZG": "Bydgoszcz",
    "LUZ": "Lublin",
    "SZY": "Olsztyn-Mazury",
    "IEG": "Zielona Góra",
    "RDO": "Warszawa Radom",
    # Nearby hubs & Germany
    "VIE": "Wiedeń",
    "BUD": "Budapeszt",
    "BTS": "Bratysława",
    "OSR": "Ostrawa",
    "PRG": "Praga",
    "BER": "Berlin",
    "KSC": "Koszyce",
    "VNO": "Wilno",
    "KUN": "Kowno",
    "DTM": "Dortmund",
    "FMM": "Memmingen",
    "HHN": "Frankfurt Hahn",
    "CGN": "Kolonia",
    "HAM": "Hamburg",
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
    "AOI": "Ankona",
    "CUF": "Cuneo",
    "PMF": "Parma",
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
    "REG": "Reggio Calabria",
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
    "XRY": "Jerez",
    "VGO": "Vigo",
    "GRX": "Granada",
    # Spain Balearics & Canaries
    "PMI": "Palma de Mallorca",
    "IBZ": "Ibiza",
    "MAH": "Menorca",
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
    # France, Benelux & Switzerland
    "NCE": "Nicea",
    "MRS": "Marsylia",
    "MPL": "Montpellier",
    "TLS": "Tuluza",
    "BZR": "Béziers",
    "PGF": "Perpignan",
    "BIQ": "Biarritz",
    "FSC": "Figari (Korsyka)",
    "BIA": "Bastia (Korsyka)",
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
    # UK & Ireland Low-Cost
    "STN": "Londyn Stansted",
    "LTN": "Londyn Luton",
    "LGW": "Londyn Gatwick",
    "EDI": "Edynburg",
    "GLA": "Glasgow",
    "PIK": "Glasgow Prestwick",
    "ABZ": "Aberdeen",
    "NCL": "Newcastle",
    "BFS": "Belfast",
    "MAN": "Manchester",
    "LPL": "Liverpool",
    "BHX": "Birmingham",
    "EMA": "East Midlands",
    "LBA": "Leeds Bradford",
    "BRS": "Bristol",
    "BOH": "Bournemouth",
    "DUB": "Dublin",
    "SNN": "Shannon",
    "ORK": "Cork",
    "NOC": "Knock",
    "KIR": "Kerry",
    # Nordics, Baltics & Iceland Low-Cost
    "SVG": "Stavanger",
    "BGO": "Bergen",
    "TRD": "Trondheim",
    "AES": "Ålesund",
    "HAU": "Haugesund",
    "TOS": "Tromsø",
    "OSL": "Oslo",
    "TRF": "Oslo Torp",
    "BLL": "Billund",
    "CPH": "Kopenhaga",
    "AAR": "Aarhus",
    "NYO": "Sztokholm Skavsta",
    "ARN": "Sztokholm Arlanda",
    "GOT": "Göteborg",
    "MMX": "Malmö",
    "VXO": "Växjö",
    "HEL": "Helsinki",
    "TKU": "Turku",
    "RIX": "Ryga",
    "TLL": "Tallinn",
    "KEF": "Reykjavik Keflavik",
    # Greece Mainland & Islands
    "ATH": "Ateny",
    "SKG": "Saloniki",
    "PVK": "Preveza/Lefkada",
    "VOL": "Wolos",
    "KLX": "Kalamata",
    "GPA": "Patras/Araxos",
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
    # Balkans, Bulgaria & Romania
    "ZAD": "Zadar",
    "SPU": "Split",
    "DBV": "Dubrownik",
    "PUY": "Pula",
    "RJK": "Rijeka",
    "ZAG": "Zagrzeb",
    "TGD": "Podgorica",
    "TIV": "Tivat",
    "LJU": "Lublana",
    "TIA": "Tirana",
    "SKP": "Skopje",
    "OHD": "Ohrid",
    "SJJ": "Sarajewo",
    "BNX": "Banja Luka",
    "TZL": "Tuzla",
    "PRN": "Prisztina",
    "SOF": "Sofia",
    "BOJ": "Burgas",
    "VAR": "Warna",
    "PDV": "Płowdiw",
    "OTP": "Bukareszt",
    "CND": "Konstanca",
    "CLJ": "Kluż-Napoka",
    "IAS": "Jassy",
    "TSR": "Timisoara",
    "CRA": "Krajowa",
    # Turkey & Caucasus
    "SAW": "Stambuł Sabiha",
    "IST": "Stambuł",
    "AYT": "Antalya",
    "DLM": "Dalaman",
    "BJV": "Bodrum",
    "ADB": "Izmir",
    "ESB": "Ankara",
    "GZT": "Gaziantep",
    "TZX": "Trabzon",
    "GZP": "Alanya Gazipasa",
    "KUT": "Kutaisi",
    "TBS": "Tbilisi",
    "BUS": "Batumi",
    "EVN": "Erywań",
    "GYD": "Baku",
    # Middle East, Gulf, Egypt & Maghreb
    "AMM": "Amman",
    "AQJ": "Akaba",
    "TLV": "Tel Awiw",
    "BEY": "Bejrut",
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
    "TUN": "Tunis",
    "MIR": "Monastir",
    "DJE": "Dżerba",
    "NBE": "Enfidha",
    "ALG": "Algier",
    "ORN": "Oran",
}

# ---------------------------------------------------------------------------
# Country names (EN, PL) per IATA code + ISO-2 country code lookup for CSV
# ---------------------------------------------------------------------------
_COUNTRY_IATA_GROUPS: list[tuple[str, str, list[str]]] = [
    ("Poland", "Polska", ["KRK", "KTW", "RZE", "WRO", "WAW", "WMI", "GDN", "POZ", "LCJ", "SZZ", "BZG", "LUZ", "SZY", "IEG", "RDO"]),
    ("Austria", "Austria", ["VIE"]),
    ("Hungary", "Węgry", ["BUD"]),
    ("Slovakia", "Słowacja", ["BTS", "KSC"]),
    ("Czechia", "Czechy", ["OSR", "PRG"]),
    ("Germany", "Niemcy", ["BER", "DTM", "FMM", "HHN", "CGN", "HAM"]),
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
    ("United Kingdom", "Wielka Brytania", [
        "STN", "LTN", "LGW", "EDI", "GLA", "PIK", "ABZ", "NCL", "BFS",
        "MAN", "LPL", "BHX", "EMA", "LBA", "BRS", "BOH",
    ]),
    ("Ireland", "Irlandia", ["DUB", "SNN", "ORK", "NOC", "KIR"]),
    ("Denmark", "Dania", ["BLL", "CPH", "AAR"]),
    ("Sweden", "Szwecja", ["NYO", "ARN", "GOT", "MMX", "VXO"]),
    ("Norway", "Norwegia", ["TRF", "OSL", "SVG", "BGO", "TRD", "AES", "HAU", "TOS"]),
    ("Latvia", "Łotwa", ["RIX"]),
    ("Estonia", "Estonia", ["TLL"]),
    ("Finland", "Finlandia", ["HEL", "TKU"]),
    ("Iceland", "Islandia", ["KEF"]),
]

COUNTRY_CODE_TO_NAMES: dict[str, tuple[str, str]] = {
    "PL": ("Poland", "Polska"),
    "AT": ("Austria", "Austria"),
    "HU": ("Hungary", "Węgry"),
    "SK": ("Slovakia", "Słowacja"),
    "CZ": ("Czechia", "Czechy"),
    "DE": ("Germany", "Niemcy"),
    "LT": ("Lithuania", "Litwa"),
    "IT": ("Italy", "Włochy"),
    "ES": ("Spain", "Hiszpania"),
    "PT": ("Portugal", "Portugalia"),
    "FR": ("France", "Francja"),
    "GR": ("Greece", "Grecja"),
    "CY": ("Cyprus", "Cypr"),
    "MT": ("Malta", "Malta"),
    "HR": ("Croatia", "Chorwacja"),
    "ME": ("Montenegro", "Czarnogóra"),
    "SI": ("Slovenia", "Słowenia"),
    "AL": ("Albania", "Albania"),
    "MK": ("North Macedonia", "Macedonia Północna"),
    "BA": ("Bosnia & Herzegovina", "Bośnia i Hercegowina"),
    "XK": ("Kosovo", "Kosowo"),
    "RS": ("Serbia", "Serbia"),
    "BG": ("Bulgaria", "Bułgaria"),
    "RO": ("Romania", "Rumunia"),
    "MD": ("Moldova", "Mołdawia"),
    "TR": ("Turkey", "Turcja"),
    "GE": ("Georgia", "Gruzja"),
    "AM": ("Armenia", "Armenia"),
    "AZ": ("Azerbaijan", "Azerbejdżan"),
    "JO": ("Jordan", "Jordania"),
    "IL": ("Israel", "Izrael"),
    "LB": ("Lebanon", "Liban"),
    "AE": ("UAE", "ZEA"),
    "QA": ("Qatar", "Katar"),
    "KW": ("Kuwait", "Kuwejt"),
    "BH": ("Bahrain", "Bahrajn"),
    "OM": ("Oman", "Oman"),
    "SA": ("Saudi Arabia", "Arabia Saudyjska"),
    "EG": ("Egypt", "Egipt"),
    "MA": ("Morocco", "Maroko"),
    "TN": ("Tunisia", "Tunezja"),
    "DZ": ("Algeria", "Algieria"),
    "BE": ("Belgium", "Belgia"),
    "NL": ("Netherlands", "Holandia"),
    "LU": ("Luxembourg", "Luksemburg"),
    "CH": ("Switzerland", "Szwajcaria"),
    "GB": ("United Kingdom", "Wielka Brytania"),
    "UK": ("United Kingdom", "Wielka Brytania"),
    "IE": ("Ireland", "Irlandia"),
    "DK": ("Denmark", "Dania"),
    "SE": ("Sweden", "Szwecja"),
    "NO": ("Norway", "Norwegia"),
    "LV": ("Latvia", "Łotwa"),
    "EE": ("Estonia", "Estonia"),
    "FI": ("Finland", "Finlandia"),
    "IS": ("Iceland", "Islandia"),
    "US": ("United States", "Stany Zjednoczone"),
    "CA": ("Canada", "Kanada"),
    "MX": ("Mexico", "Meksyk"),
    "BR": ("Brazil", "Brazylia"),
    "TH": ("Thailand", "Tajlandia"),
    "JP": ("Japan", "Japonia"),
    "CN": ("China", "Chiny"),
    "KR": ("South Korea", "Korea Południowa"),
    "SG": ("Singapore", "Singapur"),
    "MY": ("Malaysia", "Malezja"),
    "VN": ("Vietnam", "Wietnam"),
    "ID": ("Indonesia", "Indonezja"),
    "IN": ("India", "Indie"),
    "LK": ("Sri Lanka", "Sri Lanka"),
    "MV": ("Maldives", "Malediwy"),
    "AU": ("Australia", "Australia"),
}

_BASE_AIRPORT_COUNTRIES: dict[str, tuple[str, str]] = {
    code: (en_name, pl_name)
    for en_name, pl_name, codes in _COUNTRY_IATA_GROUPS
    for code in codes
}

# ---------------------------------------------------------------------------
# Localized City Names Map (PL -> EN)
# ---------------------------------------------------------------------------
_BASE_CITY_PL_TO_EN: dict[str, str] = {
    "Kraków": "Krakow",
    "Warszawa Chopin": "Warsaw Chopin",
    "Warszawa Modlin": "Warsaw Modlin",
    "Wrocław": "Wroclaw",
    "Gdańsk": "Gdansk",
    "Poznań": "Poznan",
    "Rzeszów": "Rzeszow",
    "Łódź": "Lodz",
    "Szczecin": "Szczecin",
    "Lublin": "Lublin",
    "Zielona Góra": "Zielona Gora",
    "Warszawa Radom": "Warsaw Radom",
    "Wiedeń": "Vienna",
    "Budapeszt": "Budapest",
    "Bratysława": "Bratislava",
    "Ostrawa": "Ostrava",
    "Praga": "Prague",
    "Koszyce": "Kosice",
    "Wilno": "Vilnius",
    "Kowno": "Kaunas",
    "Kolonia": "Cologne",
    "Mediolan Bergamo": "Milan Bergamo",
    "Mediolan Malpensa": "Milan Malpensa",
    "Mediolan Linate": "Milan Linate",
    "Wenecja Marco Polo": "Venice Marco Polo",
    "Wenecja Treviso": "Venice Treviso",
    "Turyn": "Turin",
    "Werona": "Verona",
    "Genua": "Genoa",
    "Triest": "Trieste",
    "Ankona": "Ancona",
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
    "Ålesund": "Alesund",
    "Tromsø": "Tromso",
    "Kopenhaga": "Copenhagen",
    "Sztokholm Skavsta": "Stockholm Skavsta",
    "Sztokholm Arlanda": "Stockholm Arlanda",
    "Göteborg": "Gothenburg",
    "Malmö": "Malmo",
    "Växjö": "Vaxjo",
    "Ryga": "Riga",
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
    "Kluż-Napoka": "Cluj-Napoca",
    "Jassy": "Iasi",
    "Krajowa": "Craiova",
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
}

# Active runtime dictionaries (base + optional custom CSV entries)
AIRPORT_CITY_NAMES: dict[str, str] = dict(_BASE_AIRPORT_CITY_NAMES)
AIRPORT_COUNTRIES: dict[str, tuple[str, str]] = dict(_BASE_AIRPORT_COUNTRIES)
CITY_PL_TO_EN: dict[str, str] = dict(_BASE_CITY_PL_TO_EN)
CUSTOM_AIRPORTS: dict[str, dict[str, str]] = {}

CUSTOM_AIRPORTS_CSV_PATH = os.path.join(
    os.path.dirname(__file__), "data", "custom_airports.csv"
)


def _fold_ascii(text: str) -> str:
    """Fold Polish/Nordic/Latin diacritics to plain lowercase ASCII for fuzzy city lookup."""
    s = (
        text.replace("ł", "l").replace("Ł", "L")
        .replace("ø", "o").replace("Ø", "O")
        .replace("å", "a").replace("Å", "A")
        .replace("æ", "ae").replace("Æ", "AE")
    )
    decomposed = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def load_custom_airports_csv(csv_path: str | None = None) -> int:
    """Load optional user-managed CSV (`iata,city_en,city_pl,country_code`) into lookup dicts.

    Crucial invariant: Custom CSV airports become searchable in manual airport selection
    (`AIRPORT_CITY_NAMES`, `CITY_PL_TO_EN`, `AIRPORT_COUNTRIES`) WITHOUT modifying
    `DESTINATION_REGIONS`, `ORIGIN_GROUPS`, or `METRO_GROUPS` presets.
    """
    target_path = csv_path if csv_path is not None else CUSTOM_AIRPORTS_CSV_PATH

    # Reset to clean built-in dictionaries first so repeated reloads are deterministic
    AIRPORT_CITY_NAMES.clear()
    AIRPORT_CITY_NAMES.update(_BASE_AIRPORT_CITY_NAMES)
    AIRPORT_COUNTRIES.clear()
    AIRPORT_COUNTRIES.update(_BASE_AIRPORT_COUNTRIES)
    CITY_PL_TO_EN.clear()
    CITY_PL_TO_EN.update(_BASE_CITY_PL_TO_EN)
    CUSTOM_AIRPORTS.clear()

    if not target_path or not os.path.exists(target_path):
        return 0

    loaded = 0
    try:
        with open(target_path, encoding="utf-8") as fh:
            data_lines = [
                line for line in fh
                if line.strip() and not line.lstrip().startswith("#")
            ]
        if not data_lines:
            return 0

        reader = csv.reader(data_lines)
        for row_idx, row in enumerate(reader):
            cols = [c.strip() for c in row]
            if not cols or not cols[0]:
                continue
            if row_idx == 0 and cols[0].lower() in ("iata", "code", "iata_code"):
                continue

            iata = cols[0].upper()
            if len(iata) != 3 or not iata.isascii() or not iata.isalpha():
                continue

            city_en_raw = cols[1] if len(cols) > 1 and cols[1] else iata
            city_pl_raw = cols[2] if len(cols) > 2 and cols[2] else city_en_raw
            cc_raw = cols[3].upper() if len(cols) > 3 and cols[3] else ""

            city_en_clean = _fold_ascii(city_en_raw).strip() or iata
            city_pl_clean = city_pl_raw.strip() or city_en_clean

            if cc_raw in COUNTRY_CODE_TO_NAMES:
                country_pair = COUNTRY_CODE_TO_NAMES[cc_raw]
            elif len(cols) > 5 and cols[4] and cols[5]:
                country_pair = (cols[4], cols[5])
            elif cc_raw:
                country_pair = (cc_raw, cc_raw)
            else:
                country_pair = AIRPORT_COUNTRIES.get(iata, ("Custom", "Własne"))

            # Do not overwrite built-in core mappings unless it's a brand-new IATA code
            if iata not in _BASE_AIRPORT_CITY_NAMES:
                AIRPORT_CITY_NAMES[iata] = city_pl_clean
                CITY_PL_TO_EN[city_pl_clean] = city_en_clean
                AIRPORT_COUNTRIES[iata] = country_pair
            CUSTOM_AIRPORTS[iata] = {
                "iata": iata,
                "city_en": city_en_clean,
                "city_pl": city_pl_clean,
                "country_code": cc_raw,
                "country_en": country_pair[0],
                "country_pl": country_pair[1],
            }
            loaded += 1
    except Exception:
        return loaded

    return loaded


# Load optional data/custom_airports.csv automatically on module import
load_custom_airports_csv()


def get_country_name(iata_code: str, lang: str = "EN") -> str:
    """Return localized country name ('EN' or 'PL') for an IATA code, or empty string if unknown."""
    pair = AIRPORT_COUNTRIES.get((iata_code or "").strip().upper())
    if not pair:
        return ""
    return pair[1] if lang == "PL" else pair[0]


def get_metro_group(iata_code: str) -> str:
    """Return the metro-group name for an airport code (or the code itself if standalone)."""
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
    # Reverse lookup by Polish, English, or ASCII-folded city name (handles 'Kos' -> 'KGS', 'Goteborg' -> 'GOT')
    s_low = s.lower()
    s_folded = _fold_ascii(s_low)
    for code, city_pl in AIRPORT_CITY_NAMES.items():
        if city_pl.lower() == s_low or _fold_ascii(city_pl.lower()) == s_folded:
            return code
        city_en = CITY_PL_TO_EN.get(city_pl)
        if city_en and (city_en.lower() == s_low or _fold_ascii(city_en.lower()) == s_folded):
            return code
    for code, c_info in CUSTOM_AIRPORTS.items():
        if (
            c_info["city_en"].lower() == s_low
            or c_info["city_pl"].lower() == s_low
            or _fold_ascii(c_info["city_pl"].lower()) == s_folded
        ):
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


def expand_with_metro_siblings(
    airports: list[str],
    excluded_airports: list[str] | set[str] | None = None,
) -> list[str]:
    """Return airports expanded with sibling airports from METRO_GROUPS,
    strictly skipping any airport listed in *excluded_airports*."""
    airports = normalize_iata_list(airports)
    excluded_set = (
        set(normalize_iata_list(list(excluded_airports)))
        if excluded_airports
        else set()
    )
    result: list[str] = [a for a in airports if a not in excluded_set]
    for code in list(result):
        for group_codes in METRO_GROUPS.values():
            if code in group_codes:
                for sibling in group_codes:
                    if sibling not in result and sibling not in excluded_set:
                        result.append(sibling)
    return result
