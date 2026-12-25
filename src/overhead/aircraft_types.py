"""Friendly names for common ICAO aircraft type codes and ADS-B categories."""

TYPES = {
    "A19N": "Airbus A319neo", "A20N": "Airbus A320neo", "A21N": "Airbus A321neo", "A318": "Airbus A318",
    "A319": "Airbus A319", "A320": "Airbus A320", "A321": "Airbus A321", "A332": "Airbus A330-200",
    "A333": "Airbus A330-300", "A339": "Airbus A330-900neo", "A343": "Airbus A340-300", "A346": "Airbus A340-600",
    "A359": "Airbus A350-900", "A35K": "Airbus A350-1000", "A388": "Airbus A380", "A306": "Airbus A300-600",
    "A400": "Airbus A400M Atlas", "BCS1": "Airbus A220-100", "BCS3": "Airbus A220-300",
    "B37M": "Boeing 737 MAX 7", "B38M": "Boeing 737 MAX 8", "B39M": "Boeing 737 MAX 9", "B3XM": "Boeing 737 MAX 10",
    "B712": "Boeing 717", "B733": "Boeing 737-300", "B734": "Boeing 737-400", "B735": "Boeing 737-500",
    "B736": "Boeing 737-600", "B737": "Boeing 737-700", "B738": "Boeing 737-800", "B739": "Boeing 737-900",
    "B744": "Boeing 747-400", "B748": "Boeing 747-8", "B752": "Boeing 757-200", "B753": "Boeing 757-300",
    "B762": "Boeing 767-200", "B763": "Boeing 767-300", "B764": "Boeing 767-400", "B772": "Boeing 777-200",
    "B77L": "Boeing 777-200LR", "B77W": "Boeing 777-300ER", "B773": "Boeing 777-300", "B788": "Boeing 787-8",
    "B789": "Boeing 787-9", "B78X": "Boeing 787-10", "MD11": "McDonnell Douglas MD-11",
    "E135": "Embraer ERJ-135", "E145": "Embraer ERJ-145", "E170": "Embraer 170", "E75L": "Embraer 175",
    "E75S": "Embraer 175", "E190": "Embraer 190", "E195": "Embraer 195", "E290": "Embraer E190-E2",
    "E295": "Embraer E195-E2", "E55P": "Embraer Phenom 300", "E50P": "Embraer Phenom 100",
    "CRJ2": "Bombardier CRJ-200", "CRJ7": "Bombardier CRJ-700", "CRJ9": "Bombardier CRJ-900",
    "CRJX": "Bombardier CRJ-1000", "DH8D": "De Havilland Dash 8-400", "AT72": "ATR 72", "AT76": "ATR 72-600",
    "AT45": "ATR 42-500", "SF34": "Saab 340", "E120": "Embraer Brasilia",
    "C172": "Cessna 172 Skyhawk", "C152": "Cessna 152", "C182": "Cessna 182 Skylane", "C208": "Cessna Caravan",
    "C25A": "Cessna Citation CJ2", "C25B": "Cessna Citation CJ3", "C56X": "Cessna Citation Excel",
    "C68A": "Cessna Citation Latitude", "C700": "Cessna Citation Longitude", "C750": "Cessna Citation X",
    "P28A": "Piper Cherokee", "PA28": "Piper Cherokee", "SR20": "Cirrus SR20", "SR22": "Cirrus SR22",
    "BE20": "Beechcraft King Air 200", "B350": "Beechcraft King Air 350", "BE36": "Beechcraft Bonanza",
    "PC12": "Pilatus PC-12", "PC24": "Pilatus PC-24", "TBM9": "Daher TBM 900", "DA40": "Diamond DA40",
    "DA42": "Diamond DA42", "GLF4": "Gulfstream IV", "GLF5": "Gulfstream V", "GLF6": "Gulfstream G650",
    "GLEX": "Bombardier Global Express", "GL7T": "Bombardier Global 7500", "CL35": "Bombardier Challenger 350",
    "CL60": "Bombardier Challenger 600", "LJ45": "Learjet 45", "F2TH": "Dassault Falcon 2000",
    "F900": "Dassault Falcon 900", "FA7X": "Dassault Falcon 7X", "H25B": "Hawker 800",
    "C130": "Lockheed C-130 Hercules", "C30J": "Lockheed C-130J Super Hercules", "C17": "Boeing C-17 Globemaster",
    "K35R": "Boeing KC-135 Stratotanker", "A139": "AgustaWestland AW139 helicopter", "EC35": "Airbus H135 helicopter",
    "EC45": "Airbus H145 helicopter", "R44": "Robinson R44 helicopter", "R22": "Robinson R22 helicopter",
    "B06": "Bell 206 helicopter", "B407": "Bell 407 helicopter", "H60": "Sikorsky Black Hawk helicopter",
    "S76": "Sikorsky S-76 helicopter", "AS50": "Airbus H125 helicopter", "BALL": "Balloon", "GLID": "Glider",
}

CATEGORIES = {
    "A1": "light aircraft", "A2": "small aircraft", "A3": "large aircraft", "A4": "large aircraft (757-size)",
    "A5": "heavy aircraft", "A6": "high-performance aircraft", "A7": "helicopter", "B1": "glider",
    "B2": "balloon or airship", "B4": "ultralight", "B6": "drone", "B7": "spacecraft",
    "C1": "emergency vehicle", "C2": "service vehicle",
}


def describe(type_code: str, category: str = "") -> str:
    """Best plain-English description available, or an empty string."""
    if type_code in TYPES:
        return TYPES[type_code]
    kind = CATEGORIES.get(category, "")
    if type_code and kind:
        return f"{type_code} ({kind})"
    return type_code or kind
