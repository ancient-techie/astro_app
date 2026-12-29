"""The sixteen Shodasavarga divisional charts (D1 - D60), Parashara's rules.

jyotichart draws whatever {graha: sign} it is handed, so every divisional
sign is derived from the D1 longitude alone - by quick_astro_engine's varga
rules (through astro_engine), using its default convention for each varga,
the BPHS one.

These rules used to be written out here, one per varga, by odd/even sign,
movable/fixed/dual or element, with Hora and Trimsamsa as their own tables.
Before they were removed the two were compared on 48,000 random longitudes
across all sixteen vargas and agreed on every one - including D2, which is
the classical Simha/Kataka Hora in both (JHora defaults to PVR's parivritti
Hora instead), and D60 counted from the sign itself. The engine offers the
other conventions too (vargas.rules.conventions_for), should the app ever
want a choice.

Signs are indices 0..11 from Mesha (Aries).
"""

import astro_engine

# Mesha .. Meena in order; matches app.SIGN_ORDER.
SIGN_ORDER = list(astro_engine.SIGN_ABBR)

# n -> English/Sanskrit name, in the Shodasavarga's own order.
VARGAS = {
    1: "Rasi",
    2: "Hora",
    3: "Drekkana",
    4: "Chaturthamsa",
    7: "Saptamsa",
    9: "Navamsa",
    10: "Dasamsa",
    12: "Dwadasamsa",
    16: "Shodasamsa",
    20: "Vimsamsa",
    24: "Chaturvimsamsa",
    27: "Bhamsa",
    30: "Trimsamsa",
    40: "Khavedamsa",
    45: "Akshavedamsa",
    60: "Shashtyamsa",
}

VARGA_NUMBERS = tuple(VARGAS)


def varga_name(n):
    return VARGAS[n]


def varga_index(abs_pos, n):
    """Sign index (0 = Mesha) of sidereal longitude `abs_pos` in the Dn chart."""
    if n not in VARGAS:
        raise ValueError(f"D{n} is not one of the sixteen vargas")
    return astro_engine.varga_sign_index(abs_pos, n)


def varga_sign(abs_pos, n):
    """Sign abbreviation ('Ari' .. 'Pis') of `abs_pos` in the Dn chart."""
    return SIGN_ORDER[varga_index(abs_pos, n)]


def varga_positions(longitudes, n):
    """{label: sign abbreviation} in the Dn chart for {label: longitude}."""
    return {label: varga_sign(lon, n) for label, lon in longitudes.items()}
