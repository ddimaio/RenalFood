#!/usr/bin/env python3
"""
renal_diet_calc.py - Approximate composition of home-made dog diets, checked
against chronic kidney disease (CKD) nutritional targets.

Run:  python renal_diet_calc.py        (standard library only: Tkinter)

What it covers (UC Davis "Nutritional Management of Chronic Renal Disease"):
  protein, phosphorus, calcium (and Ca:P), sodium, potassium, magnesium,
  water-soluble vitamins (B1, B2, B3, B6, B12, folate, C), vitamin A,
  acid-base load (PRAL index + added alkali), fat / energy density,
  calories vs. the dog's energy requirement, plus EPA+DHA (omega-3),
  phosphate binders (estimated binding) and calcium excess (Ca max, Ca:P).

Data sources / targets
  * Ingredient values: approximations of USDA FoodData Central, per 100 g,
    cooked weight where the name says so. None = unknown -> reported as
    "data incomplete" rather than silently counted as zero.
  * Renal ranges: ACVN Nutrition Notes (Cline, Today's Veterinary Practice,
    2016) - typical therapeutic renal diets for dogs, per 1000 kcal ME.
  * Minimums: AAFCO adult dog maintenance, per 1000 kcal ME.
  * Stage notes: IRIS serum phosphate targets.
  * PRAL: Remer & Manz (human) potential renal acid load - indicative only.

Optional "extended nutrients" check (off by default): essential amino
acids, linoleic acid and trace minerals (Fe, Cu, Mn, Zn, I, Se) against
AAFCO adult minimums (I, Se also maximums). Values can be filled from USDA
FoodData Central with fdc_fill.py.

Approximate tool - not veterinary advice. A home-made diet needs a
vet-approved vitamin/mineral supplement.
"""

import csv
import json
import io
import os
import re
try:
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog
    from tkinter import font as tkfont
    HAS_TK = True
except ImportError:          # engine still importable (e.g. Streamlit app)
    from types import SimpleNamespace as _NS
    HAS_TK = False
    tk = _NS(Tk=object, Toplevel=object, TclError=Exception)
    ttk = filedialog = simpledialog = tkfont = None
    messagebox = _NS(showwarning=lambda *a, **k: None,
                     showerror=lambda *a, **k: None,
                     showinfo=lambda *a, **k: None)

ENGINE_VERSION = "2026.11.30b"   # bump when the Streamlit app needs new code
APP_DIR = os.path.dirname(os.path.abspath(__file__))
# Optional writable data folder (the phone app sets RENALFOOD_DATA_DIR,
# because an Android app's own folder is read-only). Unset = files live next
# to this script and settings in the per-user folder, as before.
DATA_DIR = os.environ.get("RENALFOOD_DATA_DIR") or APP_DIR


def _data_file(name):
    """Path of a data file in DATA_DIR; on first use there, start from the
    copy shipped next to this script."""
    path = os.path.join(DATA_DIR, name)
    if DATA_DIR != APP_DIR and not os.path.exists(path):
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            src = os.path.join(APP_DIR, name)
            if os.path.exists(src):
                with open(src, "rb") as f_in, open(path, "wb") as f_out:
                    f_out.write(f_in.read())
        except OSError:
            pass
    return path


# The library = the shipped list (renal_ingredients.json next to this
# script, never written by the apps, so updates always come through) plus
# the user's own changes (renal_user_foods.json in DATA_DIR: added or edited
# foods and deleted names).
DB_PATH = os.path.join(APP_DIR, "renal_ingredients.json")
USER_DB_PATH = os.path.join(DATA_DIR, "renal_user_foods.json")
USER_DB_FORMAT = "renalfood-user-foods"

# --------------------------------------------------------------------------
# Nutrients (all values stored per 100 g of ingredient)
# --------------------------------------------------------------------------
NUTRIENTS = [
    ("kcal", "Energy", "kcal"),
    ("water", "Water", "g"),
    ("protein", "Protein", "g"),
    ("fat", "Fat", "g"),
    ("carb", "Carbohydrate (incl. fibre)", "g"),
    ("fibre", "Fibre", "g"),
    ("ca", "Calcium", "mg"),
    ("p", "Phosphorus", "mg"),
    ("na", "Sodium", "mg"),
    ("k", "Potassium", "mg"),
    ("mg", "Magnesium", "mg"),
    ("vit_a", "Vitamin A", "µg RAE"),
    ("b1", "Thiamine (B1)", "mg"),
    ("b2", "Riboflavin (B2)", "mg"),
    ("b3", "Niacin (B3)", "mg"),
    ("b6", "Vitamin B6", "mg"),
    ("b12", "Vitamin B12", "µg"),
    ("folate", "Folate", "µg"),
    ("b5", "Pantothenic acid (B5)", "mg"),
    ("choline", "Choline", "mg"),
    ("vit_d", "Vitamin D", "IU"),
    ("vit_e", "Vitamin E", "IU"),
    ("vit_c", "Vitamin C", "mg"),
    ("epa_dha", "EPA + DHA", "mg"),
    ("oxalate", "Oxalate", "mg"),
    ("base_meq", "Added alkali (e.g. bicarbonate)", "mEq"),
    ("p_bind", "Phosphate binding (est.)", "mg P"),
    # ---- extended nutrients (optional check, off by default)
    ("arg", "Arginine", "g"),
    ("his", "Histidine", "g"),
    ("ile", "Isoleucine", "g"),
    ("leu", "Leucine", "g"),
    ("lys", "Lysine", "g"),
    ("met", "Methionine", "g"),
    ("met_cys", "Methionine + cystine", "g"),
    ("phe", "Phenylalanine", "g"),
    ("phe_tyr", "Phenylalanine + tyrosine", "g"),
    ("thr", "Threonine", "g"),
    ("trp", "Tryptophan", "g"),
    ("val", "Valine", "g"),
    ("la", "Linoleic acid", "g"),
    ("fe", "Iron", "mg"),
    ("cu", "Copper", "mg"),
    ("mn", "Manganese", "mg"),
    ("zn", "Zinc", "mg"),
    ("i", "Iodine", "µg"),
    ("se", "Selenium", "µg"),
]
KEYS = [k for k, _, _ in NUTRIENTS]
# Extended nutrients: essential amino acids, linoleic acid, trace minerals.
# Stored like the others but only shown, scored and reported when the
# "extended nutrients" option is on.
EXT_KEYS = ["arg", "his", "ile", "leu", "lys", "met", "met_cys", "phe",
            "phe_tyr", "thr", "trp", "val", "la", "fe", "cu", "mn", "zn",
            "i", "se"]
BASE_KEYS = [k for k in KEYS if k not in EXT_KEYS]
# Core minerals a complete food must meet but labels often omit. For foods
# flagged 'assume_aafco' they are taken at the AAFCO minimum instead of
# unknown (unknown would switch off the shortfall check for the whole
# recipe). Ca and P are excluded: renal-critical, use real label values.
ASSUME_CORE = ("na", "k", "mg")
# ...and nutrients with NO AAFCO minimum are taken as 0 when undeclared: a
# complete food need not contain them (e.g. EPA+DHA - otherwise an
# undeclared value let the food stand in for the omega-3 dose)
ASSUME_ZERO = ("epa_dha",)


def visible_keys(extended=False):
    """Nutrient keys to show: all of them with the extended option on."""
    return KEYS if extended else BASE_KEYS
LABEL = {k: l for k, l, _ in NUTRIENTS}
UNIT = {k: u for k, _, u in NUTRIENTS}
# Keys that default to 0 (not "unknown") when absent from older files
OPTIONAL_ZERO = ("epa_dha", "base_meq", "p_bind")

# Renal-diet ranges for dogs, per 1000 kcal ME (ACVN Nutrition Notes, 2016)
RENAL = {
    "protein": (25, 55),     # g
    "p": (400, 1200),        # mg
    "na": (400, 1200),       # mg
    "k": (800, 2100),        # mg
    # EPA+DHA: 32 = lowest level in commercial renal diets (ACVN table, whose
    # 1200 top is just the highest diet, not a limit) - only a fallback when
    # body weight is unknown; with a body weight the floor is the therapeutic
    # dose below (omega3_floor). Upper bound = NRC 2006 safe upper limit for
    # dogs, 280 mg/100 kcal
    "epa_dha": (32, 2800),   # mg
}
# Therapeutic EPA+DHA dose for dogs with CKD, mg per kg^0.75 per day
# (Bauer JE, JAVMA 2011;239:1441-51, Table 1; quoted in ACVN Nutrition
# Notes, 2016). The upper bound above is the NRC 2006 safe upper limit,
# 370 mg/kg^0.75 (Bauer 2011) = ~2800 mg/1000 kcal. Turned into a
# per-1000 kcal floor from body weight and the daily energy target.
OMEGA3_DOSE_MG_PER_KG075 = 140
# AAFCO adult maintenance minimums, per 1000 kcal ME
AAFCO = {
    "protein": 45, "fat": 13.8, "ca": 1250, "p": 1000, "k": 1500, "na": 200,
    "mg": 150, "vit_a": 375,  # 1250 IU retinol = 375 µg
    "b1": 0.56, "b2": 1.3, "b3": 3.4, "b6": 0.38, "b12": 7, "folate": 54,
    "b5": 3.0, "choline": 340, "vit_d": 125, "vit_e": 12.5,
}
WATER_SOLUBLE = ["b1", "b2", "b3", "b5", "b6", "b12", "folate"]
# AAFCO adult maximum, per 1000 kcal ME (Ca 2.5% DM); Ca:P max 2:1
# AAFCO adult maintenance minimums for the extended nutrients, per 1000 kcal
# ME (AAFCO Dog Food Nutrient Profiles). Iodine and selenium in µg.
AAFCO_EXT = {
    "arg": 1.28, "his": 0.48, "ile": 0.95, "leu": 1.70, "lys": 1.58,
    "met": 0.83, "met_cys": 1.63, "phe": 1.13, "phe_tyr": 1.85, "thr": 1.20,
    "trp": 0.40, "val": 1.23, "la": 2.8,
    "fe": 10, "cu": 1.83, "mn": 1.25, "zn": 20, "i": 250, "se": 80,
}
AAFCO.update(AAFCO_EXT)
# With the extended check on: penalty per unit share of calories coming from
# ingredients without extended data (app default, not a published target).
EXT_GAP_WEIGHT = 4.0
AAFCO_MAX = {"ca": 6250, "vit_d": 750, "i": 2750, "se": 500}
# Nutrients added in a later version: filled in for built-in foods already
# saved in an older library file
NEW_KEYS = ("b5", "choline", "vit_d", "vit_e")
# Phosphate binders: relative phosphate-binding coefficients vs calcium
# carbonate (Daugirdas/Chertow, human in-vivo data) x ~39 mg P bound per g
# CaCO3 (commonly cited human estimate). Binding in dogs is not established -
# these only give an order of magnitude. Dose binders only as prescribed.
P_BIND_PER_G_CACO3 = 39

STAGES = {
    "Stage 1 – non-proteinuric": (
        False, "No renal diet needed yet; recipe is checked against AAFCO "
        "maintenance minimums. IRIS serum phosphate target 0.9–1.5 mmol/L "
        "(2.7–4.6 mg/dL)."),
    "Stage 1 – proteinuric": (
        True, "Protein-restricted renal diet recommended because of "
        "proteinuria. Serum phosphate target 0.9–1.5 mmol/L."),
    "Stage 2": (
        True, "Start phosphorus restriction (early-renal diets sit in the "
        "upper part of the ranges). Serum phosphate target 0.9–1.5 mmol/L "
        "(<4.6 mg/dL)."),
    "Stage 3": (
        True, "Full renal diet; phosphorus typically towards the lower end. "
        "Serum phosphate target <1.6 mmol/L (5.0 mg/dL); a phosphate binder "
        "may be needed."),
    "Stage 4": (
        True, "Full renal diet, lowest phosphorus; most dogs need a phosphate "
        "binder. Serum phosphate target <1.9 mmol/L (6.0 mg/dL). Priority is "
        "keeping her eating - never force-feed."),
}


# --------------------------------------------------------------------------
# Built-in ingredients (per 100 g; approx. USDA FDC)
# --------------------------------------------------------------------------
def _ing(name, category, zero=False, note="", **kw):
    vals = {k: (0.0 if zero else None) for k in KEYS}
    if not zero:
        for k in OPTIONAL_ZERO:
            vals[k] = 0.0
    vals.update(kw)
    return {"name": name, "category": category, "note": note,
            "per100g": vals}


def _supp(name, note="", **kw):
    return _ing(name, "supplement", zero=True, note=note, **kw)


def _binder(name, rpbc, note="", **kw):
    kw["p_bind"] = rpbc * P_BIND_PER_G_CACO3 * 100   # mg P per 100 g
    return _ing(name, "binder", zero=True,
                note=(note + " Binding is a human-derived estimate; give only "
                      "as prescribed by your vet, mixed into meals."),
                **kw)


BUILTIN = [
    # --- protein sources
    _ing("Tofu, firm (calcium-set)", "food",
         note="Calcium varies hugely with coagulant - check label.",
         kcal=144, water=70.8, protein=17.3, fat=8.7, carb=2.8, fibre=2.3,
         ca=683, p=190, na=14, k=237, mg=58, vit_a=0, b1=0.16, b2=0.10,
         b3=0.38, b6=0.09, b12=0, folate=29, vit_c=0.2),
    _ing("Tofu, silken", "food",
         kcal=55, water=87.3, protein=4.8, fat=2.7, carb=2.9, fibre=0.1,
         ca=31, p=62, na=5, k=180, mg=27, vit_a=0, b1=0.10, b2=0.04,
         b3=0.30, b6=0.01, b12=0, folate=44, vit_c=0),
    _ing("Egg white, raw", "food",
         kcal=52, water=87.6, protein=10.9, fat=0.2, carb=0.7, fibre=0,
         ca=7, p=15, na=166, k=163, mg=11, vit_a=0, b1=0.004, b2=0.44,
         b3=0.11, b6=0.005, b12=0.09, folate=4, vit_c=0),
    _ing("Egg, whole, raw", "food",
         kcal=143, water=76.2, protein=12.6, fat=9.5, carb=0.7, fibre=0,
         ca=56, p=198, na=142, k=138, mg=12, vit_a=160, b1=0.04, b2=0.46,
         b3=0.08, b6=0.17, b12=0.89, folate=47, vit_c=0, epa_dha=37),
    _ing("Egg, whole, hard-boiled", "food",
         kcal=155, water=74.6, protein=12.6, fat=10.6, carb=1.1, fibre=0,
         ca=50, p=172, na=124, k=126, mg=10, vit_a=149, b1=0.07, b2=0.51,
         b3=0.06, b6=0.12, b12=1.1, folate=44, vit_c=0, epa_dha=37),
    _ing("Egg yolk, raw", "food",
         kcal=322, water=52.3, protein=15.9, fat=26.5, carb=3.6, fibre=0,
         ca=129, p=390, na=48, k=109, mg=5, vit_a=381, b1=0.18, b2=0.53,
         b3=0.02, b6=0.35, b12=1.95, folate=146, vit_c=0, epa_dha=114),
    _ing("Lentils, boiled", "food",
         kcal=116, water=69.6, protein=9.0, fat=0.4, carb=20.1, fibre=7.9,
         ca=19, p=180, na=2, k=369, mg=36, vit_a=0, b1=0.17, b2=0.07,
         b3=1.06, b6=0.18, b12=0, folate=181, vit_c=1.5),
    _ing("Chickpeas, boiled", "food",
         kcal=164, water=60.2, protein=8.9, fat=2.6, carb=27.4, fibre=7.6,
         ca=49, p=168, na=7, k=291, mg=48, vit_a=1, b1=0.12, b2=0.06,
         b3=0.53, b6=0.14, b12=0, folate=172, vit_c=1.3),
    # --- starches
    _ing("Rice, white, boiled (unenriched)", "food",
         kcal=130, water=68.4, protein=2.7, fat=0.3, carb=28.2, fibre=0.4,
         ca=10, p=43, na=1, k=35, mg=12, vit_a=0, b1=0.02, b2=0.01,
         b3=0.4, b6=0.09, b12=0, folate=3, vit_c=0),
    _ing("Rice, brown, boiled", "food",
         kcal=123, water=70.3, protein=2.7, fat=1.0, carb=25.6, fibre=1.6,
         ca=3, p=103, na=4, k=86, mg=39, vit_a=0, b1=0.18, b2=0.07,
         b3=2.6, b6=0.12, b12=0, folate=9, vit_c=0),
    _ing("Pasta, boiled (unenriched)", "food",
         kcal=158, water=62.1, protein=5.8, fat=0.9, carb=30.9, fibre=1.8,
         ca=7, p=58, na=1, k=44, mg=18, vit_a=0, b1=0.02, b2=0.02,
         b3=0.4, b6=0.05, b12=0, folate=7, vit_c=0),
    _ing("Oats, rolled, dry", "food",
         kcal=379, water=10.8, protein=13.2, fat=6.5, carb=67.7, fibre=10.1,
         ca=52, p=410, na=6, k=362, mg=138, vit_a=0, b1=0.46, b2=0.16,
         b3=1.1, b6=0.1, b12=0, folate=32, vit_c=0),
    _ing("Potato, boiled, no skin", "food",
         kcal=86, water=77.5, protein=1.7, fat=0.1, carb=20.0, fibre=2.0,
         ca=8, p=40, na=5, k=328, mg=20, vit_a=0, b1=0.10, b2=0.02,
         b3=1.3, b6=0.27, b12=0, folate=10, vit_c=7.4),
    _ing("Sweet potato, boiled, no skin", "food",
         kcal=76, water=80.1, protein=1.4, fat=0.1, carb=17.7, fibre=2.5,
         ca=27, p=32, na=27, k=230, mg=18, vit_a=787, b1=0.06, b2=0.05,
         b3=0.54, b6=0.17, b12=0, folate=6, vit_c=12.8),
    # --- vegetables
    _ing("Carrot, boiled", "food",
         kcal=35, water=90.2, protein=0.8, fat=0.2, carb=8.2, fibre=3.0,
         ca=30, p=30, na=58, k=235, mg=10, vit_a=852, b1=0.07, b2=0.04,
         b3=0.65, b6=0.15, b12=0, folate=14, vit_c=3.6),
    _ing("Green beans, boiled", "food",
         kcal=35, water=89.2, protein=1.9, fat=0.3, carb=7.9, fibre=3.2,
         ca=44, p=29, na=1, k=146, mg=18, vit_a=35, b1=0.07, b2=0.10,
         b3=0.61, b6=0.06, b12=0, folate=33, vit_c=9.7),
    _ing("Broccoli, boiled", "food",
         kcal=35, water=89.3, protein=2.4, fat=0.4, carb=7.2, fibre=3.3,
         ca=40, p=67, na=41, k=293, mg=21, vit_a=77, b1=0.06, b2=0.12,
         b3=0.55, b6=0.20, b12=0, folate=108, vit_c=64.9),
    _ing("Courgette, boiled", "food",
         kcal=15, water=94.8, protein=1.1, fat=0.4, carb=2.7, fibre=1.0,
         ca=18, p=37, na=3, k=264, mg=19, b6=0.08, b12=0, folate=17,
         vit_c=12.9),
    _ing("Pumpkin, boiled", "food",
         kcal=20, water=93.7, protein=0.7, fat=0.1, carb=4.9, fibre=1.1,
         ca=15, p=30, na=1, k=230, mg=9, vit_a=288, b1=0.03, b2=0.08,
         b3=0.41, b6=0.04, b12=0, folate=9, vit_c=4.7),
    _ing("Peas, green, boiled", "food",
         kcal=84, water=77.9, protein=5.4, fat=0.2, carb=15.6, fibre=5.5,
         ca=27, p=117, na=3, k=271, mg=39, vit_a=40, b1=0.26, b2=0.15,
         b3=2.0, b6=0.22, b12=0, folate=63, vit_c=14.2),
    _ing("Spinach, boiled", "food", note="High oxalate and potassium.",
         kcal=23, water=91.2, protein=3.0, fat=0.3, carb=3.8, fibre=2.4,
         ca=136, p=56, na=70, k=466, mg=87, vit_a=524, b1=0.10, b2=0.24,
         b3=0.49, b6=0.24, b12=0, folate=146, vit_c=9.8),
    _ing("Cabbage, boiled", "food",
         kcal=23, water=92.6, protein=1.3, fat=0.1, carb=5.5, fibre=1.9,
         ca=48, p=33, na=8, k=196, mg=15, vit_a=4, b1=0.06, b2=0.04,
         b3=0.25, b6=0.11, b12=0, folate=30, vit_c=37.5),
    # --- fruit
    _ing("Apple, peeled, raw", "food",
         kcal=48, water=86.7, protein=0.3, fat=0.1, carb=12.8, fibre=1.3,
         ca=5, p=11, na=0, k=90, mg=4, vit_a=2, b1=0.02, b2=0.03,
         b3=0.09, b6=0.04, b12=0, folate=0, vit_c=4.0),
    _ing("Banana", "food",
         kcal=89, water=74.9, protein=1.1, fat=0.3, carb=22.8, fibre=2.6,
         ca=5, p=22, na=1, k=358, mg=27, vit_a=3, b1=0.03, b2=0.07,
         b3=0.67, b6=0.37, b12=0, folate=20, vit_c=8.7),
    # --- fats / oils
    _ing("Sunflower oil", "food", kcal=884, water=0, protein=0, fat=100,
         carb=0, fibre=0, ca=0, p=0, na=0, k=0, mg=0, vit_a=0, b1=0, b2=0,
         b3=0, b6=0, b12=0, folate=0, vit_c=0),
    _ing("Olive oil", "food", kcal=884, water=0, protein=0, fat=100,
         carb=0, fibre=0, ca=0, p=0, na=0, k=0, mg=0, vit_a=0, b1=0, b2=0,
         b3=0, b6=0, b12=0, folate=0, vit_c=0),
    _ing("Fish oil (salmon)", "supplement",
         note="EPA+DHA varies by product - edit to match label.",
         kcal=902, water=0, protein=0, fat=100, carb=0, fibre=0, ca=0, p=0,
         na=0, k=0, mg=0, vit_a=0, b1=0, b2=0, b3=0, b6=0, b12=0,
         folate=0, vit_c=0, epa_dha=31200),
    _ing("Algal oil (vegan omega-3)", "supplement",
         note="EPA+DHA varies by product - edit to match label.",
         kcal=900, water=0, protein=0, fat=100, carb=0, fibre=0, ca=0, p=0,
         na=0, k=0, mg=0, vit_a=0, b1=0, b2=0, b3=0, b6=0, b12=0,
         folate=0, vit_c=0, epa_dha=40000),
    # --- mineral supplements / alkalinisers
    _supp("Calcium carbonate", note="Phosphorus-free calcium; mild alkali.",
          ca=40000),
    _supp("Calcium citrate (tetrahydrate)", ca=21100),
    _supp("Eggshell powder", note="Approximate.", ca=38000, p=100),
    _supp("Potassium citrate (monohydrate)", note="Potassium + alkaliniser.",
          k=36100),
    _supp("Potassium gluconate", k=16700),
    _supp("Sodium bicarbonate", note="Alkaliniser; adds sodium.",
          na=27400, base_meq=1190),
    _supp("Salt (sodium chloride)", na=39300),
    # --- phosphate binders (vet-prescribed; amounts are locked in the
    #     optimiser and never suggested)
    _binder("Calcium carbonate (as phosphate binder)", 1.0,
            note="Adds calcium (40%).", ca=40000),
    _binder("Calcium acetate (as phosphate binder)", 1.0,
            note="Adds calcium (25%).", ca=25300),
    _binder("Aluminium hydroxide (as phosphate binder)", 1.5,
            note="No calcium; long-term use can cause aluminium toxicity."),
]


# B5 (mg), choline (mg), vitamin D (IU; µg x 40), vitamin E (IU; mg
# alpha-tocopherol x 1.49), per 100 g - approximate USDA values. None =
# unknown. Supplements/binders are 0 for all four unless edited.
EXTRA_VITS = {
    "Tofu, firm (calcium-set)": (0.13, 28.8, 0, 0.01),
    "Tofu, silken": (None, None, 0, None),
    "Egg white, raw": (0.19, 1.1, 0, 0),
    "Egg, whole, raw": (1.53, 294, 82, 1.56),
    "Egg, whole, hard-boiled": (1.40, 294, 87, 1.53),
    "Egg yolk, raw": (2.99, 820, 218, 3.84),
    "Lentils, boiled": (0.64, 32.7, 0, 0.16),
    "Chickpeas, boiled": (0.29, 42.8, 0, 0.52),
    "Rice, white, boiled (unenriched)": (0.39, 2.1, 0, 0.06),
    "Rice, brown, boiled": (0.38, 9.2, 0, 0.04),
    "Pasta, boiled (unenriched)": (0.11, 6.4, 0, 0.09),
    "Oats, rolled, dry": (1.12, 40.4, 0, 0.63),
    "Potato, boiled, no skin": (0.51, 13.2, 0, 0.01),
    "Sweet potato, boiled, no skin": (0.53, 11.4, 0, 1.40),
    "Carrot, boiled": (0.23, 8.8, 0, 1.53),
    "Green beans, boiled": (0.07, 16.9, 0, 0.69),
    "Broccoli, boiled": (0.62, 40.1, 0, 2.16),
    "Courgette, boiled": (None, None, 0, 0.18),
    "Pumpkin, boiled": (0.20, 6.2, 0, 1.19),
    "Peas, green, boiled": (0.15, 27.5, 0, 0.21),
    "Spinach, boiled": (0.15, 24.8, 0, 3.10),
    "Cabbage, boiled": (None, None, 0, 0.18),
    "Apple, peeled, raw": (0.06, 3.4, 0, 0.07),
    "Banana": (0.33, 9.8, 0, 0.15),
    "Sunflower oil": (0, 0, 0, 61.2),
    "Olive oil": (0, 0, 0, 21.4),
    "Fish oil (salmon)": (0, 0, None, None),
    "Algal oil (vegan omega-3)": (0, 0, None, None),
}
for _item in BUILTIN:
    if _item["name"] in EXTRA_VITS:
        _item["per100g"].update(zip(NEW_KEYS, EXTRA_VITS[_item["name"]]))


# --------------------------------------------------------------------------
# Database & calculations
# --------------------------------------------------------------------------
# Oxalate (mg/100 g) and label doses for library foods, used to fill
# older library files that lack them (values from oxalate_fill.py /
# product labels). Only empty values are filled.
OXALATE_DEFAULTS = {
    'Algal oil (vegan omega-3)': 0,
    'Aluminium hydroxide (as phosphate binder)': 0,
    'Apple, peeled, raw': 1.4,
    'Asparagus, boiled': 5.6,
    'Banana': 5.1,
    'Beetroot, boiled': 56.5,
    'Broccoli, boiled': 6.7,
    'Buckwheat, boiled': 123.5,
    'Butter (lima) beans, boiled': 10.6,
    'Butternut squash, boiled': 4,
    'Cabbage, boiled': 3.8,
    'Calcium acetate (as phosphate binder)': 0,
    'Calcium carbonate': 0,
    'Calcium carbonate (as phosphate binder)': 0,
    'Calcium citrate (tetrahydrate)': 0,
    'Carrot, boiled': 11.5,
    'Cauldron Authentic Tofu (organic, 396 g)': 8,
    'Cauliflower, boiled': 3.3,
    'Celery, raw': 25,
    'Chia seeds, dry': 469.2,
    'Chickpeas, boiled': 10.5,
    'Chinese leaf cabbage, boiled': 3.8,
    'Coconut oil': 0,
    'Corn oil': 0,
    'Cottage cheese': 0,
    'Courgette, boiled': 4,
    'Couscous, boiled': 16.6,
    'Crown Prince squash, boiled': 4,
    'Cucumber, peeled, raw': 4.2,
    'Dafy V-Integra Adult Dog homemade diet balancer': 0,
    'Dafy V-Integra Renal homemade diet balancer': 0,
    'Dafy V-Integra Renal Met homemade diet balancer': 0,
    'Daikon (white radish), boiled': 1,
    'Edamame, boiled': 29.3,
    'Egg white, cooked (boiled/poached, no fat)': 0,
    'Egg white, raw': 0,
    'Egg yolk, raw': 0,
    'Egg, whole, hard-boiled': 0,
    'Egg, whole, raw': 0,
    'Eggshell powder': 0,
    'Engevita organic yeast flakes (purple)': 0,
    'Engevita yeast flakes + B12 (blue)': 0,
    'Engevita yeast flakes protein & fibre (pink)': 0,
    'Engevita yeast flakes vitamin D & B12 (green)': 0,
    'Fish oil (salmon)': 0,
    'Grapeseed oil': 0,
    'Green beans, boiled': 24.2,
    'Haricot beans, boiled': 55.8,
    'Hemp seed oil': 0,
    'Just Be Kind vegan supplement': 0,
    'Kabocha squash, boiled': 4,
    'Lentils, boiled': 8.3,
    'Linseed (flaxseed) oil': 0,
    'Millet, boiled': 36.8,
    'Mushrooms, chestnut (crimini), raw weight': 1.3,
    'Mushrooms, oyster, raw weight': 1.3,
    'Mushrooms, portobello, grilled': 1.3,
    'Mushrooms, shiitake, cooked': 1.3,
    'Mushrooms, white (button), boiled': 1.3,
    'Natural yoghurt (~3% fat)': 2.4,
    'Oats, rolled, dry': 32.7,
    'Okra, boiled': 100,
    'Olive oil': 0,
    'Pak choi (bok choy), steamed': 3.2,
    'Parsnip, boiled': 19.2,
    'Pasta, boiled (unenriched)': 18.8,
    'Peanut butter, no added salt or sugar': 124.1,
    'Pearl barley, boiled': 10.7,
    'Peas, green, boiled': 2.5,
    'Perilla oil': 0,
    'Polenta (cornmeal), boiled': 2,
    'Potassium citrate (monohydrate)': 0,
    'Potassium gluconate': 0,
    'Potato, boiled, no skin': 23.1,
    'Pumpkin, boiled': 5.8,
    'Quinoa, boiled': 61.1,
    'Rapeseed oil': 0,
    'Rice bran oil': 0,
    'Rice, brown, boiled': 5.6,
    'Rice, white, boiled (unenriched)': 1.1,
    'Rice, white, raw (dry, unenriched)': 3.1,
    'Ricotta': 0,
    'Safflower oil (high linoleic)': 0,
    'Salt (sodium chloride)': 0,
    'Sesame oil': 0,
    'Sodium bicarbonate': 0,
    'Soy milk, unsweetened': 3.7,
    'Soya beans, boiled': 45.3,
    'Soybean oil': 0,
    'Spinach, boiled': 566.7,
    'Split peas, boiled': 4.1,
    'Squash, summer (button), boiled': 4,
    'Sunflower oil': 0,
    'Swede, boiled': 4.7,
    'Sweet potato, boiled, no skin': 126.4,
    'Swiss chard (silverbeet), boiled': 334.9,
    'Tapioca, boiled': 5,
    'ThorneVet B ComplexVET soft chew (2 g)': 0,
    'Tofu, firm (calcium-set)': 8,
    'Tofu, silken': 8,
    'Turnip, boiled': 2.6,
    'Walnut oil': 0,
}
MAX_DOSE_DEFAULTS = {
    'Bonza vegan kibble': '30',
    'Omni plant-based senior dry dog food': '30',
    'Dafy V-Integra Adult Dog homemade diet balancer': '10:7',
    'ThorneVet B ComplexVET soft chew (2 g)': '0.176/kg',
    'Dafy V-Integra Renal homemade diet balancer': '5:4, 10:8, 15:10, 25:15, 40:20, 60:28',
    'Dafy V-Integra Renal Met homemade diet balancer':
        '5:4, 10:8, 15:10, 25:15, 40:20, 60:28',
}


def _read_items(path):
    with open(path, encoding="utf-8") as f:
        return [it for it in json.load(f)
                if isinstance(it, dict) and it.get("name")]


def _finish_db(db, deleted=()):
    """Built-ins and default values added in later versions."""
    for item in BUILTIN:          # add any built-ins not already present
        if item["name"] in deleted:
            continue
        if item["name"] in db:    # fill nutrients added in later versions
            cur = db[item["name"]]["per100g"]
            for k in NEW_KEYS:
                if cur.get(k) is None and item["per100g"].get(k) is not None:
                    cur[k] = float(item["per100g"][k])
        db.setdefault(item["name"], normalise(item))
    for n, it in db.items():          # fill values added in later versions
        if it["per100g"].get("oxalate") is None and n in OXALATE_DEFAULTS:
            it["per100g"]["oxalate"] = float(OXALATE_DEFAULTS[n])
        if not it.get("max_dose") and n in MAX_DOSE_DEFAULTS:
            it["max_dose"] = MAX_DOSE_DEFAULTS[n]
    return db


def shipped_db():
    """The library as shipped with this version (no user changes)."""
    db = {}
    try:
        for item in _read_items(DB_PATH):
            db[str(item["name"]).strip()] = normalise(item)
    except (OSError, ValueError, KeyError) as e:
        messagebox.showwarning("Database", f"Could not read database:\n{e}")
    return _finish_db(db)


def _load_user_foods():
    """(foods {name: item}, deleted names) from the user's file; None if
    there is no file yet."""
    try:
        with open(USER_DB_PATH, encoding="utf-8") as f:
            d = json.load(f)
    except OSError:
        return None
    except ValueError:
        return {}, set()
    foods = {}
    for it in d.get("foods", []) if isinstance(d, dict) else []:
        try:
            it = normalise(it)
            foods[current_name(it["name"])] = dict(it, name=current_name(
                it["name"]))
        except (KeyError, TypeError, ValueError):
            pass
    deleted = {current_name(n) for n in (d.get("deleted", [])
                                         if isinstance(d, dict) else [])}
    return foods, deleted


def _legacy_user_foods(base):
    """First run of this version: the user's changes from an older full
    copy of the library (the phone's private copy). Foods not in the
    shipped library are kept as the user's (an old copy's values for
    shipped foods are older, so this version's are used); shipped foods
    missing from the copy count as deleted only if they had been offered
    before (prefs)."""
    foods, deleted = {}, set()
    paths = []
    if DATA_DIR != APP_DIR:
        paths.append(os.path.join(DATA_DIR, "renal_ingredients.json"))
    for path in paths:
        try:
            items = _read_items(path)
        except (OSError, ValueError):
            continue
        names = set()
        for it in items:
            try:
                it = normalise(it)
            except (KeyError, TypeError, ValueError):
                continue
            n = current_name(it["name"])
            it["name"] = n
            names.add(n)
            if n not in base:         # the user's own foods; shipped foods
                foods[n] = it         # take this version's (newer) values
        seen = {current_name(x) for x in load_prefs().get(SHIPPED_SEEN, [])}
        deleted |= {n for n in base if n in seen and n not in names}
    return foods, deleted


def _food_key(item):
    return None if item is None else json.dumps(item, sort_keys=True,
                                                ensure_ascii=False)


def load_db():
    """Shipped library + the user's own foods and deletions."""
    base = shipped_db()
    user = _load_user_foods()
    first = user is None
    if first:
        user = _legacy_user_foods(base)
    foods, deleted = user
    if first:            # saved meals / biscuits kept in an older library
        for n, it in base.items():       # file next to the app: keep them
            if it["category"] in COMPOSITE_CATS and n not in foods:
                foods[n] = it            # as the user's own, so they
                                         # survive a library update
    db = {n: it for n, it in base.items() if n not in deleted}
    db.update(foods)
    db = _finish_db(db, deleted)
    if first and (foods or deleted):
        save_db(db)
    return db


SHIPPED_SEEN = "shipped_foods_seen"


def normalise(item):
    vals = item.get("per100g", {})
    out = {"name": str(item["name"]).strip(),
           "category": item.get("category", "food"),
           "note": item.get("note", ""),
           "per100g": {k: (0.0 if (k in OPTIONAL_ZERO and k not in vals)
                             else None if vals.get(k) is None
                             else float(vals[k])) for k in KEYS}}
    if truthy(item.get("assume_aafco")):
        out["assume_aafco"] = True
    if item.get("role") in ROLES:       # optional override of the heuristic
        out["role"] = item["role"]
    md = item.get("max_dose")
    if md is not None and md == md and str(md).strip():
        out["max_dose"] = str(md).strip()
    ad = item.get("adds")
    if ad is not None and ad == ad and str(ad).strip():
        out["adds"] = str(ad).strip()
    ps = item.get("phosphate_salts")
    if ps is not None and ps == ps:
        out["phosphate_salts"] = ps
    try:
        if item.get("piece_g") and float(item["piece_g"]) > 0:
            out["piece_g"] = round(float(item["piece_g"]), 2)
    except (TypeError, ValueError):
        pass
    return out


def truthy(v):
    """Flag values from JSON, CSV or a table cell ('1', 'yes', True...)."""
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "y", "x")
    return bool(v) and v == v           # NaN from pandas counts as False


def assumed_value(item, k):
    """For a complete commercial food flagged 'assume_aafco': the AAFCO
    adult minimum for extended nutrient k, per 100 g of the food (AAFCO is
    per 1000 kcal). None if not applicable or the energy is unknown."""
    if item.get("assume_aafco") and k in ASSUME_ZERO:
        return 0.0
    if not item.get("assume_aafco") or (k not in EXT_KEYS and
                                         k not in ASSUME_CORE):
        return None
    kcal = item["per100g"].get("kcal")
    if not kcal:
        return None
    return AAFCO[k] * kcal / 1000.0


def value(item, k):
    """Per-100 g value used in calculations: the stored value, else the
    AAFCO assumption for flagged complete foods, else None (unknown)."""
    v = item["per100g"][k]
    return assumed_value(item, k) if v is None else v


def assumed_in(recipe, db):
    """{nutrient: [ingredient names]} whose value is an AAFCO assumption."""
    keys = list(EXT_KEYS) + list(ASSUME_CORE) + list(ASSUME_ZERO)
    out = {k: [] for k in keys}
    for name, grams in recipe:
        item = db.get(name)
        if item is None or grams <= 0:
            continue
        for k in keys:
            if item["per100g"][k] is None and \
                    assumed_value(item, k) is not None:
                out[k].append(name)
    return out


REF_PATH = _data_file("renal_references.json")


# Built-in reference diets, written to renal_references.json when that
# file is missing (e.g. only the program was copied).
DEFAULT_REFERENCES = json.loads(r"""[
 {
  "name": "Advance Veterinary Diets Renal (dog, dry)",
  "source": "https://www.advance-affinity.com/en/dog/food-dog/veterinary-diets-renal-1000479.html",
  "note": "Manufacturer label, per 100 g as fed: protein 16.5%, fat 17.5%, fibre 3.5%, ash 4.5%, Ca 0.65%, P 0.3%, K 0.7%, Na 0.25%, omega-3 0.7%, omega-6 2.9%. Moisture and energy not declared: energy estimated (modified Atwater, 8% moisture assumed) = 382 kcal/100 g, so per-1000 kcal values are approximate. Omega-6 used as linoleic acid. Omega-3 0.7% is total (fish oil + plant), EPA+DHA not declared. Vitamins and trace minerals are ADDED amounts per kg (ingredients add more): vit A 27,000 IU, D3 600 IU, E 600 mg, Fe 86 mg, Cu 8.8 mg, Mn 40 mg, Zn 148 mg, I 1.4 mg, Se 0.1 mg. Retailer listings (e.g. zooplus) show an older label (protein 14.5%, Ca 0.8%, K 0.6%, D3 1800 IU). Crude fibre shown as a minimum (total dietary fibre is higher). Provisional until the manufacturer confirms the current UK formula.",
  "per100g": {
   "kcal": 382,
   "water": 8,
   "protein": 16.5,
   "fat": 17.5,
   "fibre": 3.5,
   "ca": 650,
   "p": 300,
   "na": 250,
   "k": 700,
   "vit_a": 810,
   "vit_d": 60,
   "vit_e": 60,
   "la": 2.9,
   "fe": 8.6,
   "cu": 0.88,
   "mn": 4.0,
   "zn": 14.8,
   "i": 140,
   "se": 10
  },
  "added_only": [
   "vit_a",
   "vit_d",
   "vit_e",
   "fe",
   "cu",
   "mn",
   "zn",
   "i",
   "se",
   "fibre"
  ]
 },
 {
  "name": "Hill's Prescription Diet k/d (dog, dry)",
  "source": "https://www.hillspet.co.uk/dog-food/prescription-diet-kd-kidney-care-dry",
  "note": "Hill's UK average analysis, as fed: 4,021 kcal/kg; moisture 8%, protein 13.9%, fat 20.5%, NFE 51.2%, crude fibre 1.5% (+ soluble 1.6%), ash 4.4%, Ca 0.63%, P 0.27%, K 0.68%, Na 0.16%, Mg 0.102%, EPA 0.315% + DHA 0.229%, omega-6 3.65% (used as linoleic acid), taurine 0.12%. Vitamins are average totals (A 8,759 IU, D 734 IU, E 584 IU per kg; B vitamins). Trace minerals are listed as additives (minimums). Crude fibre shown as a minimum.",
  "per100g": {
   "kcal": 402.1,
   "water": 8,
   "protein": 13.9,
   "fat": 20.5,
   "carb": 52.7,
   "fibre": 1.5,
   "ca": 630,
   "p": 270,
   "na": 160,
   "k": 680,
   "mg": 102,
   "vit_a": 262.8,
   "vit_d": 73.4,
   "vit_e": 58.4,
   "vit_c": 9.3,
   "b1": 7.6,
   "b2": 0.66,
   "b3": 3.5,
   "b5": 2.97,
   "b6": 0.32,
   "folate": 117,
   "b12": 12,
   "epa_dha": 544,
   "la": 3.65,
   "fe": 9.01,
   "zn": 15.8,
   "mn": 0.93,
   "cu": 0.89,
   "i": 220,
   "se": 20,
   "ash": 4.4
  },
  "added_only": [
   "fibre",
   "fe",
   "zn",
   "mn",
   "cu",
   "i",
   "se"
  ]
 },
 {
  "name": "Purina Pro Plan Veterinary Diets NF Renal Function (dog, dry)",
  "source": "https://www.purina.co.uk/dog/dog-food/product-proplan-veterinary-diets-renal-function-dry",
  "note": "Purina UK label, as fed: 390 kcal/100 g; protein 13.0%, fat 14.5%, ash 4.5%, crude fibre 2.0%, Ca 0.8%, P 0.4%, Na 0.2%, K 0.8%, omega-6 2.5% (used as linoleic acid), omega-3 0.4%, EPA+DHA 0.22%. Additives per kg (minimums): vit A 31,000 IU, D3 1,000 IU, E 350 IU, Fe 200, I 3.1, Cu 21, Mn 74, Zn 185, Se 0.22 mg. Moisture and Mg not stated.",
  "per100g": {
   "kcal": 390,
   "protein": 13.0,
   "fat": 14.5,
   "fibre": 2.0,
   "ca": 800,
   "p": 400,
   "na": 200,
   "k": 800,
   "la": 2.5,
   "epa_dha": 220,
   "vit_a": 930,
   "vit_d": 100,
   "vit_e": 35,
   "fe": 20,
   "i": 310,
   "cu": 2.1,
   "mn": 7.4,
   "zn": 18.5,
   "se": 22,
   "ash": 4.5
  },
  "added_only": [
   "fibre",
   "vit_a",
   "vit_d",
   "vit_e",
   "fe",
   "i",
   "cu",
   "mn",
   "zn",
   "se"
  ]
 },
 {
  "name": "Royal Canin Renal (dog, dry)",
  "source": "https://www.royalcanin.com/uk/dogs/products/vet-products/renal-3916",
  "note": "Royal Canin UK label, as fed: protein 14.0%, fat 18.0%, crude fibre 2.4%, ash 4.0%, Ca 0.4%, P 0.2%, K 0.6%, Na 0.35%, linoleic acid 4%, EPA+DHA 0.47%. Moisture and energy not stated: energy estimated (modified Atwater, 8% moisture) = 390 kcal/100 g, so per-1000 kcal values are approximate. Additives per kg (minimums): vit A 15,500 IU, D3 1,000 IU, Fe 40, I 4, Cu 12, Mn 52, Zn 156, Se 0.05 mg. Mg and vitamin E not stated.",
  "per100g": {
   "kcal": 389.6,
   "water": 8,
   "protein": 14.0,
   "fat": 18.0,
   "fibre": 2.4,
   "ca": 400,
   "p": 200,
   "na": 350,
   "k": 600,
   "la": 4.0,
   "epa_dha": 470,
   "vit_a": 465,
   "vit_d": 100,
   "fe": 4.0,
   "i": 400,
   "cu": 1.2,
   "mn": 5.2,
   "zn": 15.6,
   "se": 5,
   "ash": 4.0
  },
  "added_only": [
   "fibre",
   "vit_a",
   "vit_d",
   "fe",
   "i",
   "cu",
   "mn",
   "zn",
   "se"
  ]
 },
 {
  "name": "SPECIFIC CKD Heart & Kidney Support (dog, dry)",
  "source": "https://www.specific-diets.co.uk/dog/diets-for-dogs-with-health-conditions/ckd-heart-kidney-support",
  "note": "SPECIFIC UK nutrient table, per 100 g: ME 1,630 kJ (390 kcal); protein 13.9 g, fat 15.3 g, NFE 55.9 g, crude fibre 2.4 g, moisture 8.5 g, Ca 0.45 g, P 0.27 g, Na 0.12 g, K 0.74 g, omega-3 2.2 g, EPA 0.97 g + DHA 1.03 g (very high: ~5,100 mg/1000 kcal, above the NRC safe upper limit of 2,800). Mg, ash and vitamins A/D/E not stated.",
  "per100g": {
   "kcal": 389.6,
   "water": 8.5,
   "protein": 13.9,
   "fat": 15.3,
   "carb": 58.3,
   "fibre": 2.4,
   "ca": 450,
   "p": 270,
   "na": 120,
   "k": 740,
   "epa_dha": 2000
  },
  "added_only": [
   "fibre"
  ]
 },
 {
  "name": "TROVET Renal & Oxalate RID (dog, dry)",
  "source": "https://www.trovet.com/product/renal-oxalate-dog/",
  "note": "TROVET average analysis (dry), per kg: 16.8 MJ (4,032 kcal); moisture 8%, protein 15.0%, fat 17.7%, crude fibre 2.0%, ash 4.5%, carbohydrate 52.8%, Ca 0.80%, P 0.40%, Na 0.10%, K 0.45%, Cl 0.35%. Vit A 25,000 IU, D3 1,500 IU, E 150 mg, Fe 45, I 2.1, Cu 6.0, Mn 4.5, Zn 72, Se 0.072 mg per kg (basis not stated: treated as minimums). Mg, EPA/DHA and omega fatty acids not stated. Formulated for renal and calcium-oxalate patients.",
  "per100g": {
   "kcal": 403.2,
   "water": 8,
   "protein": 15.0,
   "fat": 17.7,
   "carb": 54.8,
   "fibre": 2.0,
   "ca": 800,
   "p": 400,
   "na": 100,
   "k": 450,
   "vit_a": 750,
   "vit_d": 150,
   "vit_e": 15,
   "fe": 4.5,
   "i": 210,
   "cu": 0.6,
   "mn": 0.45,
   "zn": 7.2,
   "se": 7.2,
   "ash": 4.5
  },
  "added_only": [
   "fibre",
   "vit_a",
   "vit_d",
   "vit_e",
   "fe",
   "i",
   "cu",
   "mn",
   "zn",
   "se"
  ]
 }
]""")


def load_references():
    """Reference diets (e.g. commercial renal foods) for comparison only -
    never used as ingredients. Each: name, source, note, per100g (as fed,
    with kcal), added_only (keys where the label gives only added amounts,
    so the true value is higher)."""
    if not os.path.exists(REF_PATH):
        try:
            save_references(DEFAULT_REFERENCES)
        except OSError:
            pass
    try:
        with open(REF_PATH, encoding="utf-8") as f:
            refs = json.load(f)
    except (OSError, ValueError):
        refs = DEFAULT_REFERENCES
    return [r for r in refs if isinstance(r, dict) and r.get("name")
            and (r.get("per100g") or {}).get("kcal")]


def save_references(refs):
    with open(REF_PATH, "w", encoding="utf-8") as f:
        json.dump(refs, f, indent=1, ensure_ascii=False)
        f.write("\n")


def estimate_kcal(per):
    """Modified Atwater energy (kcal/100 g) from a label's analysis; needs
    protein and fat; fibre/ash/moisture default to 0 / 0 / 8 %."""
    pr, fa = per.get("protein"), per.get("fat")
    if pr is None or fa is None:
        return None
    nfe = 100 - pr - fa - (per.get("fibre") or 0) - (per.get("ash") or 0) \
        - (8.0 if per.get("water") is None else per["water"])
    return round(3.5 * pr + 8.5 * fa + 3.5 * max(0.0, nfe), 1)


REF_CSV_EXTRA = ["ash"]          # label field used only to estimate energy


def reference_template_rows():
    head = ["name", "source", "note", "added_only"] + KEYS + REF_CSV_EXTRA
    units = ["# per 100 g as fed ->", "", "",
             "keys with only ADDED amounts, e.g. vit_a;vit_d;zn"] + \
        [UNIT[k] for k in KEYS] + ["g"]
    return [head, units]


def parse_references(filename, data):
    """Reference diets from an uploaded .json or .csv (bytes or str).
    JSON: a reference, a list of them, or ingredient entries (name +
    per100g). CSV: the reference template (blank = not declared). Energy
    is estimated from protein/fat/fibre/ash/moisture when kcal is blank."""
    if isinstance(data, bytes):
        data = data.decode("utf-8-sig")
    out = []
    if filename.lower().endswith(".json"):
        raw = json.loads(data)
        raw = raw if isinstance(raw, list) else [raw]
        for r in raw:
            if not isinstance(r, dict) or not r.get("name"):
                continue
            per = {k: (None if v is None else float(v))
                   for k, v in (r.get("per100g") or {}).items()
                   if k in KEYS or k in REF_CSV_EXTRA}
            out.append({"name": str(r["name"]).strip(),
                        "source": r.get("source", ""),
                        "note": r.get("note", ""), "per100g": per,
                        "added_only": [k for k in r.get("added_only", [])
                                       if k in KEYS]})
    else:
        for row in csv.DictReader(io.StringIO(data)):
            row = {(k or "").strip().lower(): (v or "").strip()
                   for k, v in row.items()}
            nm = row.get("name", "")
            if not nm or nm.startswith("#"):
                continue
            per = {}
            for k in KEYS + REF_CSV_EXTRA:
                v = to_float(row.get(k, ""))
                if v is not None:
                    per[k] = v
            ao = [k.strip() for k in
                  row.get("added_only", "").replace(",", ";").split(";")
                  if k.strip() in KEYS]
            out.append({"name": nm, "source": row.get("source", ""),
                        "note": row.get("note", ""), "per100g": per,
                        "added_only": ao})
    for r in out:
        if not r["per100g"].get("kcal"):
            e = estimate_kcal(r["per100g"])
            if e:
                r["per100g"]["kcal"] = e
                r["note"] = (r["note"] + " Energy estimated from the "
                             "analysis (modified Atwater).").strip()
    bad = [r["name"] for r in out if not r["per100g"].get("kcal")]
    if bad:
        raise ValueError("No energy (kcal) and too little data to estimate "
                         "it for: " + ", ".join(bad))
    return out


def import_references(items):
    """Merge into renal_references.json (same name = replaced).
    Returns (new, updated)."""
    refs = {r["name"]: r for r in load_references()}
    new = sum(1 for r in items if r["name"] not in refs)
    for r in items:
        refs[r["name"]] = r
    save_references(sorted(refs.values(), key=lambda r: r["name"].lower()))
    return new, len(items) - new


def delete_reference(name):
    save_references([r for r in load_references() if r["name"] != name])


PRINT_KEYS = ("protein", "fat", "fibre", "p", "ca", "na", "k", "mg",
              "epa_dha", "oxalate", "vit_d")


def _esc(x):
    import html
    return html.escape(str(x))


def recipe_print_html(recipe, db, need, stage_name, sctx=None, meals=1,
                      note="", bw=None, factor=None, title="Renal diet recipe",
                      dog_name="", plan=None, days=7, batch=1):
    """A self-contained, A4-formatted HTML page for printing a recipe:
    dog & settings, ingredients (g/day, g/meal, kcal), key nutrients vs
    targets, assessment, feeding notes and space for the vet. With an
    active meal plan, the ingredients are printed meal by meal (one
    portion and a batch for `days` days); the rest is the day total.
    batch > 1 (no meal plan): adds a column for cooking `batch` meals at
    once (each amount ÷ meals per day × batch)."""
    import datetime
    if plan:
        recipe = meal_plan_day(plan)
        meals = len(plan["meals"]) + (1 if plan.get("fixed") else 0)
    meals = max(1, int(meals or 1))
    a = analyse_recipe(recipe, db, need, stage_name, sctx, meals)
    t, mass = a["totals"], a["mass"]
    kcal = t["kcal"] or 0.0
    k1000 = 1000.0 / kcal if kcal else 0.0
    R = get_ranges(sctx)
    renal = (sctx or {}).get("renal", STAGES[stage_name][0])
    aims = (sctx or {}).get("aims") or AIMS.get(stage_name, {})
    today = datetime.date.today().strftime("%d %b %Y")
    # ---- ingredients
    rows_i = []
    # kitchen units (eggs, tsp, tbsp, cups...) get their own columns
    has_u = any(household_units(n, g) for n, g in recipe if n in db)
    batch = max(1, int(batch or 1)) if not plan else 1

    def ucell(n, g):
        return (f"<td class=u>{_esc(household_units(n, g))}</td>"
                if has_u else "")
    for n, g in recipe:
        if n not in db or g <= 0:
            continue
        kc = db[n]["per100g"]["kcal"]
        rows_i.append(
            "<tr><td>" + _esc(n) + "</td><td class=n>" + f"{g:.1f}</td>" +
            ucell(n, g) +
            (f"<td class=n>{g / meals:.1f}</td>" + ucell(n, g / meals)
             if meals > 1 else "") +
            (f"<td class=n><b>{fmt_g(g / meals * batch)}</b></td>"
             + ucell(n, g / meals * batch) if batch > 1 else "") +
            f"<td class=n>{'?' if kc is None else f'{kc * g / 100:.0f}'}"
            "</td><td class=c>☐</td></tr>")
    blank_u = "<td></td>" if has_u else ""
    tot_row = (f"<tr class=tot><td>Total</td><td class=n>{mass:.0f}</td>" +
               blank_u +
               (f"<td class=n>{mass / meals:.0f}</td>" + blank_u
                if meals > 1 else "") +
               (f"<td class=n><b>{mass / meals * batch:.0f}</b></td>"
                + blank_u if batch > 1 else "")
               + f"<td class=n>{kcal:.0f}</td><td></td></tr>")
    plan_html = ""
    if plan:                       # meal by meal: portion + batch
        parts = []
        tags = plan_tags(plan)
        for tg in tags:
            its = [(n, g) for tt, n, g in plan_items(plan) if tt == tg
                   and n in db and g > 0]
            if not its:
                continue
            kc_m = sum(g * (db[n]["per100g"]["kcal"] or 0) / 100
                       for n, g in its)
            p_m = sum(g * (db[n]["per100g"]["p"] or 0) / 100 for n, g in its)
            if tg == "serving":
                head = ("Add at serving – every day, split between the meals "
                        "(not before freezing)")
            elif tg == "fixed":
                head = "Fixed every day"
            elif tg == "treats":
                head = "Biscuits (treats) – " + ", ".join(
                    biscuit_count_text(db[n], g) for n, g in its)
            else:
                head = (f"{MEAL_NAMES[tg]} – one portion "
                        f"{sum(g for _, g in its):.0f} g")
            batch = isinstance(tg, int)
            rows = "".join(
                "<tr><td>" + _esc(n) + f"</td><td class=n>{g:.1f}</td>"
                f"<td class=u>{_esc(household_units(n, g))}</td>" +
                (f"<td class=n>{g * days:.0f}{_esc(units_note(n, g * days))}"
                 "</td>" if batch else "<td class=n></td>") +
                f"<td class=n>{(db[n]['per100g']['kcal'] or 0) * g / 100:.0f}"
                "</td><td class=c>☐</td></tr>" for n, g in its)
            parts.append(
                f"<h3>{_esc(head)} · {kc_m:.0f} kcal · {p_m:.0f} mg P</h3>"
                "<table class=\"ingredients big\"><tr><th>Ingredient</th>"
                "<th class=n>g / day</th><th class=u>units</th>"
                "<th class=n>"
                + (f"batch for {days} days" if batch else "") +
                "</th><th class=n>kcal</th><th>✓</th></tr>" + rows +
                "</table>")
        plan_html = "".join(parts) + (
            f"<table><tr class=tot><td>Whole day</td><td class=n>{mass:.0f} g"
            f"</td><td class=n>{kcal:.0f} kcal</td></tr></table>")
    # ---- nutrients
    rows_n = []
    for k in PRINT_KEYS:
        if k not in t:
            continue
        v1000 = t[k] * k1000
        if renal and k in RENAL:
            tgt = f"{R[k][0]:g}–{R[k][1]:g}" + (
                f" (aim {aims[k]:g})" if k in aims else "")
        elif k == "oxalate":
            tgt = f"≤ {R.get('ox_max', OXALATE_MAX):g}"
        elif k in AAFCO:
            tgt = f"≥ {AAFCO[k]:g}" + (f", ≤ {AAFCO_MAX[k]:g}"
                                       if k in AAFCO_MAX else "")
        else:
            tgt = ""
        stt, tag = status_for(k, v1000, renal, R)
        if a["missing"].get(k):
            stt = (stt + "; " if stt else "") + "data incomplete"
        mark = {"ok": "✓", "warn": "!", "bad": "✗"}.get(tag, "")
        rows_n.append(
            f"<tr class={tag or 'none'}><td>{_esc(LABEL[k])}</td>"
            f"<td>{_esc(UNIT[k])}</td><td class=n>{fmt(t[k])}</td>"
            f"<td class=n>{fmt(v1000)}</td><td>{_esc(tgt)}</td>"
            f"<td class=s>{mark} {_esc(stt)}</td></tr>")
    capr = t["ca"] / t["p"] if t["p"] else None
    if capr is not None:
        lo_r, hi_r = R["ca_p"]
        ok = lo_r <= capr <= hi_r
        rows_n.append(f"<tr class={'ok' if ok else 'bad'}><td>Ca : P ratio"
                      f"</td><td></td><td class=n>{capr:.2f}</td><td></td>"
                      f"<td>{lo_r:g}–{hi_r:g}</td><td class=s>"
                      f"{'✓' if ok else '✗'}</td></tr>")
    prot_me = 3.5 * t["protein"]
    fat_me = 8.5 * t["fat"]
    carb_me = 3.5 * max(0.0, t["carb"] - t["fibre"])
    me = prot_me + fat_me + carb_me or 1
    split = (f"{prot_me / me * 100:.0f}% protein · {fat_me / me * 100:.0f}% "
             f"fat · {carb_me / me * 100:.0f}% carbohydrate")
    score = a.get("score")
    gaps = [k for k, v in sorted((a.get("terms") or {}).items(),
                                 key=lambda kv: -kv[1]) if v > 1e-3][:5]
    notes = [ln[2:] if ln.startswith("• ") else ln
             for ln in (a.get("notes") or "").splitlines() if ln.strip()]
    # how many key nutrients are within range (score and rating are
    # printed under the ingredients)
    notes = [ln[2:] for ln in assessment_head(a)
             if ln.startswith("• Key nutrients")] + notes
    per_meal_kcal = kcal / meals
    dog = " · ".join(x for x in [
        _esc(dog_name) if dog_name else "",
        f"{bw:g} kg" if bw else "", _esc(stage_name),
        f"energy need {need:.0f} kcal/day" if need else "",
        f"MER factor {factor:g}" if factor else "",
        f"{meals} meal{'s' if meals > 1 else ''}/day"] if x)
    css = """
@page { size: A4; margin: 14mm 13mm; }
* { box-sizing: border-box; }
body { font-family: -apple-system, 'Segoe UI', Roboto, Arial, sans-serif;
  color: #1d2733; font-size: 10.5pt; line-height: 1.35; margin: 0;
  background: #fff; }
.page { max-width: 186mm; margin: 0 auto; padding: 8mm 0; }
h1 { font-size: 18pt; margin: 0 0 2pt; color: #12324a; }
h3 { font-size: 10.5pt; margin: 9pt 0 2pt; color: #12324a; }
h2 { font-size: 11.5pt; margin: 14pt 0 5pt; color: #12324a;
  border-bottom: 1.5pt solid #12324a; padding-bottom: 2pt;
  text-transform: uppercase; letter-spacing: .04em; }
.sub { color: #4a5a6a; margin-bottom: 6pt; }
.box { border: 1pt solid #c9d3dd; border-radius: 4pt; padding: 6pt 8pt;
  background: #f6f9fb; margin: 6pt 0; }
table { width: 100%; border-collapse: collapse; margin: 3pt 0; }
th, td { padding: 3pt 5pt; border-bottom: .6pt solid #d8dee5;
  vertical-align: top; text-align: left; }
th { background: #e9eff5; font-size: 9pt; text-transform: uppercase;
  letter-spacing: .03em; color: #34495e; }
td.n, th.n { text-align: right; font-variant-numeric: tabular-nums;
  white-space: nowrap; }
td.c { text-align: center; font-size: 12pt; color: #7a8896; }
td.u, th.u { white-space: nowrap; color: #4a5d70; }
tr.tot td { font-weight: 700; border-top: 1.2pt solid #12324a; }
tr.ok td.s { color: #1b6e20; } tr.warn td.s { color: #9a5b00; }
tr.bad td.s { color: #a3170b; font-weight: 600; }
.ingredients td:first-child { font-weight: 600; }
.big td { font-size: 11.5pt; padding: 5pt; }
ul { margin: 3pt 0 0 14pt; padding: 0; } li { margin: 2pt 0; }
.small { font-size: 8.5pt; color: #5a6875; }
.lines { height: 45mm; border: 1pt solid #9fb0c0; border-radius: 4pt;
  background: repeating-linear-gradient(#fff 0, #fff 7.4mm, #9fb0c0 7.4mm,
  #9fb0c0 7.6mm); -webkit-print-color-adjust: exact;
  print-color-adjust: exact; }
.grid { display: flex; gap: 10pt; } .grid > div { flex: 1; }
.noprint { position: fixed; top: 10px; right: 10px; }
.noprint button { font-size: 12pt; padding: 8px 16px; border-radius: 6px;
  border: 0; background: #12324a; color: #fff; cursor: pointer; }
@media print { .noprint { display: none; } body { background: #fff; }
  .page { padding: 0; } h2 { break-after: avoid; }
  table, .box, ul { break-inside: avoid; } }
"""
    u_hdr = "<th class=u>units</th>" if has_u else ""
    meal_hdr = f"<th class=n>g / meal</th>{u_hdr}" if meals > 1 else ""
    if batch > 1:
        meal_hdr += (f"<th class=n>batch {batch} meal"
                     f"{'s' if batch > 1 else ''}</th>{u_hdr}")
    # built separately: a triple-quoted f-string nested in another needs
    # Python 3.12+ (PEP 701)
    ingredients_html = plan_html if plan else (
        '<table class="ingredients big"><tr><th>Ingredient</th>'
        f'<th class=n>g / day</th>{u_hdr}\n'
        f"{meal_hdr}<th class=n>kcal / day</th><th>✓</th></tr>\n"
        f"{''.join(rows_i)}{tot_row}</table>")
    html_ = f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title><style>{css}</style></head><body>
<div class="noprint"><button onclick="window.print()">🖨 Print</button></div>
<div class="page">
<h1>{_esc(title)}</h1>
<div class="sub">{dog} · printed {today}</div>
{f'<div class="box"><b>{_esc(note)}</b></div>' if note else ''}

<h2>{'Meal plan – a recipe for each meal' if plan else 'Ingredients'}</h2>
{ingredients_html}
<div class="small">{'Each meal is its own recipe: cook the batch, split into ' + str(days) + ' portions and freeze; feed one portion of each meal a day. Single meals are not complete – only the whole day is balanced (nutrients below are for the day). ' if plan else ''}{f'<b>Batch for {batch} meals ({meals} meal{"s" if meals > 1 else ""} a day, so {batch / meals:g} days): one meal ({mass / meals:.0f} g{" = the day ÷ " + str(meals) if meals > 1 else ""}) × {batch} = {mass / meals * batch:.0f} g in total – cook together, split into {batch} equal portions and freeze. </b>' if batch > 1 else ''}Weigh with kitchen scales. Amounts are for cooked foods
where the name says so (e.g. "boiled"). {f'Units ({_esc(UNITS_NOTE)}). ' if has_u else ''}{f'Each meal ≈ {per_meal_kcal:.0f} kcal.' if meals > 1 and not plan else ''}
Score {('%.3f' % score) if score is not None else '–'} (0 = every target met){(' · rating %.0f/100' % a['rating']) if a.get('rating') is not None else ''}{(' · ' + _esc(a['energy_text'])) if a.get('energy_text') else ''}{(' · gaps: ' + ', '.join(_esc(g) for g in gaps)) if gaps else ''}.</div>

<h2>Key nutrients</h2>
<table><tr><th>Nutrient</th><th>Unit</th><th class=n>Per day</th>
<th class=n>Per 1000 kcal</th><th>Target / 1000 kcal</th><th>Status</th></tr>
{''.join(rows_n)}</table>
<div class="small">Energy from {split}. Targets: ACVN renal ranges
(renal stages), AAFCO adult minimums, app aims and blood-result
adjustments in use when printed.</div>

<h2>Assessment</h2>
<ul>{''.join('<li>' + _esc(n) + '</li>' for n in notes) or '<li>–</li>'}</ul>

<div class="grid">
<div><h2>Feeding</h2><ul>
<li>{('Feed one portion of each meal a day; add the at-serving supplements to the meals.' if plan else f"Split the daily amount into {meals} meal{'s' if meals > 1 else ''}.")}</li>
<li>Change diets gradually over 7–10 days; never force-feed.</li>
<li>Fresh water always available; adding a little warm water to each meal
helps intake (no stock cubes or broth – salt, onion).</li>
<li>Feed the renal recipe consistently – in a 2020 study, dogs fed a renal
diet at least 75% of the time lived longer. Avoid high-phosphorus treats
(cheese, dairy chews, jerky, bones).</li>
<li>Weigh the dog every 1–2 weeks; adjust amounts to keep weight stable.</li>
<li>Give binders and supplements only as prescribed.</li></ul></div>
<div><h2>Vet notes</h2><div class="lines"></div></div>
</div>
<p class="small" style="margin-top:12pt">Approximate tool – not veterinary
advice. A home-made renal diet should be checked by a veterinarian or
board-certified veterinary nutritionist.</p>
</div></body></html>"""
    return html_


def reference_score(ref, ctx):
    """Score a reference diet with the usual criteria (ctx without
    reference matching), fed at the energy target as the only food. It is
    treated as a complete food: undeclared extended nutrients and Na/K/Mg
    at the AAFCO minimum; other undeclared values unknown. Returns
    (score, terms, grams/day)."""
    c = {k: v for k, v in ctx.items() if k != "ref_match"}
    item = normalise({"name": ref["name"], "category": "commercial food",
                      "per100g": {k: v for k, v in ref["per100g"].items()
                                  if k in KEYS},
                      "assume_aafco": True})
    kc = item["per100g"]["kcal"] or 0
    if kc <= 0:
        return None, {}, 0.0
    g = c["kcal_target"] * 100.0 / kc
    sc, terms = score_amounts([g], [_vec(item)], c)
    return sc, terms, g


def reference_rows(totals, ref, missing=None, extended=True):
    """Compare a recipe (totals per day) with a reference diet, both per
    1000 kcal. missing: {key: [ingredients without data]} marks recipe
    values as lower bounds. Returns [(label, unit, recipe, reference,
    difference %)]."""
    missing = missing or {}
    kr = ref["per100g"]["kcal"]
    kt = totals.get("kcal") or 0
    if not kt or not kr:
        return []
    lo = set(ref.get("added_only", []))
    rows = []
    for k in KEYS:
        v = ref["per100g"].get(k)
        if v is None or k in ("kcal", "water", "base_meq", "p_bind") or \
                (not extended and k in EXT_KEYS):
            continue
        rec = totals[k] * 1000 / kt
        rv = v * 1000 / kr
        diff = (rec / rv - 1) * 100 if rv else None
        unsure = k in lo or bool(missing.get(k))
        rows.append((LABEL[k], UNIT[k],
                     ("≥" if missing.get(k) else "") + f"{rec:.4g}",
                     ("≥" if k in lo else "") + f"{rv:.4g}",
                     "" if diff is None or unsure else f"{diff:+.0f}%"))
    rp, rc_ = ref["per100g"].get("p"), ref["per100g"].get("ca")
    if rp and rc_ and totals.get("p"):
        rows.append(("Ca:P ratio", "", f"{totals['ca'] / totals['p']:.2f}",
                     f"{rc_ / rp:.2f}", ""))
    pk = ref["per100g"].get("protein")
    if pk:
        rows.append(("Energy from protein", "%",
                     f"{totals['protein'] * 3.5 / kt * 100:.0f}",
                     f"{pk * 3.5 / kr * 100:.0f}", ""))
    fk = ref["per100g"].get("fat")
    if fk:
        rows.append(("Energy from fat", "%",
                     f"{totals['fat'] * 8.5 / kt * 100:.0f}",
                     f"{fk * 8.5 / kr * 100:.0f}", ""))
    return rows


def _prefs_dir():
    """A fixed per-user folder for remembered settings, so they survive
    new download folders (Windows: %APPDATA%\\RenalFood, else
    ~/.renalfood; RENALFOOD_DATA_DIR when set)."""
    if DATA_DIR != APP_DIR:
        return DATA_DIR
    base = os.environ.get("APPDATA") if os.name == "nt" else None
    d = os.path.join(base, "RenalFood") if base else \
        os.path.join(os.path.expanduser("~"), ".renalfood")
    try:
        os.makedirs(d, exist_ok=True)
        return d
    except OSError:
        return APP_DIR


OLD_PREFS_PATH = os.path.join(APP_DIR, "renal_prefs.json")
PREFS_PATH = os.path.join(_prefs_dir(), "renal_prefs.json")
if not os.path.exists(PREFS_PATH) and os.path.exists(OLD_PREFS_PATH) \
        and PREFS_PATH != OLD_PREFS_PATH:          # carry over old settings
    try:
        with open(OLD_PREFS_PATH, encoding="utf-8") as _f, \
                open(PREFS_PATH, "w", encoding="utf-8") as _g:
            _g.write(_f.read())
    except OSError:
        pass
_PREFS_WARNED = []


def load_prefs():
    """User preferences kept between sessions (e.g. excluded foods)."""
    try:
        with open(PREFS_PATH, encoding="utf-8") as f:
            p = json.load(f)
        return p if isinstance(p, dict) else {}
    except (OSError, ValueError):
        return {}


def save_prefs(prefs):
    try:
        with open(PREFS_PATH, "w", encoding="utf-8") as f:
            json.dump(prefs, f, indent=1, ensure_ascii=False)
    except OSError as e:
        if not _PREFS_WARNED:               # tell the user once
            _PREFS_WARNED.append(1)
            try:
                messagebox.showwarning(
                    "Settings", "Could not save your remembered settings "
                    f"(excluded foods etc.) to\n{PREFS_PATH}\n\n{e}")
            except Exception:
                pass


def load_excluded(key="excluded"):
    """Foods the user unticked for the generator / optimiser additions.
    key="opt_excluded": the optimiser's own list, used when it does not
    share the generator's exclusions (see opt_shares_exclusions)."""
    return {current_name(n) for n in load_prefs().get(key, [])}


def opt_shares_exclusions():
    """True (default): the optimiser uses the generator's excluded foods;
    False: it keeps its own list (prefs 'opt_excluded')."""
    return bool(load_prefs().get("opt_share_excluded", True))


def set_opt_shares_exclusions(on):
    p = load_prefs()
    p["opt_share_excluded"] = bool(on)
    save_prefs(p)


def opt_excluded_key():
    """Prefs key of the list the optimiser currently uses."""
    return "excluded" if opt_shares_exclusions() else "opt_excluded"


def merge_excluded(old, shown, unticked):
    """New excluded set after editing a list showing `shown` foods:
    foods not shown keep their old state."""
    shown = set(shown)
    return (set(old) - shown) | (set(unticked) & shown)


def save_excluded(excluded, key="excluded"):
    p = load_prefs()
    p[key] = sorted(excluded, key=str.lower)
    save_prefs(p)


def ext_switch(parent, app):
    """The Extended nutrients tick, shown in the generator and in the
    optimiser: one setting (app.ext) that also applies to the analysis."""
    return ttk.Checkbutton(
        parent, variable=app.ext, command=app.recalc,
        text="Extended nutrients (amino acids, trace minerals)")


def select_all_tick(parent, lb, on_change):
    """A 'Select all' tick for a multiple-selection food Listbox: ticking
    selects every food, unticking clears them; it follows the list
    (refresh with the returned function after the selection changes)."""
    var = tk.BooleanVar()

    def refresh(*_):
        n = lb.size()
        var.set(n > 0 and len(lb.curselection()) == n)

    def toggled():
        if var.get():
            lb.select_set(0, "end")
        else:
            lb.select_clear(0, "end")
        on_change()
    ttk.Checkbutton(parent, text="Select/Deselect all", variable=var,
                    command=toggled).pack(side="left")
    lb.bind("<<ListboxSelect>>", refresh, add="+")
    refresh()
    return refresh


def sync_excluded_list(win, event, lb, names, key="excluded"):
    """Refresh a food Listbox from the remembered exclusions when its
    window gets focus (another window may have changed them). key may be
    a callable returning the prefs key (the optimiser's list can change)."""
    if event is not None and event.widget is not win:
        return
    try:
        ex = load_excluded(key() if callable(key) else key)
        for i, n in enumerate(names):
            if (n in ex) == lb.selection_includes(i):
                if n in ex:
                    lb.selection_clear(i)
                else:
                    lb.select_set(i)
    except Exception:
        pass


def missing_data(item, extended=False, allow=("choline",)):
    """Nutrients without a real value for this ingredient among those the
    app scores (basic, or all with extended=True). Values assumed at the
    AAFCO minimum (complete foods) count as missing; keys in `allow` are
    ignored (choline: not in the food tables used)."""
    keys = KEYS if extended else BASE_KEYS
    return [k for k in keys if k not in ("base_meq", "p_bind")
            and k not in allow and item["per100g"].get(k) is None]


def complete_only(names, db, extended=False, allow_choline=True,
                  keep=()):
    """names filtered to ingredients with complete data (keep = always
    kept, e.g. forced or fixed ingredients)."""
    allow = ("choline",) if allow_choline else ()
    return [n for n in names if n in keep or n in db and
            not missing_data(db[n], extended, allow)]


def clean_gen_settings(d):
    """Generator per-ingredient settings: {"forced": [names], "min":
    {name: g}, "max": {name: g}} (anything else dropped)."""
    d = d if isinstance(d, dict) else {}

    def nums(x):
        out = {}
        for k, v in (x if isinstance(x, dict) else {}).items():
            try:
                if v is not None and float(v) >= 0:
                    out[str(k)] = float(v)
            except (TypeError, ValueError):
                pass
        return out
    return {"forced": sorted({str(n) for n in d.get("forced", [])
                              if isinstance(n, str)}, key=str.lower),
            "min": nums(d.get("min")), "max": nums(d.get("max"))}


def load_gen_settings():
    return clean_gen_settings(load_prefs().get("gen"))


def save_gen_settings(gen):
    p = load_prefs()
    p["gen"] = clean_gen_settings(gen)
    save_prefs(p)


def save_db(db):
    """Save the user's changes (foods added or edited, foods deleted)
    against the shipped library to renal_user_foods.json; the shipped
    file itself is never written here."""
    base = shipped_db()
    foods = [it for n, it in db.items()
             if _food_key(it) != _food_key(base.get(n))
             or it["category"] in COMPOSITE_CATS]     # saved meals/biscuits
    deleted = sorted(n for n in base if n not in db)
    os.makedirs(os.path.dirname(USER_DB_PATH) or ".", exist_ok=True)
    tmp = USER_DB_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"format": USER_DB_FORMAT, "version": 1,
                   "foods": sorted(foods, key=lambda d: d["name"].lower()),
                   "deleted": deleted}, f, indent=1, ensure_ascii=False)
    os.replace(tmp, USER_DB_PATH)


def save_shipped_db(db):
    """Maintenance scripts only: write the whole shipped library."""
    with open(DB_PATH, "w", encoding="utf-8") as f:
        json.dump(sorted(db.values(), key=lambda d: d["name"].lower()), f,
                  indent=1, ensure_ascii=False)


def to_float(s):
    s = str(s).strip().replace(",", ".")
    if s == "" or s.lower() in ("none", "na", "n/a", "-", "?"):
        return None
    return float(s)


def compute(recipe, db):
    """recipe: list of (name, grams). Returns mass, totals, missing names."""
    totals = {k: 0.0 for k in KEYS}
    missing = {k: [] for k in KEYS}
    mass = 0.0
    for name, grams in recipe:
        item = db.get(name)
        if item is None or grams <= 0:
            continue
        mass += grams
        for k in KEYS:
            v = value(item, k)
            if v is None:
                missing[k].append(name)
            else:
                totals[k] += v * grams / 100.0
    return mass, totals, missing


def pral(t):
    """Potential renal acid load (Remer & Manz, human), mEq, minus added
    alkali. Positive = acidifying, negative = alkalinising. Indicative only."""
    return (0.49 * t["protein"] + 0.037 * t["p"] - 0.021 * t["k"]
            - 0.026 * t["mg"] - 0.013 * t["ca"] - t["base_meq"])


def net_p(t):
    """Dietary phosphorus minus estimated binder capacity (not below 0)."""
    return max(0.0, t["p"] - t["p_bind"])


def mer(bw, factor):
    return factor * 70.0 * bw ** 0.75 if bw > 0 else 0.0


ACTIVITY = ("normal", "low")


def senior_age(bw):
    """Age (years) from which a dog is usually considered senior: later in
    small dogs (they live longer)."""
    if not bw or bw < 10:
        return 10
    return 8 if bw <= 25 else 6


def suggest_mer_factor(age, bw, activity="normal"):
    """Suggested starting MER factor (x 70 BW^0.75) from age and activity:
    adult 1.6 (neutered pet), senior 1.5 if still active, 1.4 if inactive
    (NRC 2006 older dogs ~105 / ~95 kcal x BW^0.75 = 1.5 / 1.36 x RER).
    Only a starting point - adjust by body weight. Returns (factor, text)
    or None when the age is unknown."""
    if not age or age <= 0:
        return None
    if age < 1:
        return None                          # growing: not covered here
    senior = age >= senior_age(bw)
    low = activity == "low"
    if senior:
        f = 1.4 if low else 1.5
        lab = f"senior (≥ {senior_age(bw)} y at this size)" + (
            ", inactive" if low else ", still active")
    else:
        f = 1.4 if low else 1.6
        lab = "adult" + (", inactive / weight-gain prone" if low else "")
    return f, (f"{lab}: suggested MER factor {f:g}. A starting point only – "
               "weigh every 1–2 weeks and adjust to keep weight and muscle "
               "stable (in CKD, avoid weight loss).")


def fmt(v):
    if v is None:
        return "–"
    a = abs(v)
    if a >= 100:
        return f"{v:,.0f}"
    if a >= 10:
        return f"{v:.1f}"
    if a >= 0.1:
        return f"{v:.2f}"
    return f"{v:.3f}" if v else "0"


# Extra limits that blood results can tighten (defaults = AAFCO)
# Oxalate: no canine standard exists. High-oxalate foods (spinach, chard,
# sweet potato, peanuts...) are to be avoided in calcium-oxalate stone
# formers (Cook & Atiee, Today's Vet Practice 2026) and oxalate crystals can
# injure tubules in CKD. App default (judgement, scaled from human
# low-oxalate diets of ~40-100 mg/day): 50 mg per 1000 kcal.
OXALATE_MAX = 50.0
HIGH_OXALATE = 100.0   # mg/100 g: ingredient flagged as high-oxalate
DEFAULT_LIMITS = {"ca_p": (1.0, 2.0), "ca_max": AAFCO_MAX["ca"],
                  "ox_max": OXALATE_MAX}


def get_ranges(ctx=None):
    """Renal ranges + Ca limits, with any blood-adapted overrides in
    ctx['ranges'] applied."""
    r = {**RENAL, **DEFAULT_LIMITS}
    for k, v in ((ctx or {}).get("ranges") or {}).items():
        r[k] = tuple(v) if isinstance(v, (list, tuple)) else v
    fl = omega3_floor(ctx)
    if fl is not None:                   # dose floor never lowered
        lo, hi = r["epa_dha"]
        r["epa_dha"] = (round(min(max(lo, fl), hi)), hi)
    return r


def omega3_floor(ctx):
    """EPA+DHA floor in mg/1000 kcal: the therapeutic daily dose for the
    dog's body weight (ctx['bw'], kg) spread over the daily energy target
    (ctx['kcal_target']). None when either is unknown."""
    bw = (ctx or {}).get("bw") or 0
    kcal = (ctx or {}).get("kcal_target") or 0
    if bw <= 0 or kcal <= 0:
        return None
    return OMEGA3_DOSE_MG_PER_KG075 * bw ** 0.75 / kcal * 1000.0


def status_for(k, per1000, renal_mode, ranges=None):
    """Returns (text, tag) comparing a nutrient per 1000 kcal to targets."""
    msgs, tag = [], ""
    R = ranges or RENAL
    if renal_mode and k in RENAL:
        lo, hi = R[k]
        if per1000 < lo:
            msgs.append("below renal range")
            tag = "warn" if k in ("epa_dha", "na") else "bad"
        elif per1000 > hi:
            msgs.append("above NRC safe upper limit" if k == "epa_dha"
                        else "above renal range")
            tag = "bad"
        else:
            msgs.append("in renal range")
            tag = "ok"
    elif k == "oxalate":
        lim = R.get("ox_max", OXALATE_MAX) if isinstance(R, dict) \
            else OXALATE_MAX
        if per1000 > lim:
            msgs.append(f"above low-oxalate limit ({lim:g})")
            tag = "bad"
        else:
            msgs.append(f"≤ low-oxalate limit ({lim:g})")
            tag = "ok"
    elif k in AAFCO:
        if per1000 < AAFCO[k]:
            msgs.append("below AAFCO min")
            tag = "warn"
        elif k in AAFCO_MAX and per1000 > AAFCO_MAX[k]:
            msgs.append("above AAFCO max")
            tag = "bad"
        else:
            msgs.append("≥ AAFCO min")
            tag = "ok"
    return ", ".join(msgs), tag


# --------------------------------------------------------------------------
# Optimiser
# --------------------------------------------------------------------------
# Approach: daily energy is held at the target by scaling the free
# ingredients, so the search only changes their *proportions*. The score is
# a weighted sum of squared relative deviations outside each target band
# (0 = every target met). scipy (L-BFGS-B) is used if installed, followed by
# a bounded pattern search; without scipy the pattern search runs alone.
try:
    from scipy.optimize import minimize as _sp_minimize
except Exception:                     # scipy is optional
    _sp_minimize = None
try:
    from scipy.optimize import lsq_linear as _sp_lsq
    import numpy as _np
except Exception:
    _sp_lsq = _np = None

KI = {k: i for i, k in enumerate(KEYS)}
OPT_WEIGHTS = {"energy": 10.0, "phosphorus": 5.0, "protein": 4.0,
               "ca_p": 3.0, "sodium": 1.0, "potassium": 1.0, "omega3": 1.0,
               "micros": 1.0, "vitamins": 1.0, "fat": 1.0, "fibre": 2.0,
               "aim": 0.5, "acid": 0.0, "oxalate": 2.0}
WEIGHT_LABELS = {"energy": "Energy", "phosphorus": "Phosphorus",
                 "protein": "Protein", "ca_p": "Ca:P ratio",
                 "sodium": "Sodium", "potassium": "Potassium",
                 "omega3": "EPA+DHA", "micros": "Fat/Ca/Mg minimums",
                 "vitamins": "Vitamin minimums",
                 "fat": "Fat ≤55% kcal", "fibre": "Fibre ≤15 g/1000kcal",
                 "aim": "Pull to aims", "acid": "Acid load (PRAL)",
                 "oxalate": "Oxalate ≤ limit"}
# Optional daily food limit (g/day, a dog with a small appetite): penalty
# weight for exceeding it. Same priority as hitting the energy target.
FOOD_MAX_WEIGHT = 10.0
# Practical bulk limit (app default, not a published renal target): total
# dietary fibre per 1000 kcal. Stops the optimiser filling up on vegetables.
FIBRE_MAX = 15.0
# Aim points inside the ACVN ranges (per 1000 kcal). These are this app's
# editable defaults - early stages higher, late stages lower - NOT published
# targets. Confirm with your vet.
AIMS = {"Stage 1 – non-proteinuric": {},
        "Stage 1 – proteinuric": {"protein": 40, "p": 900},
        "Stage 2": {"protein": 45, "p": 800},   # ~commercial renal diets
        "Stage 3": {"protein": 40, "p": 700},
        "Stage 4": {"protein": 35, "p": 550}}
MICROS = ("fat", "ca", "mg")
VITAMINS = ("vit_a", "b1", "b2", "b3", "b5", "b6", "b12", "folate",
            "choline", "vit_d", "vit_e")


EPA_DHA_UPPER = 2800      # mg/1000 kcal: ACVN renal range top = NRC safe upper


def parse_max_dose(text):
    """Recommended maximum g/day of an ingredient, written as
    '7' (fixed), '0.18/kg' (per kg body weight) or '5:4, 10:8, 15:10'
    (up to 5 kg: 4 g, up to 10 kg: 8 g...). Returns ('g', x),
    ('per_kg', x) or ('table', [(kg, g), ...]); raises ValueError."""
    t = (str(text).strip().lower().replace(" ", "").replace("kg", "K")
         .replace("g", "").replace("K", "kg"))
    if not t:
        return None
    if t.endswith("/kg"):
        return "per_kg", float(t[:-3].replace(",", "."))
    if ":" in t:
        rows = []
        for part in t.replace(";", ",").split(","):
            if part:
                kg, g = part.split(":")
                rows.append((float(kg.replace("kg", "").replace(",", ".")),
                             float(g.replace(",", "."))))
        return "table", sorted(rows)
    return "g", float(t.replace(",", "."))


def recommended_max(item, bw=None, kcal_target=None):
    """(grams/day, reason) from the item's label dose ('max_dose') for this
    body weight, or for EPA+DHA oils the upper limit of 2800 mg/1000 kcal
    of the energy target. None if there is no recommendation."""
    md = item.get("max_dose")
    if md:
        try:
            kind, v = parse_max_dose(md)
        except (ValueError, TypeError):
            kind = None
        if kind == "g":
            return v, "set maximum"
        if kind == "per_kg" and bw:
            return round(v * bw, 1), f"label dose {v:g} g/kg"
        if kind == "table" and bw:
            for kg, g in v:
                if bw <= kg + 1e-9:
                    return g, f"label dose up to {kg:g} kg"
    epa = item["per100g"].get("epa_dha") or 0
    if epa >= 10000 and kcal_target:          # concentrated omega-3 oils
        return (round(EPA_DHA_UPPER * kcal_target / 1000 / (epa / 100), 1),
                f"EPA+DHA ≤ {EPA_DHA_UPPER} mg/1000 kcal")
    return None


def default_bounds(item, kcal_target=None, bw=None):
    """Default (min, max) grams per day for an ingredient (editable in the
    optimiser dialog). The max is the recommended amount when the item has
    one (label dose for the dog's weight, omega-3 upper limit); otherwise
    low-energy foods (vegetables/fruit) are capped at 0.25 g per kcal of
    daily target to keep bulk sensible."""
    rec = recommended_max(item, bw, kcal_target)
    if rec:
        return 0.0, rec[0]
    kcal = item["per100g"]["kcal"] or 0
    if kcal >= 800:                       # oils
        return 0.0, 20.0
    if item["category"] == "supplement":  # powders
        return 0.0, 5.0
    if kcal < 60 and kcal_target:
        return 0.0, round(0.25 * kcal_target)
    return 0.0, 500.0


def _vec(item):
    return [value(item, k) for k in KEYS]   # unknown stays None


def _unknown(g, vecs):
    """Nutrients with no value for at least one ingredient in use. Their
    totals (unknowns counted as 0) are only lower bounds."""
    return {k for gi, v in zip(g, vecs) if gi > 0
            for k, val in zip(KEYS, v) if val is None}


def _totals(g, vecs):
    t = [0.0] * len(KEYS)
    for gi, v in zip(g, vecs):
        if gi > 0:
            f = gi / 100.0
            for j, val in enumerate(v):
                if val:
                    t[j] += val * f
    return t


def _band(v, lo, hi):
    if lo is not None and v < lo:
        return ((lo - v) / lo) ** 2
    if hi is not None and v > hi:
        return ((v - hi) / hi) ** 2
    return 0.0


def _ox_pen(v, lim):
    """Oxalate above the limit: squared, scaled to 4x the limit (2x limit ->
    0.06, 3x -> 0.25, 5x -> 1), growing linearly beyond 5x so that one
    spinach-rich recipe does not swamp every other target. Unknown values
    count as 0 (the known amount is already a minimum)."""
    if v <= lim or lim <= 0:
        return 0.0
    d = (v - lim) / (4.0 * lim)
    return d * d if d <= 1 else 2 * d - 1


def per1000_from(g, vecs):
    t = _totals(g, vecs)
    kcal = t[KI["kcal"]]
    f = 1000.0 / kcal if kcal > 0 else 0.0
    return kcal, {k: t[KI[k]] * f for k in KEYS}, t


# Unknown values: an ingredient with no value for a nutrient could still
# supply some of it, so a shortfall is only certain beyond what it could
# plausibly add. "Plausibly" = its grams x the richest KNOWN value of that
# nutrient among library foods (supplements/binders excluded). Without this
# cap a pinch of any ingredient with a missing value (e.g. 0.1 g of yeast
# flakes with no calcium figure) switched the shortfall check off entirely.
_CAPS = {"key": None, "caps": {}}
_CAP_CATS = ("food", "commercial food", "imported")


def ensure_caps(db):
    key = (id(db), len(db))
    if _CAPS["key"] == key:
        return
    caps = {}
    for it in db.values():
        if it.get("category", "food") not in _CAP_CATS:
            continue
        for k in KEYS:
            v = it["per100g"].get(k)
            if v is not None and v > caps.get(k, 0.0):
                caps[k] = v
    _CAPS.update(key=key, caps=caps)


def _upper(g, vecs, per, kcal, unk):
    """Per-1000 kcal upper bound for nutrients with unknown values."""
    caps, f, up = _CAPS["caps"], 1000.0 / kcal, {}
    for k in unk:
        if k not in caps:
            continue
        j = KI[k]
        extra = sum(gi / 100.0 * caps[k] for gi, v in zip(g, vecs)
                    if gi > 0 and v[j] is None)
        up[k] = per[k] + extra * f
    return up


REF_MATCH_W = {"protein": 3, "fat": 2, "p": 3, "ca": 2, "na": 2, "k": 2,
               "fibre": 1, "carb": 1}       # others 1 (0.5 if extended key)
REF_LOWER_W = 0.25   # label gives only ADDED amounts: a soft minimum


def reference_targets(ref, extended=False):
    """{key: (value per 1000 kcal, lower_bound_only)} from a reference."""
    kr = ref["per100g"].get("kcal")
    lo = set(ref.get("added_only", []))
    out = {}
    for k in KEYS:
        v = ref["per100g"].get(k)
        if v is None or not kr or k in ("kcal", "water", "base_meq",
                                         "p_bind"):
            continue
        if k in EXT_KEYS and not extended:
            continue
        out[k] = (v * 1000.0 / kr, k in lo)
    return out


def reference_context(ctx, ref, mode="match"):
    """Scoring context that pulls a recipe towards a reference diet.
    mode 'match': energy + closeness to the reference only;
    'both': the normal targets plus closeness to the reference."""
    c = dict(ctx)
    c["ref_match"] = {"name": ref["name"], "only": mode == "match",
                      "targets": reference_targets(ref,
                                                   ctx.get("extended"))}
    return c


def _ref_terms(per, unk, targets):
    # unk kept for the call signature; see the comment below
    terms = {}
    for k, (rv, lower_only) in targets.items():
        if rv <= 0:
            continue
        v = per[k]
        if lower_only:                   # label gives only added amounts
            d = _band(v, rv, None)
        else:                            # unknown values count as 0 here:
            d = ((v - rv) / rv) ** 2     # missing data must not look ideal
        w = REF_MATCH_W.get(k, 0.5 if k in EXT_KEYS else 1.0)
        if lower_only:
            w *= REF_LOWER_W
        if d > 0:
            terms[f"vs ref: {LABEL[k]}"] = w * d
    return terms


MEAL_SPLIT_W = 20.0      # weight of the meal-energy-share penalty


def meal_split_penalty(g, vecs, groups):
    """groups: [(indices, share)] for the home-made meals of a meal plan;
    penalty for each meal's share of their energy away from its target."""
    ki = KI["kcal"]
    kc = [sum(g[i] * (vecs[i][ki] or 0) / 100 for i in idx)
          for idx, _ in groups]
    tot = sum(kc)
    if tot <= 0:
        return 0.0
    return MEAL_SPLIT_W * sum(((k / tot) - sh) ** 2 / sh ** 2
                              for k, (_, sh) in zip(kc, groups))


def score_amounts(g, vecs, ctx):
    """Penalty score for gram amounts g (0 = all targets met) and its
    terms; with ctx['ref_match'] also (or only) the distance to a
    reference diet."""
    if ctx.get("meal_groups"):
        sc, terms = score_amounts(g, vecs, {k: v for k, v in ctx.items()
                                            if k != "meal_groups"})
        ms = meal_split_penalty(g, vecs, ctx["meal_groups"])
        if ms > 0:
            terms = dict(terms)
            terms["Meal energy split"] = ms
        return sc + ms, terms
    rm = ctx.get("ref_match")
    if not rm:
        return _score_targets(g, vecs, ctx)
    kcal, per, _ = per1000_from(g, vecs)
    if kcal <= 1e-6:
        return 1e6, {"Energy": 1e6}
    rt = _ref_terms(per, _unknown(g, vecs), rm["targets"])
    if rm["only"]:
        terms = {}
        tgt = ctx["kcal_target"]
        e = ctx["weights"]["energy"] * ((kcal - tgt) / tgt) ** 2
        if e > 0:
            terms["Energy"] = e
        if ctx.get("max_g"):
            fa = FOOD_MAX_WEIGHT * _band(sum(x for x in g if x > 0), None,
                                         ctx["max_g"])
            if fa > 0:
                terms["Food amount"] = fa
        ox = ctx["weights"].get("oxalate", 0) * _ox_pen(
            per["oxalate"], get_ranges(ctx).get("ox_max", OXALATE_MAX))
        if ox > 0:                       # safety limit kept when matching
            terms["Oxalate"] = ox
    else:
        _, terms = _score_targets(g, vecs, ctx)
        terms = dict(terms)
    terms.update(rt)
    return sum(terms.values()), terms


def _score_targets(g, vecs, ctx):
    """Penalty score for gram amounts g (0 = all targets met) and its terms."""
    kcal, per, t = per1000_from(g, vecs)
    if kcal <= 1e-6:
        return 1e6, {"Energy": 1e6}
    W, terms = ctx["weights"], {}
    R = get_ranges(ctx)
    unk = _unknown(g, vecs)
    up = _upper(g, vecs, per, kcal, unk)

    def add(name, w, val):
        if val > 0 and w > 0:
            terms[name] = terms.get(name, 0.0) + w * val

    def bandk(k, v, lo, hi):
        # with unknown values the known total is a lower bound: an excess is
        # certain; a shortfall only beyond the plausible upper bound
        if k not in unk:
            return _band(v, lo, hi)
        if hi is not None and v > hi:
            return _band(v, None, hi)
        if lo is not None and k in up and up[k] < lo:
            return _band(up[k], lo, None)
        return 0.0

    tgt = ctx["kcal_target"]
    add("Energy", W["energy"], ((kcal - tgt) / tgt) ** 2)
    if ctx.get("max_g"):                 # small appetite: daily food limit
        add("Food amount", FOOD_MAX_WEIGHT,
            _band(sum(gi for gi in g if gi > 0), None, ctx["max_g"]))
    # phosphorus net of any (locked) binder
    p_eff = max(0.0, per["p"] - per["p_bind"])
    if ctx["renal"]:
        add("Phosphorus", W["phosphorus"], bandk("p", p_eff, *R["p"]))
        add("Protein", W["protein"],
            bandk("protein", per["protein"], *R["protein"]))
        add("Sodium", W["sodium"], bandk("na", per["na"], *R["na"]))
        add("Potassium", W["potassium"], bandk("k", per["k"], *R["k"]))
        add("EPA+DHA", W["omega3"],
            bandk("epa_dha", per["epa_dha"], *R["epa_dha"]))
        for k, aim in ctx["aims"].items():
            if not aim:
                continue
            v = p_eff if k == "p" else per[k]
            if k not in unk:
                d = (v - aim) / aim
            elif k in up:                # true value lies in [v, v_up]
                v_up = up[k] - (per["p_bind"] if k == "p" else 0.0)
                d = ((v - aim) / aim if v > aim else
                     (aim - v_up) / aim if v_up < aim else 0.0)
            else:
                continue
            add(f"{LABEL[k]} vs aim", W["aim"], d ** 2)
    else:
        add("Protein", W["protein"],
            bandk("protein", per["protein"], AAFCO["protein"], None))
        add("Phosphorus", W["phosphorus"],
            bandk("p", per["p"], AAFCO["p"], None))
        add("Sodium", W["sodium"], bandk("na", per["na"], AAFCO["na"], None))
        add("Potassium", W["potassium"],
            bandk("k", per["k"], AAFCO["k"], None))
    if per["p"] > 0 and not {"ca", "p"} & unk:
        add("Ca:P ratio", W["ca_p"], _band(per["ca"] / per["p"], *R["ca_p"]))
    elif per["p"] > 0 and all(k in up for k in ("ca", "p") if k in unk):
        # unknown Ca and/or P: the true ratio lies in [r_min, r_max]
        lo_r, hi_r = R["ca_p"]
        ca_hi = up.get("ca", per["ca"])
        p_hi = up.get("p", per["p"])
        r_min, r_max = per["ca"] / p_hi, ca_hi / per["p"]
        if r_max < lo_r:
            add("Ca:P ratio", W["ca_p"], _band(r_max, lo_r, None))
        elif r_min > hi_r:
            add("Ca:P ratio", W["ca_p"], _band(r_min, None, hi_r))
    add("Calcium (max)", W["ca_p"], _band(per["ca"], None, R["ca_max"]))
    if W.get("acid") and "protein" not in unk:
        # most favourable case: unknown alkaline minerals at their upper
        # bound, unknown phosphorus at its known (lower) value
        best = dict(per)
        for k in ("k", "mg", "ca"):
            if k in unk:
                if k not in up:
                    best = None
                    break
                best[k] = up[k]
        if best is not None:
            add("Acid load", W["acid"], (max(0.0, pral(best)) / 50.0) ** 2)
    add("Vitamin D (max)", W["ca_p"], _band(per["vit_d"], None,
                                            AAFCO_MAX["vit_d"]))
    for k in MICROS:
        add(LABEL[k], W["micros"] * 0.5, bandk(k, per[k], AAFCO[k], None))
    for k in VITAMINS:
        add(LABEL[k], W.get("vitamins", W["micros"]) * 0.5,
            bandk(k, per[k], AAFCO[k], None))
    fat_me = 8.5 * t[KI["fat"]]
    me = (fat_me + 3.5 * t[KI["protein"]] +
          3.5 * max(0.0, t[KI["carb"]] - t[KI["fibre"]]))
    if me > 0 and not {"fat", "protein", "carb", "fibre"} & unk:
        add("Fat % of calories", W["fat"], _band(fat_me / me, None, 0.55))
    add("Fibre (bulk)", W.get("fibre", 0), _band(per["fibre"], None, FIBRE_MAX))
    add("Oxalate", W.get("oxalate", 0),
        _ox_pen(per["oxalate"], R.get("ox_max", OXALATE_MAX)))
    if ctx.get("extended"):              # optional: amino acids, LA, trace
        we = W.get("extended", W["micros"]) * 0.5
        for k in EXT_KEYS:
            add(LABEL[k], we, bandk(k, per[k], AAFCO[k],
                                    AAFCO_MAX.get(k)))
        # Unknown values are not scored as shortfalls, so without this the
        # search would favour ingredients that lack extended data. Penalise
        # the share of calories from such ingredients (iodine excluded: it
        # is missing for almost every food).
        kc_i = KI["kcal"]
        gap = sum(gi * (v[kc_i] or 0) / 100.0 for gi, v in zip(g, vecs)
                  if gi > 0 and any(v[KI[k]] is None for k in EXT_KEYS
                                    if k != "i"))
        add("Extended data missing", we * EXT_GAP_WEIGHT, gap / kcal)
    return sum(terms.values()), terms


def _pattern_search(f, x, lo, hi, max_evals=5000):
    n = len(x)
    fx = f(x)
    steps = [(hi[i] - lo[i]) / 4.0 for i in range(n)]
    tol = [max(0.01, (hi[i] - lo[i]) * 1e-3) for i in range(n)]
    evals = 1
    while evals < max_evals and any(steps[i] > tol[i] for i in range(n)):
        improved = False
        for i in range(n):
            if steps[i] <= tol[i]:
                continue
            for d in (1, -1):
                y = list(x)
                y[i] = min(hi[i], max(lo[i], x[i] + d * steps[i]))
                if y[i] == x[i]:
                    continue
                fy = f(y)
                evals += 1
                if fy < fx:
                    x, fx, improved = y, fy, True
                    break
        if not improved:
            steps = [s * 0.5 for s in steps]
    return x, fx


def optimise(names, db, bounds, x0, ctx, use_scipy=True, max_evals=5000):
    ensure_caps(db)
    """names: ingredients; bounds: [(min, max, locked)] in g/day; x0: start
    grams (locked items keep x0). Returns (grams, score, terms)."""
    vecs = [_vec(db[n]) for n in names]
    kc = [v[KI["kcal"]] or 0.0 for v in vecs]
    free = [i for i, (lo, hi, lk) in enumerate(bounds) if not lk and hi > 0]
    fixed = [i for i in range(len(names)) if i not in free]
    tgt = ctx["kcal_target"]

    def amounts(y):
        """Scale the free amounts to the energy target, keeping every
        ingredient inside its min/max: an ingredient that would cross a
        limit is held at it and the others are rescaled (hard bounds)."""
        g = [0.0] * len(names)
        for i in fixed:
            g[i] = x0[i] if bounds[i][2] else 0.0
        kfix = sum(g[i] * kc[i] / 100.0 for i in fixed)
        yi = {i: y[j] for j, i in enumerate(free)}
        active, held = list(free), {}
        s = 1.0
        for _ in range(len(free) + 1):
            kheld = sum(v * kc[i] / 100.0 for i, v in held.items())
            kfree = sum(yi[i] * kc[i] / 100.0 for i in active)
            s = (max(0.0, (tgt - kfix - kheld) / kfree) if kfree > 1e-9
                 else 1.0)
            moved = False
            for i in list(active):
                lo, hi, _ = bounds[i]
                v = yi[i] * s
                if v > hi + 1e-9:
                    held[i] = hi
                elif v < lo - 1e-9:
                    held[i] = lo
                else:
                    continue
                active.remove(i)
                moved = True
            if not moved:
                break
        for i in free:
            g[i] = held[i] if i in held else yi[i] * s
        return g

    def obj(y):
        g = amounts(y)
        sc, _ = score_amounts(g, vecs, ctx)
        for i in free:
            lo, hi, _ = bounds[i]
            if g[i] > hi:
                sc += 10.0 * ((g[i] - hi) / max(hi, 1.0)) ** 2
            if g[i] < lo:
                sc += 10.0 * ((lo - g[i]) / max(lo, 1.0)) ** 2
        return sc

    if free:
        yhi = [bounds[i][1] for i in free]
        ylo = [0.0] * len(free)
        y = [min(yhi[j], max(0.0, x0[i])) or yhi[j] * 0.05
             for j, i in enumerate(free)]
        if _sp_minimize is not None and use_scipy:
            try:
                r = _sp_minimize(obj, y, method="L-BFGS-B",
                                 bounds=list(zip(ylo, yhi)))
                if r.fun < obj(y):
                    y = [float(v) for v in r.x]
            except Exception:
                pass
        y, _ = _pattern_search(obj, y, ylo, yhi, max_evals)
        g = amounts(y)
    else:
        g = amounts([])
    g = [min(bounds[i][1], max(bounds[i][0], round(v, 1)))
         if not bounds[i][2] else v for i, v in enumerate(g)]
    sc, terms = score_amounts(g, vecs, ctx)
    return g, sc, terms


def add_manual(names, db, bounds, grams, ctx, additions):
    """Add ingredients chosen by the user to an optimised recipe and
    re-optimise everything. additions: [(name, min_g, max_g)] - None =
    default bound; min = max fixes the amount. Returns (names, grams,
    score, terms)."""
    n2, b2, x2 = list(names), list(bounds), list(grams)
    for n, lo, hi in additions:
        if n in n2 or n not in db:
            continue
        dlo, dhi = default_bounds(db[n], ctx["kcal_target"],
                                ctx.get("bw"))
        lo = dlo if lo is None else float(lo)
        hi = max(dhi, lo) if hi is None else float(hi)
        hi = max(hi, lo)
        n2.append(n)
        b2.append((lo, hi, lo == hi))
        x2.append(lo)
    g, s, t = optimise(n2, db, b2, x2, ctx)
    return n2, g, s, t


def suggest_additions(names, db, bounds, x0, ctx, candidates, max_add=3,
                      progress=None):
    """Optimise the chosen set, then test each candidate as an addition and
    build a greedy best combination of up to max_add additions. With a
    reference-match objective the amounts and the combination come from
    match_reference() (least squares over the whole candidate list)."""
    # never offer a food that is toxic to dogs (TOXIC_FOODS)
    candidates = not_toxic(candidates, db)
    if ctx.get("ref_match"):
        mb = match_reference(names, db, bounds, x0, ctx, (), 0)
        b0 = optimise(names, db, bounds, x0, ctx)
        base = (mb[1], mb[2], mb[3]) if mb[2] < b0[1] else b0
    else:
        base = optimise(names, db, bounds, x0, ctx)
    # one progress bar over every phase (later phases use upper bounds, so
    # the bar can jump forward but never back)
    n_c, n_ref, n_comb = len(candidates), REFINE_TOP, max_add * 8
    n_match = (max_add * len(_match_pool(names, db, ctx, candidates))
               if ctx.get("ref_match") else 0)
    total = max(1, n_c + n_ref + n_comb + n_match)

    def tick(done, label):
        if progress:
            progress(min(done, total - 1), total, label)
    # screen every candidate with a quick search, then re-optimise the
    # most promising ones fully (5x faster than full searches throughout)
    screened = []
    for idx, c in enumerate(candidates):
        tick(idx, c)
        lo, hi = default_bounds(db[c], ctx["kcal_target"],
                                ctx.get("bw"))
        g, s, t = optimise(names + [c], db, bounds + [(lo, hi, False)],
                           list(base[0]) + [0.0], ctx, **QUICK)
        if g[-1] >= 0.5 and round(s, 3) <= round(base[1], 3):
            screened.append((s, c, g))
    # equal scores: prefer the higher rating when choosing what to refine
    screened.sort(key=lambda r: rank_key(
        r[0], recipe_rating(names + [r[1]], r[2], db, ctx)[0]))
    singles = []
    r_base = recipe_rating(names, base[0], db, ctx)[0]
    for k_, (s0, c, g0) in enumerate(screened[:REFINE_TOP]):
        tick(n_c + k_, "refining " + c)
        lo, hi = default_bounds(db[c], ctx["kcal_target"],
                                ctx.get("bw"))
        g, s, t = optimise(names + [c], db, bounds + [(lo, hi, False)],
                           g0, ctx)
        if g[-1] >= 0.5 and improves(
                s, base[1], recipe_rating(names + [c], g, db, ctx)[0],
                r_base):
            singles.append((c, g, s, t))
    singles.sort(key=lambda r: rank_key(
        r[2], recipe_rating(names + [r[0]], r[1], db, ctx)[0]))

    cur_n, cur_b, cur_g, cur_s, cur_t = (list(names), list(bounds),
                                         list(base[0]), base[1], base[2])
    added = []
    pool = [r[0] for r in singles[:8]]
    for step_ in range(max_add):
        best = None
        for j_, c in enumerate(pool):
            if c in cur_n:
                continue
            tick(n_c + n_ref + step_ * 8 + j_, "combining + " + c)
            lo, hi = default_bounds(db[c], ctx["kcal_target"],
                                ctx.get("bw"))
            g, s, t = optimise(cur_n + [c], db, cur_b + [(lo, hi, False)],
                               cur_g + [0.0], ctx, **QUICK)
            if g[-1] >= 0.5 and (best is None or rank_key(
                    s, recipe_rating(cur_n + [c], g, db, ctx)[0]) <
                    rank_key(best[2], recipe_rating(cur_n + [best[0]],
                                                    best[1], db, ctx)[0])):
                best = (c, g, s, t)
        if best is None or not improves(
                best[2], cur_s,
                recipe_rating(cur_n + [best[0]], best[1], db, ctx)[0],
                recipe_rating(cur_n, cur_g, db, ctx)[0]):
            break
        lo, hi = default_bounds(db[best[0]], ctx["kcal_target"],
                                ctx.get("bw"))
        cur_n, cur_b = cur_n + [best[0]], cur_b + [(lo, hi, False)]
        cur_g, cur_s, cur_t = best[1], best[2], best[3]
        added.append(best[0])
    if added:                            # full search for the final mix
        g, sc, t = optimise(cur_n, db, cur_b, cur_g, ctx)
        if sc <= cur_s:
            cur_g, cur_s, cur_t = g, sc, t
    if ctx.get("ref_match"):
        off = n_c + n_ref + n_comb
        tick(off, "matching the reference diet")
        mr = match_reference(
            names, db, bounds, list(base[0]), ctx, candidates, max_add,
            lambda i, t_, c: tick(off + i, "matching reference: + " + c))
        if mr[2] < cur_s:
            cur_n, cur_g, cur_s, cur_t, added = mr
    return base, singles, (cur_n, cur_g, cur_s, cur_t, added)


def _lsq_match(names, db, bounds, x0, ctx, lower_active=()):
    """Bounded linear least squares for the reference-match objective
    (energy fixed at the target, so per-1000 kcal values are linear in the
    grams). Returns (grams, cost) or None without scipy."""
    if _sp_lsq is None:
        return None
    rm = ctx["ref_match"]
    tgt = ctx["kcal_target"]
    vecs = [_vec(db[n]) for n in names]
    free = [i for i, (lo, hi, lk) in enumerate(bounds) if not lk]
    if not free:
        return None
    fixed = [i for i in range(len(names)) if i not in free]
    rows, rhs = [], []

    def add_row(coef, target, w):
        r_ = [coef[i] * w for i in free]
        fx = sum(coef[i] * x0[i] for i in fixed)
        rows.append(r_)
        rhs.append((target - fx) * w)
    kc = [(v[KI["kcal"]] or 0.0) / 100.0 for v in vecs]
    add_row(kc, tgt, 30.0 / tgt)                       # energy: strong
    if ctx.get("max_g"):
        pass                                           # checked afterwards
    for k, (rv, lower_only) in rm["targets"].items():
        if rv <= 0 or (lower_only and k not in lower_active):
            continue
        w = REF_MATCH_W.get(k, 0.5 if k in EXT_KEYS else 1.0)
        if lower_only:
            w *= REF_LOWER_W
        coef = [((v[KI[k]] or 0.0) / 100.0) * 1000.0 / tgt for v in vecs]
        add_row(coef, rv, w ** 0.5 / rv)
    A = _np.array(rows, dtype=float)
    b = _np.array(rhs, dtype=float)
    lo = _np.array([bounds[i][0] for i in free], dtype=float)
    hi = _np.array([max(bounds[i][1], bounds[i][0] + 1e-9) for i in free],
                   dtype=float)
    try:
        r = _sp_lsq(A, b, bounds=(lo, hi), method="bvls")
    except Exception:
        try:
            r = _sp_lsq(A, b, bounds=(lo, hi))
        except Exception:
            return None
    g = list(x0)
    for j, i in enumerate(free):
        g[i] = float(r.x[j])
    for i in fixed:
        g[i] = x0[i] if bounds[i][2] else 0.0
    return g, float(r.cost)


MATCH_REFINE_TOP = 8   # reference match: candidates fully solved per step


def _match_pool(names, db, ctx, candidates):
    """Foods match_reference() tries: not in the recipe, not binders, with
    data for the reference's main nutrients."""
    need = [k for k, (rv, lw) in ctx["ref_match"]["targets"].items()
            if not lw]
    return [c for c in candidates if c not in names and c in db
            and db[c]["category"] != "binder"
            and db[c]["per100g"]["kcal"] is not None
            and all(value(db[c], k) is not None for k in need)]


def match_reference(names, db, bounds, x0, ctx, candidates=(), max_add=3,
                    progress=None):
    """Recipe as close as possible to ctx['ref_match'] (from
    reference_context): least-squares amounts for the current ingredients,
    then forward selection of up to max_add library foods (each step tries
    every candidate), each result polished with optimise(). Returns
    (names, grams, score, terms, added)."""
    # never offer a food that is toxic to dogs (TOXIC_FOODS)
    candidates = not_toxic(candidates, db)
    def solve(nn, bb, xx):
        if _sp_lsq is None:
            return optimise(nn, db, bb, xx, ctx)
        res = lsq(nn, bb, xx)
        return polish(nn, bb, xx, res)

    def lsq(nn, bb, xx):
        if _sp_lsq is None:
            return None
        active = set()
        res = _lsq_match(nn, db, bb, xx, ctx)
        for _ in range(3):              # switch on violated minimums
            if res is None:
                break
            _, per, _ = per1000_from(res[0], [_vec(db[n]) for n in nn])
            viol = {k for k, (rv, lw) in ctx["ref_match"]["targets"].items()
                    if lw and per[k] < rv} - active
            if not viol:
                break
            active |= viol
            res = _lsq_match(nn, db, bb, xx, ctx, active)
        return res

    def rounded(nn, bb, res):
        g2 = [min(bb[i][1], max(bb[i][0], round(v, 1)))
              if not bb[i][2] else v for i, v in enumerate(res[0])]
        s2, t2 = score_amounts(g2, [_vec(db[n]) for n in nn], ctx)
        return g2, s2, t2

    def polish(nn, bb, xx, res):
        start = res[0] if res else xx
        g1 = optimise(nn, db, bb, start, ctx)
        if res:
            r2 = rounded(nn, bb, res)
            if r2[1] < g1[1]:
                return r2
        return g1

    def quick(nn, bb, xx):
        """Cheap screening fit: least-squares amounts, or a short search
        without scipy. Returns (grams, score, terms, lsq result)."""
        res = lsq(nn, bb, xx)
        if res is None:
            return optimise(nn, db, bb, xx, ctx, **QUICK) + (None,)
        return rounded(nn, bb, res) + (res,)
    cur_n, cur_b = list(names), list(bounds)
    g, sc, t = solve(cur_n, cur_b, list(x0))
    added = []
    pool = _match_pool(cur_n, db, ctx, candidates)
    for step in range(max_add):
        # screen every candidate cheaply, then fully solve the best few
        screened = []
        for j, c in enumerate(pool):
            if c in cur_n:
                continue
            if progress:
                progress(step * len(pool) + j, max_add * len(pool), c)
            lo, hi = default_bounds(db[c], ctx["kcal_target"],
                                ctx.get("bw"))
            bb = cur_b + [(lo, hi, False)]
            q = quick(cur_n + [c], bb, g + [0.0])
            screened.append((q[1], c, bb, q))
        screened.sort(key=lambda r_: r_[0])
        best = None
        for _, c, bb, q in screened[:MATCH_REFINE_TOP]:
            r = polish(cur_n + [c], bb, g + [0.0], q[3]) \
                if q[3] is not None else \
                optimise(cur_n + [c], db, bb, q[0], ctx)
            if r[0][-1] >= 0.5 and (best is None or r[1] < best[1][1]):
                best = (c, r, bb[-1])
        if best is None or best[1][1] > sc * 0.98:
            break
        c, (g, sc, t), b_ = best
        cur_n.append(c)
        cur_b.append(b_)
        added.append(c)
    return cur_n, g, sc, t, added


# ---- Rating: a 0-100 tie-breaker for recipes with the same score --------
# The score only counts problems (0 = every target met). The rating rewards
# how WELL a recipe meets them, so equal-score recipes can be ranked:
#   phosphorus  low within the renal range (lower = better, down to its min)
#   protein     close to the stage aim
#   coverage    share of AAFCO minimums met (fat, Ca, Mg, vitamins; extended
#               nutrients too when on) - also those the score is told to ignore
#   data        share of nutrients with no unknown ingredient values
#   oxalate     low oxalate
#   balance     sodium/potassium/EPA+DHA away from the range edges, Ca:P
#               near the middle of its range
RATING_W = {"phosphorus": 25, "coverage": 25, "protein": 10, "data": 15,
            "oxalate": 15, "balance": 10}
RATING_LABELS = {"phosphorus": "Phosphorus low", "coverage":
                 "Minimums covered", "protein": "Protein near aim",
                 "data": "Data complete", "oxalate": "Oxalate low",
                 "balance": "Na/K/EPA/Ca:P balance"}


def recipe_rating(names, grams, db, ctx):
    """(rating 0-100, {part: 0-1}) - see RATING_W."""
    vecs = [_vec(db[n]) for n in names]
    kcal, per, _ = per1000_from(grams, vecs)
    if kcal <= 0:
        return 0.0, {}
    unk = _unknown(grams, vecs)
    R = get_ranges(ctx)
    aims = ctx.get("aims") or {}
    renal = ctx.get("renal", True)
    clip = lambda x: max(0.0, min(1.0, x))
    parts = {}
    lo, hi = R["p"]
    p = max(0.0, per["p"] - per["p_bind"])
    parts["phosphorus"] = clip(1 - (p - lo) / (hi - lo)) if renal else \
        clip(1 - max(0.0, p - AAFCO["p"]) / AAFCO["p"])
    a = aims.get("protein") or sum(R["protein"]) / 2
    parts["protein"] = clip(1 - abs(per["protein"] - a) / a)
    keys = list(MICROS + VITAMINS) + ([k for k in EXT_KEYS if k in AAFCO]
                                      if ctx.get("extended") else [])
    keys = [k for k in keys if k in AAFCO]
    parts["coverage"] = sum(min(1.0, per[k] / AAFCO[k]) for k in keys) \
        / len(keys)
    scored = [k for k in BASE_KEYS + (EXT_KEYS if ctx.get("extended")
                                      else [])
              if k not in ("base_meq", "p_bind")]
    parts["data"] = 1 - sum(1 for k in scored if k in unk) / len(scored)
    lim = R.get("ox_max", OXALATE_MAX)
    parts["oxalate"] = clip(1 - per["oxalate"] / (2 * lim))
    bal = []
    for k in ("na", "k", "epa_dha"):
        lo_, hi_ = R[k]
        if hi_ > lo_:
            x = (per[k] - lo_) / (hi_ - lo_)          # 0..1 inside range
            bal.append(clip(1 - abs(x - 0.5) * 2) ** 0.5 if 0 <= x <= 1
                       else 0.0)
    if per["p"] > 0:
        lo_, hi_ = R["ca_p"]
        x = (per["ca"] / per["p"] - lo_) / (hi_ - lo_)
        bal.append(clip(1 - abs(x - 0.5) * 2) ** 0.5 if 0 <= x <= 1
                   else 0.0)
    parts["balance"] = sum(bal) / len(bal) if bal else 0.0
    tot = sum(RATING_W.values())
    return round(sum(RATING_W[k] * parts[k] for k in RATING_W) / tot * 100,
                 1), parts


def improves(s_new, s_old, r_new=None, r_old=None):
    """A real improvement: score >= 2 % AND >= 0.001 lower, or the same
    score (to 3 decimals) with a rating at least 1 point higher."""
    if s_new < s_old * 0.98 and s_old - s_new >= 1e-3:
        return True
    return (r_new is not None and r_old is not None and
            round(s_new, 3) <= round(s_old, 3) and r_new >= r_old + 1.0)


def score_change(s_new, s_old):
    """'(-35%)' for a real score change, '(same score)' when both are ~0."""
    if s_old < 1e-3 or abs(s_old - s_new) < 1e-3:
        return "(same score)"
    return f"({(s_new / s_old - 1) * 100:+.0f}%)"


def rank_key(score, rating):
    """Sort key: score first (rounded, so tiny differences tie), then the
    higher rating."""
    return (round(score, 3), -rating)


def _short(n):
    for a, b in ((" (unenriched)", ""), (", boiled", ""), (", raw weight", ""),
                 (", raw", ""),
                 (", cooked", ""), (" (vegan omega-3)", ""),
                 (" (calcium-set)", ""), (" (salmon)", "")):
        n = n.replace(a, b)
    return n.split(" (")[0]


def describe_change(old_n, old_g, new_n, new_g, top=3):
    """Short text of how a recipe differs from the current one: foods
    added, removed (or cut to ~0) and big amount changes."""
    old = dict(zip(old_n, old_g))
    new = dict(zip(new_n, new_g))
    parts = [f"+ {_short(n)} {new[n]:.0f} g" for n in new_n
             if old.get(n, 0) < 0.5 and new[n] >= 0.5]
    parts += [f"− {_short(n)}" for n in old_n
              if old[n] >= 0.5 and new.get(n, 0) < 0.5]
    big = []
    for n in new_n:
        if n in old and old[n] >= 0.5 and new[n] >= 0.5:
            d = new[n] - old[n]
            if abs(d) >= max(10.0, 0.4 * old[n]):
                big.append((abs(d), f"{_short(n)} {old[n]:.0f}→{new[n]:.0f} g"))
    big.sort(reverse=True)
    parts += [t for _, t in big[:top]]
    return " · ".join(parts) or "small amount changes"


OPTION_KINDS = ("Combination", "Swap", "Add", "Remove", "Amounts only")


def optimiser_options(r, db):
    """All optimiser results as one list of options, best first (score,
    then rating). r: dict with ctx, names, x0, before, base, singles, combo,
    subs, rems. Each option: kind, change, names, grams, score, terms,
    rating, why, best. Also returns the current recipe as a baseline."""
    ctx = r["ctx"]
    c0 = {k: v for k, v in ctx.items() if k != "ref_match"}
    names, x0 = list(r["names"]), list(r["x0"])
    vecs = [_vec(db[n]) for n in names]
    s_cur, t_cur = score_amounts(x0, vecs, ctx)
    current = {"kind": "Current", "change": "(as it is now)", "names": names,
               "grams": x0, "score": s_cur, "terms": t_cur,
               "rating": recipe_rating(names, x0, db, c0)[0], "why": ""}
    raw = []
    g, sc, t = r["base"]
    raw.append(("Amounts only", names, g, sc, t))
    combo = r.get("combo")
    singles = r.get("singles") or []
    if combo and combo[4] and not (len(combo[4]) == 1 and
                                   combo[4][0] in [x[0] for x in singles]):
        raw.append(("Combination", combo[0], combo[1], combo[2], combo[3]))
    raw += [("Add", names + [c], gg, s_, tt) for c, gg, s_, tt in singles[:10]]
    raw += [("Swap", nn, gg, s_, tt)
            for o, n, nn, gg, s_, tt in (r.get("subs") or [])[:10]]
    raw += [("Remove", nn, gg, s_, tt)
            for rn, nn, gg, s_, tt in (r.get("rems") or [])[:10]]
    opts, seen = [], set()
    for kind, nn, gg, s_, tt in raw:
        change = describe_change(names, x0, nn, gg)
        sig = (change, round(s_, 3))        # same visible change & score
        if sig in seen:
            continue
        seen.add(sig)
        why = ", ".join(improvement_reasons(t_cur, tt)) or "–"
        opts.append({"kind": kind, "names": list(nn), "grams": list(gg),
                     "score": s_, "terms": tt,
                     "rating": recipe_rating(nn, gg, db, c0)[0],
                     "change": change, "why": why, "best": False})
    opts.sort(key=lambda o: rank_key(o["score"], o["rating"]))
    if opts:
        opts[0]["best"] = True
    return current, opts


QUICK = {"use_scipy": False, "max_evals": 800}   # screening searches
REFINE_TOP = 15      # best screened candidates re-optimised fully


def suggest_removals(names, db, bounds, base, ctx, progress=None,
                     tolerance=0.01):
    """Remove each free (unlocked) ingredient in turn and re-optimise the
    rest. Returns [(removed, names, grams, score, terms)] where the score
    improves or gets at most `tolerance` (1 %) worse - i.e. the ingredient
    is not needed - best first."""
    g0, s0, _ = base
    out = []
    idx = [i for i, n in enumerate(names)
           if not bounds[i][2] and db[n]["category"] != "binder"]
    if len(names) < 2:
        return out
    for j, i in enumerate(idx):
        if progress:
            progress(j, len(idx), names[i])
        nn = names[:i] + names[i + 1:]
        bb = bounds[:i] + bounds[i + 1:]
        x0 = list(g0[:i]) + list(g0[i + 1:])
        g, sc, t = optimise(nn, db, bb, x0, ctx)
        if sc <= s0 * (1 + tolerance) + 1e-6:
            out.append((names[i], nn, g, sc, t))
    out.sort(key=lambda r: r[3])
    return out


def remove_and_add(names, db, bounds, grams, ctx, remove=(), additions=()):
    """Remove ingredients (and optionally add others, see add_manual) and
    re-optimise. Returns (names, grams, score, terms)."""
    keep = [i for i, n in enumerate(names) if n not in set(remove)]
    n2 = [names[i] for i in keep]
    b2 = [bounds[i] for i in keep]
    g2 = [grams[i] for i in keep]
    if additions:
        return add_manual(n2, db, b2, g2, ctx, additions)
    g, sc, t = optimise(n2, db, b2, g2, ctx)
    return n2, g, sc, t


def suggest_substitutions(names, db, bounds, base, ctx, candidates,
                          progress=None, same_role=True):
    """Swap each free (unlocked) ingredient of the optimised recipe for each
    candidate of the same role (or any role), re-optimising all amounts.
    base = optimise(...) result. Returns [(old, new, names, grams, score,
    terms)] that improve the score by >= 2 %, best first (best swap per
    old/new pair)."""
    # never offer a food that is toxic to dogs (TOXIC_FOODS)
    candidates = not_toxic(candidates, db)
    g0, s0, _ = base
    jobs = []
    for i, n in enumerate(names):
        if bounds[i][2] or db[n]["category"] == "binder":
            continue
        r = ingredient_role(db[n])
        for c in candidates:
            if c in names or c not in db:
                continue
            if same_role and ingredient_role(db[c]) != r:
                continue
            jobs.append((i, n, c))
    screened = []
    for j, (i, n, c) in enumerate(jobs):
        if progress:
            progress(j, len(jobs), f"{n} → {c}")
        lo, hi = default_bounds(db[c], ctx["kcal_target"],
                                ctx.get("bw"))
        nn = names[:i] + [c] + names[i + 1:]
        bb = bounds[:i] + [(lo, hi, False)] + bounds[i + 1:]
        x0 = list(g0[:i]) + [max(lo, 0.0)] + list(g0[i + 1:])
        g, sc, t = optimise(nn, db, bb, x0, ctx, **QUICK)
        if round(sc, 3) <= round(s0, 3) and g[i] >= 0.5:
            screened.append((sc, i, n, c, nn, bb, g))
    screened.sort(key=lambda r: rank_key(
        r[0], recipe_rating(r[4], r[6], db, ctx)[0]))
    r0 = recipe_rating(names, g0, db, ctx)[0]
    out = []
    for _, i, n, c, nn, bb, gq in screened[:REFINE_TOP]:
        g, sc, t = optimise(nn, db, bb, gq, ctx)
        if g[i] >= 0.5 and improves(sc, s0,
                                    recipe_rating(nn, g, db, ctx)[0], r0):
            out.append((n, c, nn, g, sc, t))
    out.sort(key=lambda r: rank_key(r[4], recipe_rating(r[2], r[3], db,
                                                          ctx)[0]))
    return out


MAX_BASES = 1200     # generator: above this, protein/starch pairs are screened
PAIR_KEEP = 3        # best starches kept per protein after screening
ROLES = ("protein", "starch", "veg", "oil", "supplement", "complete",
         "other", "binder")


def ingredient_role(item):
    """Heuristic role from category and macronutrient energy split."""
    if item.get("role") in ROLES:
        return item["role"]
    v = item["per100g"]
    kcal = v["kcal"] or 0.0
    if item["category"] == "binder":
        return "binder"
    if item["category"] == "supplement" and kcal < 800:
        return "supplement"
    if kcal >= 800 or (v["fat"] or 0) >= 80:
        return "oil"
    if item["category"] == "commercial food":
        return "complete"
    if kcal <= 0:
        return "other"
    prot = (v["protein"] or 0) * 4 / kcal
    dcarb = max(0.0, (v["carb"] or 0) - (v["fibre"] or 0)) * 4 / kcal
    # protein foods: >=30% of energy from protein AND a real amount of it
    # (silken tofu 4.8 g/100 g = protein; spinach 3 g, broccoli 2.4 g = veg)
    if prot >= 0.30 and (kcal >= 60 or (v["protein"] or 0) >= 4):
        return "protein"
    if kcal >= 75 and dcarb >= 0.60:
        return "starch"
    if kcal < 75:
        return "veg"
    return "other"


def _family(name):
    """Food family: 'Egg, whole, raw' / 'Egg yolk' -> 'egg'."""
    return name.split(",")[0].split("(")[0].split()[0].lower()


UNLIMITED_CAP = 20     # safety cap on items in an "unlimited" recipe


# home-made recipes saved as one food: biscuits ('treat') and meals
# ('custom'); never suggested by the generators / optimiser - used only
# when forced (Always include) or in the fixed base
COMPOSITE_CATS = ("treat", "custom")

# ------------------------------------------------------------ toxic foods
# Foods toxic to dogs, from Kovalkovičová N, Šutiaková I, Pistl J, Šutiak V.
# "Some food toxic for pets". Interdiscip Toxicol 2009;2(3):169-176
# (PMC2984110). Matched on the food's NAME (lower case). "toxic": never
# offered by the generator / optimiser and flagged in every assessment;
# "caution": allowed, with a warning. (pattern, exceptions, level, text)
TOXIC_REF = ("Kovalkovičová et al., Some food toxic for pets, Interdiscip "
             "Toxicol 2009 (PMC2984110)")
TOXIC_FOODS = [
    (r"chocolate|cocoa|cacao", None, "toxic",
     "chocolate/cocoa – theobromine and caffeine (vomiting, arrhythmias, "
     "tremors, seizures)"),
    (r"coffee|caffeine|\btea\b|\bcola\b|guarana|energy drink", None, "toxic",
     "caffeine (methylxanthine, like chocolate)"),
    (r"grape|raisin|sultana|currant", r"grapeseed|grape seed|black ?currant|"
     r"red ?currant|white ?currant", "toxic",
     "grapes/raisins/sultanas – acute kidney failure, any dose (especially "
     "dangerous in kidney disease)"),
    (r"onion|shallot|leek|chive|scallion|allium", None, "toxic",
     "onion family – damages red blood cells (Heinz-body anaemia)"),
    (r"garlic", None, "toxic",
     "garlic – damages red blood cells (Heinz bodies, anaemia)"),
    (r"avocado", None, "toxic",
     "avocado – persin (vomiting, diarrhoea, fluid around heart and lungs)"),
    (r"macadamia", None, "toxic",
     "macadamia nuts – weakness, hind-limb paralysis, tremors, fever"),
    (r"xylitol|birch sugar", None, "toxic",
     "xylitol – insulin release, low blood sugar, liver failure"),
    (r"alcohol|ethanol|\bbeer\b|\bwine\b|liqueur|\bhops?\b", r"vinegar|"
     r"sugar alcohol", "toxic",
     "alcohol/hops – dogs cannot tolerate even small amounts"),
    (r"bread dough|pizza dough|yeast dough|fresh yeast|baker'?s yeast|"
     r"active dry yeast|instant yeast", None, "toxic",
     "raw yeast dough – expands in the stomach and makes alcohol"),
    # not in the reference paper: a well-known toxic plant, easily confused
    # with sweet chestnuts
    (r"horse ?chestnut|conker|buckeye|aesculus", None, "toxic",
     "horse chestnuts / conkers – aesculin and saponins (vomiting, "
     "diarrhoea, gut blockage); sweet chestnuts are fine"),
    (r"rhubarb", None, "toxic",
     "rhubarb – toxic (and very high in oxalate)"),
    (r"green tomato|tomato (leaves|plant|stem)", None, "toxic",
     "green tomatoes and tomato plants – solanine"),
    (r"potato", r"sweet potato|boiled|baked|steamed|mashed|cooked|starch|"
     r"protein|flour", "caution",
     "potato – feed only cooked and peeled; raw or green potato is toxic"),
    (r"tomato", r"green tomato", "caution",
     "tomato – ripe flesh only; green tomatoes, leaves and stems are toxic"),
    (r"walnut", None, "caution",
     "walnuts – may trigger pancreatitis (mouldy walnuts are toxic)"),
    (r"peanut", None, "caution",
     "peanuts – possible allergy; peanut butter must be xylitol-free"),
    (r"persimmon", None, "caution",
     "persimmon – listed as toxic for pets; seeds and pits can block the "
     "gut"),
]


def toxic_check(name):
    """[(level, text)] for a food name ('toxic' first), [] if none."""
    n = (name or "").lower()
    out = []
    for pat, exc, level, text in TOXIC_FOODS:
        if re.search(pat, n) and not (exc and re.search(exc, n)):
            out.append((level, text))
    return sorted(out, key=lambda x: x[0] != "toxic")


def is_toxic(name):
    return any(lv == "toxic" for lv, _ in toxic_check(name))


def not_toxic(names, db=None):
    """names (list or {name: value}) without the foods toxic to dogs."""
    if names is None:
        return None
    if isinstance(names, dict):
        return {n: v for n, v in names.items() if not is_toxic(n)}
    return [n for n in names if not is_toxic(n)]


def toxic_warning(name):
    """One line for a message box / toast, or '' when the food is fine."""
    hits = toxic_check(name)
    if not hits:
        return ""
    lv, _ = hits[0]
    head = ("TOXIC FOR DOGS – do not feed" if lv == "toxic"
            else "Caution for dogs")
    return f"⚠ {name}: {head}: " + "; ".join(t for _, t in hits) + "."


def toxic_foods_in(names):
    """[(name, level, text)] for the foods in `names` that match."""
    return [(n, lv, t) for n in names for lv, t in toxic_check(n)[:1]]


# ------------------------------------------------------------ units
# Amounts are also shown in kitchen units: a count for foods that come in
# pieces (eggs, a tray, a chew) and spoons / cups for foods measured by
# volume. Volume is converted with grams per US cup (240 ml; 1 tbsp =
# 1/16 cup = 15 ml, 1 tsp = 1/48 cup = 5 ml) - approximate household
# weights (USDA household measures; cooked foods as they are measured,
# e.g. chopped or mashed). Foods not listed (and not oils) show no unit.
UNITS_NOTE = ("approximate: 1 egg ≈ 50 g without shell (UK medium / US "
              "large), egg white ≈ 33 g, yolk ≈ 17 g; cup = 240 ml, tbsp = "
              "15 ml, tsp = 5 ml; oils ≈ 13.6 g per tbsp")
# count units: (pattern on the lower-case name, exceptions, grams each,
# singular, plural); the first match wins
PIECE_UNITS = [
    (r"egg yolk|yolk", None, 17.0, "egg yolk", "egg yolks"),
    (r"egg white|albumen", None, 33.0, "egg white", "egg whites"),
    (r"\beggs?\b", r"eggshell|egg ?shell|eggplant|egg-free|egg free|"
     r"egg replacer", 50.0, "egg", "eggs"),
    (r"\((\d+(?:\.\d+)?) g tray\)", None, None, "tray", "trays"),
    (r"chew\b.*?\((\d+(?:\.\d+)?) g\)", None, None, "chew", "chews"),
    (r"\((\d+(?:\.\d+)?) g\)", r"tofu", None, "piece", "pieces"),
    (r"tofu\b.*?(\d+(?:\.\d+)?) g\)", None, None, "block", "blocks"),
]
# grams per US cup (240 ml) by food name; oils default to 218 g
CUP_G = {
    "Rice, white, boiled (unenriched)": 158, "Rice, brown, boiled": 195,
    "Rice, white, raw (dry, unenriched)": 185, "Quinoa, boiled": 185,
    "Couscous, boiled": 157, "Millet, boiled": 174, "Buckwheat, boiled": 168,
    "Pearl barley, boiled": 157, "Pasta, boiled (unenriched)": 140,
    "Rice noodles, boiled": 176, "Oats, rolled, dry": 81,
    "Wheat flour, white, plain": 125, "Rice flour, white": 158,
    "Chickpea flour (besan)": 92, "Cornflour (maize starch)": 128,
    "Arrowroot flour": 128,
    "Lentils, boiled": 198, "Chickpeas, boiled": 164,
    "Haricot beans, boiled": 182, "Butter (lima) beans, boiled": 188,
    "Soya beans, boiled": 172, "Split peas, boiled": 196,
    "Edamame, boiled": 155, "Peas, green, boiled": 160, "Natto": 175,
    "Broccoli, boiled": 156, "Carrot, boiled": 156, "Carrot, raw": 128,
    "Popcorn, air-popped (plain)": 8,
    "Chestnuts, roasted (sweet, peeled)": 143,
    "Kale, boiled": 118, "Cavolo nero (Tuscan kale), boiled": 118,
    "Kabocha squash, boiled": 205, "Crown Prince squash, boiled": 205,
    "Cauliflower, boiled": 124, "Green beans, boiled": 125,
    "Spinach, boiled": 180, "Cabbage, boiled": 150,
    "Courgette, boiled": 180, "Pumpkin, boiled": 245,
    "Butternut squash, boiled": 205, "Sweet potato, boiled, no skin": 328,
    "Potato, boiled, no skin": 156, "Swede, boiled": 170,
    "Turnip, boiled": 156, "Parsnip, boiled": 156, "Beetroot, boiled": 170,
    "Asparagus, boiled": 180, "Brussels sprouts, boiled": 156,
    "Mushrooms, white (button), boiled": 156,
    "Pak choi (bok choy), steamed": 170, "Okra, boiled": 160,
    "Apple, peeled, raw": 110, "Banana": 150, "Bean sprouts, raw": 104,
    "Mung bean sprouts, boiled": 124, "Red pepper (capsicum), raw": 149,
    "Cucumber, peeled, raw": 133, "Celery, raw": 101,
    "Lettuce, cos, raw": 47, "Swiss chard (silverbeet), boiled": 175,
    "Mangetout (snow peas), boiled": 160,
    "Daikon (white radish), boiled": 147,
    "Natural yoghurt (~3% fat)": 245, "Cottage cheese": 210,
    "Ricotta": 246, "Soy milk, unsweetened": 243,
    "Tahini (sesame paste, hulled, roasted)": 240,
    "Peanut butter, no added salt or sugar": 258,
    "Salt (sodium chloride)": 288, "Sodium bicarbonate": 220,
}
OIL_CUP_G = 218.0


def _num_text(k):
    return f"{k:.1f}".rstrip("0").rstrip(".")


def household_units(name, grams):
    """The amount in kitchen units – '1.2 eggs', '0.5 tray', '2 tsp',
    '1.5 tbsp', '0.8 cup' – or '' when the food has no unit."""
    try:
        g = float(grams)
    except (TypeError, ValueError):
        return ""
    if g <= 0:
        return ""
    n_ = (name or "").lower()
    for pat, exc, size, one, many in PIECE_UNITS:
        m = re.search(pat, n_)
        if m and not (exc and re.search(exc, n_)):
            size = size or float(m.group(1))
            k = g / size
            if k < 0.05:
                return f"<0.1 {one}"
            t = _num_text(k)
            return f"{t} {one if t == '1' else many}"
    cup = CUP_G.get(name)
    if cup is None and re.search(r"\boil\b", n_):
        cup = OIL_CUP_G
    if not cup:
        return ""
    if g >= cup / 4:
        t = _num_text(g / cup)
        return f"{t} cup{'' if t == '1' else 's'}"
    if g >= cup / 16:
        return f"{_num_text(g / (cup / 16))} tbsp"
    k = g / (cup / 48)
    return "<0.1 tsp" if k < 0.05 else f"{_num_text(k)} tsp"


def units_note(name, grams):
    """' (1.2 eggs)' / ' (2 tsp)' after a gram amount, else ''."""
    u = household_units(name, grams)
    return f" ({u})" if u else ""


def merge_duplicates(rows):
    """[(name, grams)] with each food once (repeated foods' grams added
    together), in first-seen order."""
    out = {}
    for n, g in rows:
        out[n] = out.get(n, 0) + g
    return [(n, g) for n, g in out.items()]


def generate_recipes(db, pool, ctx, n_recipes=5, max_ing=6, fixed=(),
                     progress=None, cancelled=lambda: False, n_veg=2,
                     veg_max_uses=2, veg_min_g=None, forced=None,
                     max_extra=3, veg_max=None, max_each=None,
                     unlimited=False):
    """Build balanced recipes from scratch.
    Vegetables: at least n_veg (min) and at most veg_max (default = n_veg).
    Stage 1: every protein x starch x vegetable base (amounts optimised);
             with a minimum of 0 the base may also have no vegetable.
    Stage 2: best bases get vegetables added up to the minimum (forced, for
             variety), then grow greedily with oils, supplements and other
             foods (vegetables only up to the maximum) up to max_ing.
    Variety: protein families round-robin, at most 2 recipes per protein
    family, each vegetable in at most veg_max_uses recipes, every vegetable
    kept at >= veg_min_g grams.
    max_ing counts FOODS only; salt, supplements and oils are extras on top,
    up to max_extra per recipe (so e.g. salt is never crowded out).
    fixed: [(name, grams)] always included at locked amounts (e.g. kibble).
    forced: {name: min_grams} always included, amounts optimised (>= min).
            A forced protein/starch/vegetable fills that role in the base.
    max_each: {name: max_grams} upper limit for that ingredient whenever it
              is used (wins over a forced minimum or the vegetable minimum).
    unlimited: no limit on the number of foods, extras or vegetables, and
              extra proteins may be added too; foods are added while the
              score improves (>= 3 %) or stays the same and the rating
              rises by >= 1 point (safety cap UNLIMITED_CAP items).
    Returns up to n_recipes distinct (names, grams, score, terms), best first.
    """
    # never offer a food that is toxic to dogs (TOXIC_FOODS)
    pool, forced = not_toxic(pool, db), not_toxic(forced, db)
    if unlimited:
        max_ing = max_extra = UNLIMITED_CAP
        veg_max = UNLIMITED_CAP
    fixed = merge_duplicates(fixed)     # a food is never listed twice
    pool = [n for n in pool if n in (forced or {}) or n in dict(fixed)
            or not (baking_only(db[n])
                    or db[n]["category"] in COMPOSITE_CATS)]
    forced = {n: m for n, m in (forced or {}).items()
              if n in db and n not in [f for f, _ in fixed]}
    max_each = {n: m for n, m in (max_each or {}).items() if m is not None}
    fx_names = [n for n, _ in fixed]
    fx_g = [g for _, g in fixed]
    fx_b = [(g, g, True) for g in fx_g]
    nfx = len(fx_names)
    fo_names = list(forced)
    base_names = fx_names + fo_names    # in every recipe, in this order
    nb = len(base_names)
    tgt = ctx["kcal_target"]
    roles = {n: ingredient_role(db[n]) for n in pool}
    for n in base_names:
        roles.setdefault(n, ingredient_role(db[n]))
    by = {r: [n for n in pool if roles[n] == r and n not in base_names]
          for r in ROLES}
    filled = {roles[n] for n in fo_names}        # roles covered by forced
    veg_min = max(0, int(n_veg))
    veg_max = veg_min if veg_max is None else max(veg_min, int(veg_max))
    # base vegetable slot: none if max is 0; optional if min is 0
    groups = [(by[r] + [None] if r == "veg" and veg_min == 0 else by[r])
              for r in ("protein", "starch", "veg")
              if by[r] and r not in filled and (r != "veg" or veg_max > 0)]
    if not groups and not fo_names:
        groups = [[n for n in pool if n not in base_names
                   and roles[n] not in ("binder", "supplement")]]
    def bnd(n):
        lo, hi = default_bounds(db[n], tgt, ctx.get("bw"))
        if roles.get(n) == "veg" and veg_min_g:
            lo = min(veg_min_g, hi)
        if n in forced:
            dflt = 0.5 if roles.get(n) in ("oil", "supplement") else 5.0
            lo = max(lo, forced[n] or dflt)
            hi = max(hi, lo)
        cap = max_each.get(n)
        if cap is not None:
            hi = max(0.0, float(cap))
            lo = min(lo, hi)
        return (lo, hi, False)

    fo_b = [bnd(n) for n in fo_names]
    fo_x0 = [max(b[0], 1.0) for b in fo_b]

    def vegs(names, grams=None, variety=False):
        """Vegetables in a recipe (forced ones count towards the min/max but not
        towards the variety caps)."""
        start = nb if variety else nfx
        return [n for i, n in enumerate(names) if i >= start and
                roles.get(n) == "veg" and (grams is None or grams[i] >= 2)]

    # ---- stage 1 (a large library is pre-screened: with more than
    #      MAX_BASES combinations, every pair of the first two groups -
    #      protein x starch - is tried alone and only the best PAIR_KEEP
    #      partners of each first-group food go on to get a vegetable)
    def _opt(names):
        extra = names[nb:]
        return optimise(names, db, fx_b + fo_b + [bnd(n) for n in extra],
                        fx_g + fo_x0 + [0.0] * len(extra), ctx,
                        use_scipy=False, max_evals=1500)

    total = 1
    for grp in groups:
        total *= len(grp)
    if total > MAX_BASES and len(groups) >= 3:
        pairs = [(a, b) for a in groups[0] for b in groups[1]]
        scored = {}
        for i, (a, b) in enumerate(pairs):
            if cancelled():
                return []
            if progress and i % 5 == 0:
                progress("Screening protein/starch pairs", i, len(pairs))
            scored[(a, b)] = _opt(base_names + [x for x in (a, b)
                                                if x is not None])[1]
        heads = [[]]
        for a in groups[0]:
            best = sorted(groups[1], key=lambda b: scored[(a, b)])
            heads += [[a, b] for b in best[:PAIR_KEEP]]
        heads = heads[1:]
        rest = groups[2:]
    else:
        heads, rest = [[]], groups
    combos = heads
    for grp in rest:
        combos = [c + [x] for c in combos for x in grp]
    combos = [[x for x in c if x is not None] for c in combos]

    bases = []
    for i, combo in enumerate(combos):
        if cancelled():
            return []
        if progress and i % 5 == 0:
            progress("Testing base combinations", i, len(combos))
        names = base_names + combo
        g, s, t = _opt(names)
        bases.append((s, names, g))
    bases.sort(key=lambda b: b[0])

    # ---- diverse shortlist: round-robin across protein families, one per
    #      protein/starch pair, each vegetable family capped
    n_keep = max(2 * n_recipes, 6)
    keep, seen, vuse = [], set(), {}
    for strict in (True, False):
        fams = {}
        for b in bases:
            first = b[1][nb] if len(b[1]) > nb else ""
            fams.setdefault(_family(first), []).append(b)
        while len(keep) < n_keep and any(fams.values()):
            for fam in sorted(fams, key=lambda f: fams[f][0][0] if fams[f]
                              else 1e9):
                while fams[fam]:
                    s, names, g = fams[fam].pop(0)
                    key = tuple(names[nb:][:2])
                    vf = [_family(v) for v in vegs(names, variety=True)]
                    if key in seen or (strict and any(
                            vuse.get(f, 0) >= veg_max_uses for f in vf)):
                        continue
                    seen.add(key)
                    for f in vf:
                        vuse[f] = vuse.get(f, 0) + 1
                    keep.append((s, names, g))
                    break
                if len(keep) >= n_keep:
                    break
        if len(keep) >= n_keep:
            break

    # ---- stage 2
    results = []
    used = {}                            # vegetable family -> recipes so far
    # keep each base's protein identity: no second main-protein food
    extra_pool = [n for n in pool if n not in base_names
                  and roles[n] not in (("binder",) if unlimited
                                       else ("binder", "protein"))]

    def try_add(cur_n, cur_b, cur_g, cands):
        best = None
        for c in cands:
            gg, ss, tt = optimise(cur_n + [c], db, cur_b + [bnd(c)],
                                  cur_g + [0.0], ctx, use_scipy=False,
                                  max_evals=1500)
            if gg[-1] < 0.1:
                continue
            if unlimited:                   # score, then rating
                k = rank_key(ss, recipe_rating(cur_n + [c], gg, db,
                                               ctx)[0])
                if best is None or k < best[3]:
                    best = (c, ss, gg, k)
            elif best is None or ss < best[1]:
                best = (c, ss, gg)
        return best

    for bi, (s, names, g) in enumerate(keep):
        cur_n, cur_g, cur_s = list(names), list(g), s
        cur_b = fx_b + fo_b + [bnd(n) for n in names[nb:]]
        if progress:
            progress(f"Refining candidate {bi + 1}/{len(keep)} (best "
                     f"{n_recipes} kept)", bi, len(keep))

        def allowed(c, strict=True):
            fams_in = {_family(n) for n in cur_n}
            if c in cur_n:
                return False
            if (_family(c) in fams_in and
                    roles[c] not in ("supplement", "oil")):
                return False
            if strict and roles[c] == "veg" and \
                    used.get(_family(c), 0) >= veg_max_uses:
                return False
            return True

        # (a) vegetables up to the minimum - added even at a small cost
        def is_extra(n):
            return roles.get(n) in ("supplement", "oil")

        def n_foods():
            return sum(1 for n in cur_n[nfx:] if not is_extra(n))

        def n_extras():
            return sum(1 for n in cur_n[nfx:] if is_extra(n))

        while len(vegs(cur_n)) < veg_min and n_foods() < max_ing:
            if cancelled():
                return []
            cands = [c for c in by["veg"] if allowed(c)] or \
                    [c for c in by["veg"] if allowed(c, strict=False)]
            best = try_add(cur_n, cur_b, cur_g, cands)
            if best is None:
                break
            cur_n.append(best[0])
            cur_b.append(bnd(best[0]))
            cur_g, cur_s = best[2], best[1]

        # (b) greedy improvements with anything else; foods and extras
        #     (salt, supplements, oils) have separate limits
        while cur_s >= 1e-4 or unlimited:
            if cancelled():
                return []
            room_f, room_x = n_foods() < max_ing, n_extras() < max_extra
            if not (room_f or room_x) or \
                    (unlimited and len(cur_n) - nfx >= UNLIMITED_CAP):
                break
            veg_full = len(vegs(cur_n)) >= veg_max   # vegetable maximum
            best = try_add(cur_n, cur_b, cur_g,
                           [c for c in extra_pool if allowed(c) and
                            (room_x if is_extra(c) else room_f) and
                            not (veg_full and roles.get(c) == "veg")])
            if best is None:
                break
            if unlimited:
                r_now = recipe_rating(cur_n, cur_g, db, ctx)[0]
                r_new = recipe_rating(cur_n + [best[0]], best[2], db,
                                      ctx)[0]
                if not improves(best[1], cur_s, r_new, r_now):
                    break
            elif best[1] > cur_s * 0.97:
                break
            cur_n.append(best[0])
            cur_b.append(bnd(best[0]))
            cur_g, cur_s = best[2], best[1]

        # final polish, drop trivial amounts (vegetables keep their minimum)
        g2, s2, t2 = optimise(cur_n, db, cur_b, cur_g, ctx)
        keep_idx = [i for i, (n, a) in enumerate(zip(cur_n, g2))
                    if i < nb or a >= (0.1 if roles.get(n) in
                                       ("supplement", "oil") else 2.0)]
        cur_n = [cur_n[i] for i in keep_idx]
        cur_b = [cur_b[i] for i in keep_idx]
        g2, s2, t2 = optimise(cur_n, db, cur_b, [g2[i] for i in keep_idx],
                              ctx)
        for f in {_family(v) for v in vegs(cur_n, g2, variety=True)}:
            used[f] = used.get(f, 0) + 1
        results.append((cur_n, g2, s2, t2))

    # best score first; ties (e.g. several at 0) -> fewer ingredients
    results.sort(key=lambda r: (round(r[2], 4), len(r[0])))

    def main_protein(r):
        cand = [(a * (db[n]["per100g"]["kcal"] or 0), n)
                for n, a in zip(r[0], r[1])
                if roles.get(n) == "protein" and n not in base_names]
        return _family(max(cand)[1]) if cand else None

    out, sigs, per_prot, per_veg = [], [], {}, {}
    for strict in (True, False):         # 2nd pass fills up if needed
        for r in results:
            if r in out:
                continue
            sig = frozenset(n for n, a in zip(r[0], r[1])
                            if a >= 2 and roles.get(n) not in
                            ("supplement", "oil"))
            if any(len(sig & o) / max(1, len(sig | o)) > 0.75 for o in sigs):
                continue
            mp = main_protein(r)
            vf = {_family(v) for v in vegs(r[0], r[1], variety=True)}
            if strict and (per_prot.get(mp, 0) >= 2 or any(
                    per_veg.get(f, 0) >= veg_max_uses for f in vf)):
                continue
            sigs.append(sig)
            per_prot[mp] = per_prot.get(mp, 0) + 1
            for f in vf:
                per_veg[f] = per_veg.get(f, 0) + 1
            out.append(r)
            if len(out) >= n_recipes:
                return _rank(out, db, ctx)
    return _rank(out, db, ctx)


MEAL_NAMES = ("Meal A", "Meal B", "Meal C")
_STARCH_KIND = {"somen": "wheat", "udon": "wheat", "pasta": "wheat",
                "couscous": "wheat", "noodles": "wheat", "spaghetti": "wheat"}


def _kind(name, role):
    """Family for variety checks; wheat noodles/pasta count as one."""
    f = _family(name)
    if role == "starch":
        if "rice" in name.lower():
            return "rice"
        return _STARCH_KIND.get(f, f)
    return f


def baking_only(item):
    """Raw flours are for baking (biscuits), not for daily meals."""
    return "flour" in item["name"].lower()


def _meal_core(names, grams, db):
    """Foods of a recipe that make up a cookable meal (no supplements,
    no fixed base): [(name, grams)]."""
    return [(n, g) for n, g in zip(names, grams)
            if db[n]["category"] not in ("supplement", "binder")
            and ingredient_role(db[n]) != "complete" and g >= 0.5]


def generate_meal_plan(db, pool, ctx, n_plans=3, shares=(0.5, 0.5),
                       fixed=(), forced=None, max_each=None, progress=None,
                       cancelled=lambda: False, max_ing=5, treats=()):
    """Meal plans of 2-3 different home-made recipes (to cook and freeze
    separately) that are only balanced together: the DAY total is scored,
    each meal keeps its share of the home-made energy (shares), meals use
    different starches and vegetables (and proteins when possible).
    Supplements (incl. fish/algal oil, balancers) are day-level 'add at
    serving' items. fixed: [(name, g)] locked for the day (e.g. kibble
    breakfast, biscuits). forced: {name: min g} - foods go into Meal A,
    supplements are day-level. Returns [plan] best first; plan = dict(
    meals=[[(name, g)]], serving=[(name, g)], fixed=[(name, g)],
    names, grams (day, in optimiser order), score, terms)."""
    # never offer a food that is toxic to dogs (TOXIC_FOODS)
    pool, forced = not_toxic(pool, db), not_toxic(forced, db)
    shares = [float(x) for x in shares]
    tot = sum(shares) or 1.0
    shares = [x / tot for x in shares]
    nm = len(shares)
    forced = {n: m for n, m in (forced or {}).items() if n in db}
    max_each = {n: m for n, m in (max_each or {}).items() if m is not None}
    f_food = {n: m for n, m in forced.items()
              if db[n]["category"] != "supplement"}
    f_supp = {n: m for n, m in forced.items() if n not in f_food}

    def prog(text, i, total):
        if progress:
            progress(text, i, total)

    # (1) varied single-meal bases from the normal generator (no extras)
    base_pool = [n for n in pool if not baking_only(db[n])
                 and ingredient_role(db[n]) != "complete"
                 and db[n]["category"] not in COMPOSITE_CATS]
    n_cand = max(6, 2 * n_plans * nm)
    sub = lambda t, i, k: prog("Finding meal bases – " + t, i, k)  # noqa
    cands = generate_recipes(db, base_pool, dict(ctx), n_cand, max_ing,
                             (), sub, cancelled, n_veg=1, veg_max=2,
                             veg_max_uses=3, max_each=max_each)
    if cancelled():
        return []
    bases = []
    for names, grams, sc, _ in cands:
        core = _meal_core(names, grams, db)
        if core and core not in bases:
            bases.append(core)
    if len(bases) < nm:
        return []

    roles = {n: ingredient_role(db[n]) for b in bases for n, _ in b}

    def fams(b, role):
        return {_kind(n, role) for n, _ in b if roles[n] == role}

    def compatible(group, strict=True):
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if fams(a, "veg") & fams(b, "veg"):
                    return False
                if strict and fams(a, "starch") & fams(b, "starch"):
                    return False
                if not strict and fams(a, "protein") & fams(b, "protein"):
                    return False
        return True

    def same_protein(group):
        ps = [fams(b, "protein") for b in group]
        return sum(1 for i in range(len(ps)) for j in range(i + 1, len(ps))
                   if ps[i] & ps[j])

    import itertools
    combos = [c for c in itertools.combinations(range(len(bases)), nm)
              if compatible([bases[i] for i in c])] or \
        [c for c in itertools.combinations(range(len(bases)), nm)
         if compatible([bases[i] for i in c], strict=False)]
    combos.sort(key=lambda c: same_protein([bases[i] for i in c]))
    combos = combos[:max(8, 4 * n_plans)]
    treats = [(n, g) for n, g in treats if n in db and g > 0]
    fx_n = [n for n, _ in fixed] + [n for n, _ in treats]
    fx_g = [g for _, g in fixed] + [g for _, g in treats]
    n_tr = len(treats)
    supp_pool = [n for n in pool if db[n]["category"] == "supplement"
                 and n not in f_supp]

    def build(meals, serving):
        names, x0, bnds, groups = list(fx_n), list(fx_g), \
            [(g, g, True) for g in fx_g], []
        for m in meals:
            idx = []
            for n, g in m:
                lo, hi = default_bounds(db[n], ctx["kcal_target"],
                                        ctx.get("bw"))
                if n in max_each:
                    hi = min(hi, max_each[n])
                lo = max(lo, f_food.get(n) or 0.0) if m is meals[0] else lo
                if ingredient_role(db[n]) == "protein":   # keep the meal's
                    lo = max(lo, PLAN_PROTEIN_FLOOR.get(n, 0.0))  # protein
                idx.append(len(names))
                names.append(n)
                x0.append(g)
                bnds.append((lo, max(hi, lo), False))
            groups.append(idx)
        for n, g in serving:
            lo, hi = default_bounds(db[n], ctx["kcal_target"], ctx.get("bw"))
            if n in max_each:
                hi = min(hi, max_each[n])
            lo = max(lo, f_supp.get(n) or 0.0)
            names.append(n)
            x0.append(g)
            bnds.append((lo, max(hi, lo), False))
        c2 = dict(ctx, meal_groups=[(ix, sh) for ix, sh in
                                    zip(groups, shares)])
        return names, x0, bnds, groups, c2

    def run(meals, serving, quick=False):
        names, x0, bnds, groups, c2 = build(meals, serving)
        kw = QUICK if quick else {}
        g, sc, t = optimise(names, db, bnds, x0, c2, **kw)
        return names, g, sc, t, groups

    plans = []
    PLAN_PROTEIN_FLOOR.clear()
    for k, c in enumerate(combos):
        if cancelled():
            return []
        prog("Pairing meals", k, len(combos))
        # bases are sized for a whole day: scale to each meal's share and
        # keep at least 60 % of that amount of the meal's protein food
        meals = [[(n, g * sh) for n, g in bases[i]]
                 for i, sh in zip(c, shares)]
        PLAN_PROTEIN_FLOOR.clear()
        for m in meals:
            for n, g in m:
                if roles.get(n) == "protein":
                    PLAN_PROTEIN_FLOOR[n] = max(
                        PLAN_PROTEIN_FLOOR.get(n, 0.0), round(0.6 * g, 1))
        if f_food:      # forced foods go into Meal A
            meals[0] += [(n, m or 5.0) for n, m in f_food.items()
                         if n not in {x for x, _ in meals[0]}]
        serving = [(n, m or 0.5) for n, m in f_supp.items()]
        names, g, sc, t, groups = run(meals, serving, quick=True)
        # greedy day-level supplements ("add at serving")
        for _ in range(3):
            if sc < 1e-4:
                break
            best = None
            have = {_family(n) for n, _ in serving}
            for sp in supp_pool:
                if sp in [n for n, _ in serving] or _family(sp) in have:
                    continue                # one product per brand/family
                r = run(_split(names, g, groups, len(fx_n)),
                        serving_of(names, g, groups, len(fx_n)) + [(sp, 0.0)],
                        quick=True)
                if r[1][-1] >= 0.1 and (best is None or r[2] < best[2]):
                    best = r
            if best is None or best[2] > sc * 0.97:
                break
            names, g, sc, t, groups = best
            serving = serving_of(names, g, groups, len(fx_n))
        plans.append((sc, c, _split(names, g, groups, len(fx_n)),
                      serving_of(names, g, groups, len(fx_n)),
                      dict(PLAN_PROTEIN_FLOOR)))
    plans.sort(key=lambda p: p[0])
    out, used = [], {}
    for k, (sc0, c, meals, serving, floors) in enumerate(plans):
        if cancelled():
            return []
        if any(used.get(i, 0) >= 2 for i in c):
            continue
        PLAN_PROTEIN_FLOOR.clear()
        PLAN_PROTEIN_FLOOR.update(floors)
        prog("Final optimisation", len(out), n_plans)
        names, g, sc, t, groups = run(meals, serving)
        meals_f = _split(names, g, groups, len(fx_n))
        serv_f = serving_of(names, g, groups, len(fx_n))
        # drop trivial amounts and re-optimise once
        meals_f = [[(n, a) for n, a in m if a >= 5.0 or n in floors]
                   for m in meals_f]
        serv_f = [(n, a) for n, a in serv_f if a >= 0.1]
        names, g, sc, t, groups = run(meals_f, serv_f)
        for i in c:
            used[i] = used.get(i, 0) + 1
        out.append({"treats": list(zip(fx_n[len(fx_n) - n_tr:],
                                       fx_g[len(fx_g) - n_tr:])),
                    "meals": [[(n, a) for n, a in m if a >= 0.5] for m in
                              _split(names, g, groups, len(fx_n))],
                    "serving": [(n, a) for n, a in
                                serving_of(names, g, groups, len(fx_n))
                                if a >= 0.05],
                    "fixed": list(zip(fx_n[:len(fx_n) - n_tr],
                                      fx_g[:len(fx_g) - n_tr])),
                    "names": names,
                    "grams": g, "score": sc, "terms": t,
                    "shares": shares})
        if len(out) >= n_plans:
            break
    out.sort(key=lambda p: rank_key(p["score"], recipe_rating(
        p["names"], p["grams"], db, ctx)[0]))
    return out


PLAN_PROTEIN_FLOOR = {}


def _split(names, g, groups, nfx):
    return [[(names[i], g[i]) for i in idx] for idx in groups]


def serving_of(names, g, groups, nfx):
    inmeal = {i for idx in groups for i in idx}
    return [(names[i], g[i]) for i in range(nfx, len(names))
            if i not in inmeal]


def meal_plan_day(plan):
    """Day recipe [(name, g)] of a plan with duplicates merged."""
    d = {}
    for n, g in plan["fixed"] + plan.get("treats", []) + \
            [x for m in plan["meals"] for x in m] + plan["serving"]:
        d[n] = d.get(n, 0.0) + g
    return [(n, round(g, 1)) for n, g in d.items() if g > 0]


def meal_plan_report(plans, db, ctx):
    """Plain text of generated meal plans."""
    L = [f"{len(plans)} meal plans, best first. Each home-made meal is a "
         "separate recipe to cook (and freeze); only the DAY total is "
         "balanced – single meals are not meant to be complete. Amounts "
         "are per day (one portion of each meal)."]
    for i, p in enumerate(plans, start=1):
        rt = recipe_rating(p["names"], p["grams"], db, ctx)[0]
        L.append("")
        L.append(f"PLAN {i}   day score {p['score']:.3f}   rating "
                 f"{rt:.0f}/100   " + energy_of_target(
                     recipe_kcal(p["names"], p["grams"], db),
                     ctx.get("kcal_target"), True)[0])
        vecs_all = {n: _vec(db[n]) for n in p["names"]}
        if p["fixed"]:
            L.append("  Fixed: " + ", ".join(f"{n} {g:g} g{units_note(n, g)}"
                                             for n, g in p["fixed"]))
        if p.get("treats"):
            L.append("  Biscuits (treats): " + ", ".join(
                f"{n} – {biscuit_count_text(db[n], g)}"
                for n, g in p["treats"]))
        for j, (m, sh) in enumerate(zip(p["meals"], p["shares"])):
            kc = sum(g * (db[n]["per100g"]["kcal"] or 0) / 100 for n, g in m)
            pp = sum(g * (db[n]["per100g"]["p"] or 0) / 100 for n, g in m)
            L.append(f"  {MEAL_NAMES[j]} (target {sh * 100:.0f}% of home-made"
                     f" energy): {sum(g for _, g in m):.0f} g, {kc:.0f} kcal,"
                     f" {pp:.0f} mg P")
            for n, g in m:
                L.append(f"     {n:<44} {g:>6.1f} g{units_note(n, g)}")
        if p["serving"]:
            L.append("  Add at serving (split between meals): " + ", ".join(
                f"{n} {g:g} g{units_note(n, g)}" for n, g in p["serving"]))
        day = meal_plan_day(p)
        names, grams = [n for n, _ in day], [g for _, g in day]
        kcal, per, _ = per1000_from(grams, [vecs_all.get(n) or _vec(db[n])
                                           for n in names])
        R = get_ranges(ctx)
        L.append(f"  Day: {sum(grams):.0f} g, {kcal:.0f} kcal. Per 1000 kcal: "
                 + ", ".join(f"{LABEL[k]} {per[k]:,.0f} {UNIT[k]}"
                             for k in ("protein", "p", "na", "k", "ca",
                                       "epa_dha")))
        gaps = [(k, v) for k, v in sorted(p["terms"].items(),
                                          key=lambda kv: -kv[1]) if v > 1e-3]
        L.append("  Remaining gaps: " + (", ".join(f"{k} ({v:.3f})"
                                                   for k, v in gaps[:5])
                                         or "none – all targets met"))
    L.append("\nCook each meal as its own batch: multiply the amounts by the "
             "number of days, portion and freeze. Feed one portion of each "
             "meal a day, and add the 'at serving' supplements to the meals "
             "(not before freezing). Rotating plans is fine: each plan is "
             "balanced over its own day.")
    return "\n".join(L)


def plan_tag_label(tag):
    return ("Fixed" if tag == "fixed" else "At serving" if tag == "serving"
            else "Biscuits (treats)" if tag == "treats"
            else MEAL_NAMES[tag])


LOCKED_TAGS = ("fixed", "treats")      # amounts kept as set by the user


def plan_tags(plan):
    """Sections of a plan in display order."""
    return (["fixed"] if plan.get("fixed") else []) + \
        (["treats"] if plan.get("treats") else []) + \
        list(range(len(plan["meals"]))) + ["serving"]


def plan_items(plan):
    """[(tag, name, grams)]: tag 'fixed', 'treats', 0/1/2 (meal) or
    'serving'."""
    out = [("fixed", n, g) for n, g in plan.get("fixed", [])]
    out += [("treats", n, g) for n, g in plan.get("treats", [])]
    for j, m in enumerate(plan["meals"]):
        out += [(j, n, g) for n, g in m]
    out += [("serving", n, g) for n, g in plan.get("serving", [])]
    return out


def plan_from_items(items, shares, score=None, terms=None):
    """Plan dict from [(tag, name, grams)] (amounts < 0.05 g dropped)."""
    nm = len(shares)
    p = {"fixed": [], "treats": [], "meals": [[] for _ in range(nm)],
         "serving": [], "shares": list(shares), "score": score,
         "terms": terms or {}}
    for tag, n, g in items:
        if g < 0.05:
            continue
        if tag == "fixed":
            p["fixed"].append((n, g))
        elif tag == "treats":
            p["treats"].append((n, g))
        elif tag == "serving":
            p["serving"].append((n, g))
        else:
            p["meals"][int(tag)].append((n, g))
    p["names"] = [n for _, n, _ in plan_items(p)]
    p["grams"] = [g for _, _, g in plan_items(p)]
    return p


def plan_to_json(plan):
    return {"shares": list(plan["shares"]),
            "items": [[t, n, round(g, 2)] for t, n, g in plan_items(plan)]}


# library foods that were renamed: old name -> new name, so recipes and
# plans saved before the rename still load
RENAMED_FOODS = {
    "Just Be Kind vegan wet dog food (290 g tray)":
        "Just Be Kind Jumping Jack GOLD (290 g tray)",
}


def current_name(n):
    return RENAMED_FOODS.get(n, n)


def plan_from_json(d, db):
    """Plan from plan_to_json() data (unknown foods skipped); None if
    invalid."""
    try:
        items = [(t if t in ("fixed", "serving", "treats") else int(t),
                  current_name(n), float(g))
                 for t, n, g in d["items"] if current_name(n) in db]
        return plan_from_items(items, [float(x) for x in d["shares"]])
    except (KeyError, TypeError, ValueError, IndexError):
        return None


def plan_ctx(ctx, tags, shares):
    groups = [[i for i, t in enumerate(tags) if t == j]
              for j in range(len(shares))]
    return dict(ctx, meal_groups=[(ix, sh) for ix, sh in zip(groups, shares)
                                  if ix])


def plan_score(plan, db, ctx):
    it = plan_items(plan)
    tags = [t for t, _, _ in it]
    return score_amounts([g for _, _, g in it],
                         [_vec(db[n]) for _, n, _ in it],
                         plan_ctx(ctx, tags, plan["shares"]))


def plan_describe(old, new):
    """Change text per meal: 'Meal B: + Carrot 40 g · …'."""
    parts = []
    tags = ["fixed", "treats"] + list(range(len(old["shares"]))) + \
        ["serving"]
    oi, ni = plan_items(old), plan_items(new)
    for t in tags:
        o = [(n, g) for tt, n, g in oi if tt == t]
        n_ = [(n, g) for tt, n, g in ni if tt == t]
        if not o and not n_:
            continue
        d = describe_change([n for n, _ in o], [g for _, g in o],
                            [n for n, _ in n_], [g for _, g in n_], top=2)
        if d != "small amount changes":
            parts.append(f"{plan_tag_label(t)}: {d}")
    return " · ".join(parts) or "small amount changes"


def plan_optimise(items, db, bounds, ctx, shares, quick=False):
    """items [(tag, name, g)], bounds aligned [(lo, hi, locked)] ->
    (items, score, terms)."""
    tags = [t for t, _, _ in items]
    names = [n for _, n, _ in items]
    x0 = [g for _, _, g in items]
    g, sc, t = optimise(names, db, bounds, x0, plan_ctx(ctx, tags, shares),
                        **(QUICK if quick else {}))
    return [(tg, n, a) for tg, n, a in zip(tags, names, g)], sc, t


def plan_options(plan, db, ctx, bounds, candidates=(), do_add=True,
                 do_subs=True, do_rem=True, max_add=3, progress=None):
    """Optimiser for an active meal plan: the day total is scored and each
    meal keeps its energy share. Foods are tried in each meal, supplements
    'at serving'; swaps stay in the same meal and role; removals of any
    unlocked item. bounds: aligned with plan_items(plan). Returns
    (current, options) like optimiser_options; each option also has
    'plan' (the new plan dict)."""
    shares = plan["shares"]
    items0 = plan_items(plan)
    c0r = {k: v for k, v in ctx.items() if k != "ref_match"}

    def prog(t, i, n):
        if progress:
            progress(i, n, t)

    def mk(kind, items, sc, t):
        p = plan_from_items(items, shares, sc, t)
        return {"kind": kind, "plan": p, "names": p["names"],
                "grams": p["grams"], "score": sc, "terms": t,
                "rating": recipe_rating(p["names"], p["grams"], db,
                                        c0r)[0]}
    s_cur, t_cur = plan_score(plan, db, ctx)
    current = mk("Current", items0, s_cur, t_cur)
    prog("adjusting amounts", 0, 1)
    base_items, s0, t0 = plan_optimise(items0, db, bounds, ctx, shares)
    raw = [mk("Amounts only", base_items, s0, t0)]
    bnd = list(bounds)
    in_plan = {n for _, n, _ in base_items}

    def dflt(n):
        lo, hi = default_bounds(db[n], ctx["kcal_target"], ctx.get("bw"))
        return (lo, hi, False)
    # additions: each candidate in each meal (supplements at serving)
    singles = []
    if do_add:
        cands = [c for c in candidates if c in db and c not in in_plan
                 and db[c]["category"] != "binder"]
        jobs = [(c, "serving") if db[c]["category"] == "supplement" else
                (c, j) for c in cands
                for j in (["serving"] if db[c]["category"] == "supplement"
                          else range(len(shares)))]
        scr = []
        for k, (c, tg) in enumerate(jobs):
            prog(f"additions – {c}", k, len(jobs))
            it, sc, t = plan_optimise(base_items + [(tg, c, 0.0)], db,
                                      bnd + [dflt(c)], ctx, shares,
                                      quick=True)
            if it[-1][2] >= 0.5 and round(sc, 3) <= round(s0, 3):
                scr.append((sc, c, tg, it))
        scr.sort(key=lambda r: r[0])
        best_per_c = {}
        for sc, c, tg, it in scr:
            best_per_c.setdefault(c, (sc, c, tg, it))
        r0 = recipe_rating([n for _, n, _ in base_items],
                           [g for _, _, g in base_items], db, c0r)[0]
        for sc, c, tg, it in sorted(best_per_c.values())[:REFINE_TOP]:
            it2, sc2, t2 = plan_optimise(it, db, bnd + [dflt(c)], ctx,
                                         shares)
            if it2[-1][2] >= 0.5 and improves(
                    sc2, s0, recipe_rating([n for _, n, _ in it2],
                                           [g for _, _, g in it2], db,
                                           c0r)[0], r0):
                singles.append((sc2, c, tg, it2, t2))
        singles.sort(key=lambda r: r[0])
        raw += [mk("Add", it, sc, t) for sc, c, tg, it, t in singles[:10]]
        # combination: greedy over the best singles
        if len(singles) > 1 and max_add > 1:
            cur_it, cur_b, cur_s, cur_t = singles[0][3], \
                bnd + [dflt(singles[0][1])], singles[0][0], singles[0][4]
            added = 1
            for sc, c, tg, it, t in singles[1:]:
                if added >= max_add:
                    break
                it2, sc2, t2 = plan_optimise(cur_it + [(tg, c, 0.0)], db,
                                             cur_b + [dflt(c)], ctx, shares)
                if it2[-1][2] >= 0.5 and sc2 < cur_s * 0.98:
                    cur_it, cur_b, cur_s, cur_t = it2, cur_b + [dflt(c)], \
                        sc2, t2
                    added += 1
            if added > 1:
                raw.append(mk("Combination", cur_it, cur_s, cur_t))
    # swaps within the same meal and role
    if do_subs:
        cands = [c for c in candidates if c in db and c not in in_plan]
        jobs = []
        for i, (tg, n, g) in enumerate(base_items):
            if tg in LOCKED_TAGS or bnd[i][2] or \
                    db[n]["category"] == "binder":
                continue
            r = ingredient_role(db[n])
            jobs += [(i, c) for c in cands if ingredient_role(db[c]) == r
                     and (tg == "serving") == (db[c]["category"] ==
                                               "supplement")]
        scr = []
        for k, (i, c) in enumerate(jobs):
            prog(f"swaps – {base_items[i][1]} → {c}", k, len(jobs))
            it = list(base_items)
            it[i] = (it[i][0], c, it[i][2])
            b2 = list(bnd)
            b2[i] = dflt(c)
            it2, sc, t = plan_optimise(it, db, b2, ctx, shares, quick=True)
            if it2[i][2] >= 0.5 and round(sc, 3) <= round(s0, 3):
                scr.append((sc, i, c, it2, b2))
        scr.sort(key=lambda r: r[0])
        for sc, i, c, it, b2 in scr[:REFINE_TOP]:
            it2, sc2, t2 = plan_optimise(it, db, b2, ctx, shares)
            if it2[i][2] >= 0.5 and improves(sc2, s0):
                raw.append(mk("Swap", it2, sc2, t2))
    # removals
    if do_rem:
        idx = [i for i, (tg, n, g) in enumerate(base_items)
               if tg not in LOCKED_TAGS and not bnd[i][2]
               and db[n]["category"] != "binder"]
        for k, i in enumerate(idx):
            prog(f"removals – {base_items[i][1]}", k, len(idx))
            it = base_items[:i] + base_items[i + 1:]
            if not any(t == base_items[i][0] for t, _, _ in it) and \
                    base_items[i][0] != "serving":
                continue                       # keep every meal non-empty
            it2, sc, t = plan_optimise(it, db, bnd[:i] + bnd[i + 1:], ctx,
                                       shares)
            if sc <= s0 * 1.01 + 1e-6:
                raw.append(mk("Remove", it2, sc, t))
    opts, seen = [], set()
    for o in raw:
        o["change"] = plan_describe(plan, o["plan"])
        sig = (o["change"], round(o["score"], 3))
        if sig in seen:
            continue
        seen.add(sig)
        o["why"] = ", ".join(improvement_reasons(t_cur, o["terms"])) or "–"
        o["best"] = False
        opts.append(o)
    opts.sort(key=lambda o: rank_key(o["score"], o["rating"]))
    if opts:
        opts[0]["best"] = True
    return current, opts


def plan_rescale(plan, old_flat, new_flat):
    """Scale plan items by the ratio of each food's day amount (after e.g.
    'scale to body weight' on the merged recipe)."""
    od, nd = dict(), dict()
    for n, g in old_flat:
        od[n] = od.get(n, 0) + g
    for n, g in new_flat:
        nd[n] = nd.get(n, 0) + g
    items = [(t, n, g * (nd.get(n, 0) / od[n] if od.get(n) else 1.0))
             for t, n, g in plan_items(plan)]
    return plan_from_items(items, plan["shares"], plan.get("score"),
                           plan.get("terms"))


def meal_plan_print_html(plan, db, ctx, days=7, title="Renal meal plan",
                         dog_name=""):
    """A4 page for one meal plan: each meal as its own recipe card (one
    day's portion and a batch for `days` days, to cook and freeze), the
    'add at serving' supplements and the day check."""
    import datetime
    cards = []
    for j, m in enumerate(plan["meals"]):
        kc = sum(g * (db[n]["per100g"]["kcal"] or 0) / 100 for n, g in m)
        rows = "".join(f"<tr><td>{_esc(n)}</td><td class=n>{g:.0f} g"
                       f"{_esc(units_note(n, g))}</td><td class=n>"
                       f"{g * days:.0f} g{_esc(units_note(n, g * days))}</td>"
                       "<td>☐</td></tr>" for n, g in m)
        cards.append(f"<h2>{MEAL_NAMES[j]} – one portion {sum(g for _, g in m):.0f} g, "
                     f"{kc:.0f} kcal</h2><table><tr><th>Ingredient</th>"
                     f"<th class=n>Per day</th><th class=n>Batch for {days} "
                     f"days</th><th>✓</th></tr>{rows}</table>")
    serv = "".join(f"<tr><td>{_esc(n)}</td><td class=n>{g:g} g"
                   f"{_esc(units_note(n, g))}</td></tr>"
                   for n, g in plan["serving"])
    fixed = "".join(f"<tr><td>{_esc(n)}</td><td class=n>{g:g} g"
                    f"{_esc(units_note(n, g))}</td></tr>"
                    for n, g in plan["fixed"])
    day = meal_plan_day(plan)
    names, grams = [n for n, _ in day], [g for _, g in day]
    kcal, per, _ = per1000_from(grams, [_vec(db[n]) for n in names])
    R = get_ranges(ctx)
    nut = []
    for k in ("protein", "p", "na", "k", "ca", "epa_dha", "oxalate"):
        stt, _ = status_for(k, per[k], ctx.get("renal", True), R)
        nut.append(f"<tr><td>{LABEL[k]}</td><td>{UNIT[k]}</td><td class=n>"
                   f"{per[k]:,.0f}</td><td>{_esc(stt)}</td></tr>")
    today = datetime.date.today().strftime("%d %b %Y")
    return f"""<!doctype html><html><head><meta charset="utf-8">
<title>{_esc(title)}</title><style>
@page {{ size: A4; margin: 14mm; }}
body {{ font-family: Arial, sans-serif; font-size: 10.5pt; color: #111; }}
h1 {{ font-size: 16pt; margin: 0 0 4pt; }} h2 {{ font-size: 12pt;
margin: 12pt 0 4pt; border-bottom: 1px solid #999; }}
table {{ border-collapse: collapse; width: 100%; }} td, th {{ border: 1px
solid #bbb; padding: 3pt 5pt; text-align: left; }} th {{ background: #eee; }}
.n {{ text-align: right; }} .small {{ font-size: 9pt; color: #444; }}
</style></head><body>
<h1>{_esc(title)}{(' – ' + _esc(dog_name)) if dog_name else ''}</h1>
<div class="small">{_esc(ctx.get('stage_name', ''))} · {kcal:.0f} kcal/day ·
day score {plan['score']:.3f} (0 = every target met) ·
{_esc(energy_of_target(kcal, ctx.get('kcal_target'))[0])} · printed {today}</div>
<p class="small">Each meal is its own recipe: cook the batch, split into
{days} portions and freeze. Feed one portion of each meal a day. Single
meals are not complete on their own – only the day together is balanced.</p>
{''.join(cards)}
{('<h2>Fixed every day</h2><table>' + fixed + '</table>') if fixed else ''}
<h2>Add at serving (not before freezing)</h2>
<table>{serv or '<tr><td>–</td></tr>'}</table>
<h2>Whole day (per 1000 kcal)</h2><table><tr><th>Nutrient</th><th>Unit</th>
<th class=n>Value</th><th>Status</th></tr>{''.join(nut)}</table>
<p class="small">Approximate tool – not veterinary advice. Check the plan
with your vet; switch foods gradually.</p></body></html>"""


def _rank(results, db, ctx):
    """Generator results: lowest score first; equal scores (to 3 decimals)
    by the higher rating."""
    return sorted(results, key=lambda x: rank_key(
        x[2], recipe_rating(x[0], x[1], db, ctx)[0]))


# --------------------------------------------------------------------------
# Renal-friendly dog biscuits (treats)
# --------------------------------------------------------------------------
# Treats are not complete food: no AAFCO minimums. They should stay within
# the renal limits per 1000 kcal (phosphorus at or below the stage aim,
# sodium, potassium, protein, oxalate) so they do not undo the diet, and
# give at most ~10 % of daily energy (common veterinary guidance). Dough
# rules are this app's practical judgement for a rollable, bakeable dough.
BISCUIT_WET_WORDS = ("egg", "pumpkin", "squash", "kabocha", "carrot",
                     "sweet potato", "apple", "banana", "courgette",
                     "parsnip", "swede", "yoghurt", "cottage", "ricotta",
                     "tofu, silken", "soy milk", "potato, boiled")
TREAT_SHARE = 0.10        # treats <= 10 % of daily energy
BINDING_FLOURS = ("wheat flour", "gluten-free plain flour", "oats",
                  "chickpea flour")


def _pure_starch(name):
    n = name.lower()
    return "starch" in n or "arrowroot" in n or "cornflour" in n


def biscuit_dough_ok(names, grams):
    """Practical dough rules: pure starches at most half of the flour, and
    something that binds - egg or a binding flour (wheat, gluten-free
    plain, oats, chickpea)."""
    fl = [(n, g) for n, g in zip(names, grams) if biscuit_role_name(n) ==
          "flour"]
    tot = sum(g for _, g in fl)
    if tot <= 0:
        return False
    if sum(g for n, g in fl if _pure_starch(n)) > 0.5 * tot + 1e-6:
        return False
    low = [n.lower() for n in names]
    return any(n.startswith("egg") for n in low) or any(
        b in n for n in low for b in BINDING_FLOURS)


_ROLE_CACHE = {}


def biscuit_role_name(name):
    return _ROLE_CACHE.get(name)


def biscuit_role(item):
    """'flour', 'wet' (binder / moisture), 'fat' (oil or nut/seed paste)
    or None for an ingredient in a biscuit dough."""
    if item.get("category") not in ("food", "imported"):
        return None
    v = item["per100g"]
    n = item["name"].lower()
    kcal, w = v.get("kcal") or 0, v.get("water")
    fat, carb = v.get("fat") or 0, v.get("carb") or 0
    if kcal >= 800 and fat >= 95:
        if any(x in n for x in ("linseed", "flax", "perilla", "hemp",
                                "walnut")):
            return None                    # omega-3 oils spoil when baked
        return "fat"
    if w is not None and w <= 10 and fat >= 40:
        return "fat"                       # peanut butter, tahini
    if w is not None and w <= 20 and kcal >= 300 and (
            "flour" in n or ("starch" in n and carb >= 55) or
            n.startswith("oats")):
        return "flour"
    if n.startswith("egg") and ("cooked" in n or "boiled" in n):
        return None                        # raw egg binds a dough
    if w is not None and w >= 55 and kcal <= 250 and \
            any(x in n for x in BISCUIT_WET_WORDS):
        return "wet"
    return None


def treat_score(names, grams, vecs, ctx):
    """Score (0 = fine) of a biscuit dough against the renal limits per
    1000 kcal; lower phosphorus is always a little better. Returns (score,
    per1000, kcal)."""
    kcal, per, t = per1000_from(grams, vecs)
    if kcal <= 0:
        return 99.0, per, kcal
    R = get_ranges(ctx)
    aims = ctx.get("aims") or {}
    renal = ctx.get("renal", True)
    p_lim = aims.get("p", R["p"][1]) if renal else R["p"][1]
    s = 0.0
    s += 5 * max(0.0, per["p"] / p_lim - 1) ** 2 + 0.3 * per["p"] / p_lim
    s += 3 * max(0.0, per["na"] / R["na"][1] - 1) ** 2
    s += 2 * max(0.0, per["k"] / R["k"][1] - 1) ** 2
    s += 3 * max(0.0, per["protein"] / R["protein"][1] - 1) ** 2
    s += 2 * _ox_pen(per["oxalate"], R.get("ox_max", OXALATE_MAX))
    fat_share = per["fat"] * 8.5 / 1000
    s += 3 * max(0.0, fat_share - 0.5) ** 2
    mass = sum(grams)
    water = t[KI["water"]]
    if mass and water / mass > 0.45:                  # too wet to roll
        s += 5 * (water / mass - 0.45) ** 2 / 0.2
    unk = _unknown(grams, vecs) & {"p", "na", "k", "protein"}
    s += 0.5 * len(unk)
    return s, per, kcal


def _biscuit_grid(roles_n, batch, fixed_g):
    """Candidate gram lists for one ingredient combination: flour share
    45-70 % of the dough, oil/paste 0-8 %, the rest moist binders; pairs
    split 30/70, 50/50 or 70/30. fixed_g: grams of forced items (on top of
    the shares, taken out of the batch)."""
    free = max(0.0, batch - sum(fixed_g))
    nf = sum(1 for r in roles_n if r == "flour")
    nw = sum(1 for r in roles_n if r == "wet")
    has_fat = "fat" in roles_n
    splits = {1: [(1.0,)], 2: [(0.5, 0.5), (0.7, 0.3), (0.3, 0.7)]}
    for fs in (0.45, 0.5, 0.55, 0.6, 0.65, 0.7):
        for os_ in ((0.03, 0.06, 0.09) if has_fat else (0.0,)):
            ws = 1.0 - fs - os_
            if ws < 0.2:
                continue
            for sf in splits[nf]:
                for sw in splits[nw]:
                    g, i_f, i_w = [], 0, 0
                    for r in roles_n:
                        if r == "flour":
                            g.append(free * fs * sf[i_f])
                            i_f += 1
                        elif r == "wet":
                            g.append(free * ws * sw[i_w])
                            i_w += 1
                        else:
                            g.append(free * os_)
                    yield g


def generate_biscuits(db, pool, ctx, n_recipes=5, batch=300.0, forced=None,
                      max_each=None, progress=None, cancelled=lambda: False):
    """Renal-friendly biscuit doughs from the library: 1-2 flours, 1-2
    moist binders and optionally an oil or nut/seed paste, amounts per
    batch (grams of dough before baking). forced: {name: grams or None}
    always included (None = 5 % of the batch); max_each: {name: max g}.
    Returns [(names, grams, score, per1000, kcal)], best first, varied
    (different flour/binder sets)."""
    # never offer a food that is toxic to dogs (TOXIC_FOODS)
    pool, forced = not_toxic(pool, db), not_toxic(forced, db)
    forced = {n: (m if m else round(0.05 * batch, 1))
              for n, m in (forced or {}).items()
              if n in db and biscuit_role(db[n])}   # dough foods only
    max_each = {n: m for n, m in (max_each or {}).items() if m is not None}
    roles = {n: biscuit_role(db[n]) for n in pool if n in db}
    for n in forced:
        roles.setdefault(n, biscuit_role(db[n]) or "extra")
    _ROLE_CACHE.clear()
    _ROLE_CACHE.update(roles)
    by = {r: [n for n, rr in roles.items() if rr == r and n not in forced]
          for r in ("flour", "wet", "fat")}
    if not by["flour"] or not by["wet"]:
        return []
    fx_n = list(forced)
    fx_g = [forced[n] for n in fx_n]
    vec = {n: _vec(db[n]) for n in set(roles) | set(fx_n)}

    def best_for(combo):
        rn = [roles[n] for n in combo]
        best = None
        for g in _biscuit_grid(rn, batch, fx_g):
            if any(g[i] > max_each[n] for i, n in enumerate(combo)
                   if n in max_each):
                continue
            names = fx_n + list(combo)
            gg = fx_g + g
            if not biscuit_dough_ok(names, gg):
                continue
            sc, per, kcal = treat_score(names, gg,
                                        [vec[n] for n in names], ctx)
            if best is None or sc < best[2]:
                best = (names, gg, sc, per, kcal)
        return best

    fats = [None] + by["fat"]
    stage1 = []
    total = len(by["flour"]) * len(by["wet"])
    k = 0
    for f in by["flour"]:
        for w in by["wet"]:
            if cancelled():
                return []
            if progress:
                progress("Testing flour/binder pairs", k, total)
            k += 1
            for o in fats:
                combo = [f, w] + ([o] if o else [])
                b = best_for(combo)
                if b:
                    stage1.append((b, combo))
    stage1.sort(key=lambda x: x[0][2])
    # stage 2: add a second flour or binder to the best pairs if it helps
    seeds, seen, per_f = [], set(), {}
    for b, combo in stage1:
        key = (combo[0], combo[1])
        if key in seen or per_f.get(combo[0], 0) >= 3:
            continue
        seen.add(key)
        per_f[combo[0]] = per_f.get(combo[0], 0) + 1
        seeds.append((b, combo))
        if len(seeds) >= max(12, 4 * n_recipes):
            break
    results = []
    for i, (b, combo) in enumerate(seeds):
        if cancelled():
            return []
        if progress:
            progress("Refining doughs", i, len(seeds))
        cur_b, cur_c = b, combo
        for extra in by["flour"] + by["wet"]:
            if extra in cur_c:
                continue
            r = roles[extra]
            if sum(1 for n in cur_c if roles.get(n) == r) >= 2:
                continue
            fl = [n for n in cur_c if roles[n] == "flour"]
            we = [n for n in cur_c if roles[n] == "wet"]
            ot = [n for n in cur_c if roles[n] == "fat"]
            new_c = (fl + [extra] if r == "flour" else fl) + \
                (we + [extra] if r == "wet" else we) + ot
            nb = best_for(new_c)
            if nb and nb[2] < cur_b[2] * 0.97:
                cur_b, cur_c = nb, new_c
        results.append(cur_b)
    results.sort(key=lambda r: r[2])
    out, used_sets, per_flour = [], [], {}
    for strict in (True, False):
        for r in results:
            if r in out:
                continue
            core = frozenset(n for n in r[0] if roles.get(n) in
                             ("flour", "wet"))
            if any(core == u for u in used_sets):
                continue
            main_f = max((g, n) for n, g in zip(r[0], r[1])
                         if roles.get(n) == "flour")[1]
            if strict and per_flour.get(main_f, 0) >= 2:
                continue
            used_sets.append(core)
            per_flour[main_f] = per_flour.get(main_f, 0) + 1
            out.append(r)
            if len(out) >= n_recipes:
                return out
    return out


BAKED_MOISTURE = 0.08   # biscuits dried in the oven: ~8 % water left


def baked_weight(mass, water):
    """Estimated weight of a batch after baking: the dry matter plus ~8 %
    water (or the raw weight if the dough is already that dry)."""
    if mass <= 0:
        return 0.0
    if water / mass <= BAKED_MOISTURE:
        return mass
    return (mass - water) / (1 - BAKED_MOISTURE)


def biscuit_details(b, db, ctx, need_kcal=None):
    """Tables and notes for one generated biscuit recipe b (from
    generate_biscuits). Returns dict: ingredients [(name, g, kcal)],
    water_ml, nutrients [(label, unit, per 1000 kcal, limit, status)],
    mass (g dough), baked_g (estimated g after baking), kcal_g_dough,
    kcal_g_baked, g_day (max g of baked biscuit a day), notes [str]."""
    names, grams, sc, per, kcal = b
    R = get_ranges(ctx)
    aims = ctx.get("aims") or {}
    p_lim = aims.get("p", R["p"][1]) if ctx.get("renal", True) \
        else R["p"][1]
    ing = [(n, round(g, 1), round((db[n]["per100g"]["kcal"] or 0) * g / 100))
           for n, g in zip(names, grams)]
    mass = sum(grams)
    vecs = [_vec(db[n]) for n in names]
    t = _totals(grams, vecs)
    water = t[KI["water"]]
    water_ml = max(0.0, 0.28 * mass - water) / 0.72   # to ~28 % moisture
    water_ml = round(water_ml / 5) * 5
    rows = []

    def row(k, lim_txt, ok):
        rows.append((LABEL[k], UNIT[k], round(per[k], 1), lim_txt,
                     "✓" if ok else "! above"))
    row("p", f"≤ {p_lim:g} (stage aim)", per["p"] <= p_lim)
    row("na", f"≤ {R['na'][1]:g}", per["na"] <= R["na"][1])
    row("k", f"≤ {R['k'][1]:g}", per["k"] <= R["k"][1])
    row("protein", f"≤ {R['protein'][1]:g}", per["protein"] <= R["protein"][1])
    row("oxalate", f"≤ {R.get('ox_max', OXALATE_MAX):g}",
        per["oxalate"] <= R.get("ox_max", OXALATE_MAX))
    rows.append(("Fat share of energy", "%",
                 round(per["fat"] * 8.5 / 10, 0), "≤ 50",
                 "✓" if per["fat"] * 8.5 / 10 <= 50 else "! above"))
    baked = baked_weight(mass, water)
    kg_dough = kcal / mass if mass else 0.0
    kg_baked = kcal / baked if baked else 0.0
    p_10 = t[KI["p"]] * 10 / baked if baked else 0.0
    g_day = (TREAT_SHARE * need_kcal / kg_baked) if need_kcal and kg_baked \
        else None
    unk = sorted({LABEL[k] for k in _unknown(grams, vecs)
                  if k in ("p", "na", "k", "protein", "oxalate")})
    notes = [
        f"Energy: {kg_baked:.1f} kcal per g of baked biscuit "
        f"({kg_dough:.1f} kcal/g raw dough); 10 g baked ≈ {kg_baked * 10:.0f} "
        f"kcal and {p_10:.0f} mg phosphorus. Biscuit size doesn't matter – weigh what you give.",
        f"Batch: {mass:.0f} g dough ({kcal:.0f} kcal) → about {baked:.0f} g "
        "after baking. For an exact figure, weigh the batch once baked and "
        f"divide: {kcal:.0f} kcal ÷ baked weight = kcal per g.",
        (f"Up to {g_day:.0f} g of baked biscuit a day (treats ≤ "
         f"{TREAT_SHARE * 100:.0f}% of the {need_kcal:.0f} kcal daily "
         "need). Treats are not balanced food: if you give more, reduce the "
         "meals by the same energy.") if g_day is not None
        else "Keep treats to ≤ 10% of daily energy.",
        f"Water: add about {water_ml:.0f} ml, a little at a time, until the "
        "dough holds together (none if it is already soft)." if water_ml
        else "Water: usually none needed – add a spoonful only if crumbly.",
        "Method: mix, roll ~5 mm thick, cut, bake at 160 °C (140 °C fan) "
        "for 25–35 min, then leave in the switched-off oven to dry and "
        "crisp. Cool fully; keep airtight up to 1 week, or freeze.",
        "No salt, sugar, xylitol, onion, garlic, grapes/raisins, chocolate "
        "or macadamia – and no bones, cheese or meat stock (phosphorus, "
        "sodium)."]
    if unk:
        notes.append("Unknown values for: " + ", ".join(unk) + " in at "
                     "least one ingredient (treated as 0).")
    return {"ingredients": ing, "water_ml": water_ml, "nutrients": rows,
            "baked_g": baked, "kcal_g_dough": kg_dough,
            "kcal_g_baked": kg_baked, "g_day": g_day, "notes": notes,
            "score": sc, "kcal": kcal, "mass": mass}


def biscuit_count_text(item, grams):
    """'12 g' for a treat (biscuits are given by weight, any size)."""
    return f"{grams:.0f} g"


def recipe_to_ingredient(recipe, db, name, kind="custom", baked_g=None):
    """Library item for a home-made recipe [(name, grams), ...] saved as
    one food: composition per 100 g (nutrients unknown in any ingredient
    stay unknown). kind 'custom' = a meal (category 'custom', per 100 g of
    the mix as weighed); 'treat' = biscuits (category 'treat', per 100 g
    of BAKED biscuit: baked_g = the batch weighed after baking, or None to
    estimate it at ~8 % moisture). Raises ValueError for an empty recipe or
    one with a food toxic to dogs."""
    rows = [(n, float(g)) for n, g in merge_duplicates(recipe)
            if n in db and g and float(g) > 0]
    if not rows:
        raise ValueError("The recipe is empty.")
    bad = [n for n, _ in rows if is_toxic(n)]
    if bad:
        raise ValueError("Contains food toxic for dogs: " + ", ".join(bad))
    names, grams = [n for n, _ in rows], [g for _, g in rows]
    mass = sum(grams)
    vecs = [_vec(db[n]) for n in names]
    t = _totals(grams, vecs)
    unk = _unknown(grams, vecs)
    recipe_txt = ", ".join(f"{n} {g:.0f} g{units_note(n, g)}"
                           for n, g in zip(names, grams))
    if kind == "treat":
        water = t[KI["water"]]
        est = not (baked_g and float(baked_g) > 0)
        bw = baked_weight(mass, water) if est else float(baked_g)
        bw = max(bw, mass - water)          # can't lose more than the water
        per = {k: (None if k in unk else round(t[KI[k]] * 100 / bw, 4))
               for k in KEYS}
        per["water"] = round(max(0.0, water - (mass - bw)) * 100 / bw, 4)
        how = ("estimated at ~8 % moisture – weigh after baking for an "
               "exact value" if est else "weighed")
        return normalise({
            "name": name, "category": "treat", "per100g": per,
            "role": "other",
            "note": (f"Home-made renal biscuits; values per 100 g of baked "
                     f"biscuit ({per['kcal'] / 100:.1f} kcal/g). Batch: "
                     f"{recipe_txt} = {mass:.0f} g dough → {bw:.0f} g baked "
                     f"({how}). Give by weight.")})
    per = {k: (None if k in unk else round(t[KI[k]] * 100 / mass, 4))
           for k in KEYS}
    return normalise({
        "name": name, "category": "custom", "per100g": per, "role": "other",
        "note": (f"Home-made recipe saved as one food (values per 100 g of "
                 f"the mix, as weighed). Batch of {mass:.0f} g: "
                 f"{recipe_txt}.")})


def biscuit_to_ingredient(b, db, name, baked_g=None):
    """Library item (category 'treat') for a generated biscuit recipe:
    composition per 100 g of baked biscuit (see recipe_to_ingredient)."""
    return recipe_to_ingredient(list(zip(b[0], b[1])), db, name, "treat",
                                baked_g)


BISCUIT_JSON_FORMAT = "renalfood-biscuits"


def biscuits_to_json(results, names=None):
    """Biscuit recipes (generate_biscuits results) as JSON-ready data:
    {"format", "version", "recipes": [{"name", "items": [[food, g], ...]}]}.
    names: optional list of names (default 'Renal biscuits N')."""
    out = []
    for i, b in enumerate(results):
        nm = (names[i] if names and i < len(names) and names[i]
              else f"Renal biscuits {i + 1}")
        out.append({"name": nm, "items": [[n, round(float(g), 2)]
                                          for n, g in zip(b[0], b[1])]})
    return {"format": BISCUIT_JSON_FORMAT, "version": 1, "recipes": out}


def biscuits_from_json(d, db, ctx):
    """Inverse of biscuits_to_json, re-scored with the current settings
    (a single recipe {"name", "items"} or a bare [[food, g], ...] list is
    accepted too). Returns (results, names, skipped foods); raises
    ValueError if nothing usable is found."""
    if isinstance(d, dict) and "recipes" in d:
        recs = d["recipes"]
    elif isinstance(d, dict) and "items" in d:
        recs = [d]
    elif isinstance(d, list):
        recs = [{"items": d}]
    else:
        raise ValueError("Not a biscuit recipe file.")
    res, names, skipped = [], [], set()
    for r in recs:
        try:
            items = [(str(n), float(g)) for n, g in r.get("items", [])]
        except (TypeError, ValueError):
            continue
        skipped |= {n for n, g in items if n not in db}
        items = [(n, g) for n, g in merge_duplicates(items)
                 if n in db and g > 0]
        if not items:
            continue
        nm = [n for n, _ in items]
        gg = [g for _, g in items]
        sc, per, kcal = treat_score(nm, gg, [_vec(db[n]) for n in nm], ctx)
        res.append((nm, gg, sc, per, kcal))
        names.append(str(r.get("name") or f"Renal biscuits {len(res)}"))
    if not res:
        raise ValueError("No biscuit recipe with known foods in the file.")
    return res, names, sorted(skipped)


def biscuit_report(results, db, ctx, need_kcal=None):
    """Plain-text report of generated biscuit recipes."""
    L = [f"{len(results)} renal-friendly biscuit recipes, best first. "
         "Treats, not complete food: checked only against the renal limits "
         "per 1000 kcal (phosphorus at or below the stage aim, sodium, "
         "potassium, protein, oxalate). Amounts are raw dough per batch."]
    for i, b in enumerate(results, start=1):
        d = biscuit_details(b, db, ctx, need_kcal)
        L.append("")
        L.append(f"BISCUITS {i}   score {d['score']:.3f}   ({d['mass']:.0f} g "
                 f"dough → ~{d['baked_g']:.0f} g baked, {d['kcal']:.0f} kcal, "
                 f"{d['kcal_g_baked']:.1f} kcal/g baked)")
        w = max(len(n) for n, *_ in d["ingredients"]) + 2
        for n, g, k in d["ingredients"]:
            L.append(f"  {n:<{w}} {g:>6.0f} g  {k:>5} kcal"
                     f"{units_note(n, g)}")
        if d["water_ml"]:
            L.append(f"  {'Water (as needed)':<{w}} {d['water_ml']:>6.0f} ml")
        L.append("  Per 1000 kcal:")
        for lab, u, v, lim, stt in d["nutrients"]:
            L.append(f"    {lab:<22} {v:>8,.0f} {u:<4} {lim:<20} {stt}")
        for nt in d["notes"]:
            L.append("  • " + nt)
    return "\n".join(L)


def biscuit_print_html(b, db, ctx, need_kcal=None, title="Renal-friendly "
                       "dog biscuits", dog_name=""):
    """A4 printable page for one biscuit recipe."""
    import datetime
    d = biscuit_details(b, db, ctx, need_kcal)
    rows = "".join(f"<tr><td>{_esc(n)}</td><td class=n>{g:.0f} g"
                   f"{_esc(units_note(n, g))}</td>"
                   f"<td class=n>{k}</td><td>☐</td></tr>"
                   for n, g, k in d["ingredients"])
    if d["water_ml"]:
        rows += (f"<tr><td>Water (as needed)</td><td class=n>"
                 f"{d['water_ml']:.0f} ml</td><td></td><td>☐</td></tr>")
    nut = "".join(f"<tr><td>{_esc(a)}</td><td>{_esc(u)}</td><td class=n>"
                  f"{v:,.0f}</td><td>{_esc(lim)}</td><td>{_esc(stt)}</td>"
                  "</tr>" for a, u, v, lim, stt in d["nutrients"])
    notes = "".join(f"<li>{_esc(n)}</li>" for n in d["notes"])
    today = datetime.date.today().strftime("%d %b %Y")
    return f"""<!doctype html><html><head><meta charset="utf-8">
<title>{_esc(title)}</title><style>
@page {{ size: A4; margin: 15mm; }}
body {{ font-family: Arial, sans-serif; font-size: 10.5pt; color: #111; }}
h1 {{ font-size: 16pt; margin: 0 0 4pt; }} h2 {{ font-size: 12pt;
margin: 12pt 0 4pt; border-bottom: 1px solid #999; }}
table {{ border-collapse: collapse; width: 100%; }} td, th {{ border: 1px
solid #bbb; padding: 3pt 5pt; text-align: left; }} th {{ background: #eee; }}
.n {{ text-align: right; }} .small {{ font-size: 9pt; color: #444; }}
</style></head><body>
<h1>{_esc(title)}{(' – ' + _esc(dog_name)) if dog_name else ''}</h1>
<div class="small">{_esc(ctx.get('stage_name', ''))} · batch {d['mass']:.0f} g dough ·
{d['kcal']:.0f} kcal · ~{d['baked_g']:.0f} g baked · <b>{d['kcal_g_baked']:.1f} kcal per g of baked biscuit</b>
({d['kcal_g_dough']:.1f} kcal/g dough) ·
printed {today}</div>
<h2>Ingredients</h2><table><tr><th>Ingredient</th><th class=n>Amount</th>
<th class=n>kcal</th><th>✓</th></tr>{rows}</table>
<h2>Renal check (per 1000 kcal)</h2><table><tr><th>Nutrient</th><th>Unit</th>
<th class=n>Value</th><th>Limit</th><th>Status</th></tr>{nut}</table>
<h2>Notes</h2><ul>{notes}</ul>
<p class="small">Approximate tool – not veterinary advice. Treats are not
balanced food; check with your vet.</p></body></html>"""


def fmt_g(g):
    """Grams for weighing: 2 decimals below 2 g, 1 below 10 g (oils,
    supplements), whole grams above – so 2.5 g stays 2.5, not 2."""
    g = float(g or 0)
    if g < 10:
        t = f"{g:.2f}" if g < 2 else f"{g:.1f}"
        return t.rstrip("0").rstrip(".") if "." in t else t
    return f"{g:.0f}"


def batch_meals_text(meals, n):
    """'Meals per day: 2 (set in My dog) – one meal = the day's recipe ÷ 2;
    6 meals = 3 days.'"""
    meals = max(1, int(meals or 1))
    n = max(1, int(n or 1))
    days = n / meals
    return (f"**Meals per day: {meals}** (set in My dog) – one meal = "
            + (f"the day's recipe ÷ {meals}" if meals > 1
               else "the whole day's recipe")
            + f"; {n} meal{'s' if n > 1 else ''} = {days:g} "
            f"day{'s' if days != 1 else ''}.")


def batch_print_html(recipe, db, n, title="Batch cooking", dog_name="",
                     note="", meals=1):
    """A4 kitchen sheet for cooking n meals at once: recipe (per day) ÷
    meals per day = one meal, × n = the batch. Batch amounts with kitchen
    units and tick boxes, total, portion size and energy per portion,
    steps, and portion labels to cut out."""
    import datetime
    n = max(1, int(n or 1))
    meals = max(1, int(meals or 1))
    rows = [(nm, float(g) / meals) for nm, g in recipe
            if nm in db and g and g > 0]
    m = sum(g for _, g in rows)
    kcal = recipe_kcal([r[0] for r in rows], [r[1] for r in rows], db)
    today = datetime.date.today().strftime("%d %b %Y")
    has_u = any(household_units(nm, g * n) for nm, g in rows)
    body = "".join(
        f"<tr><td>{_esc(nm)}</td><td class=n>{fmt_g(g)}</td>"
        f"<td class=n><b>{fmt_g(g * n)}</b></td>"
        + (f"<td>{_esc(household_units(nm, g * n))}</td>" if has_u else "")
        + "<td class=c>☐</td></tr>" for nm, g in rows)
    label = (f"<div class=lab><b>{_esc(note or title)}</b><br>{m:.0f} g · "
             f"{kcal:.0f} kcal<br>Cooked: ____ / ____ / ______</div>")
    labels = "".join(label for _ in range(min(n, 24)))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title><style>
@page {{ size: A4; margin: 15mm; }}
body {{ font-family: Arial, sans-serif; font-size: 11pt; color: #111; }}
h1 {{ font-size: 17pt; margin: 0 0 4pt; }} h2 {{ font-size: 12.5pt;
margin: 14pt 0 4pt; border-bottom: 1px solid #999; }}
table {{ border-collapse: collapse; width: 100%; }} td, th {{ border: 1px
solid #bbb; padding: 4pt 6pt; text-align: left; }} th {{ background: #eee; }}
.n {{ text-align: right; }} .c {{ text-align: center; font-size: 14pt; }}
.small {{ font-size: 9pt; color: #444; }} .big {{ font-size: 13pt; }}
.labs {{ display: flex; flex-wrap: wrap; gap: 6pt; }}
.lab {{ border: 1px dashed #777; padding: 5pt 7pt; width: 30%;
font-size: 9.5pt; box-sizing: border-box; }}
@media print {{ .noprint {{ display: none; }} .labs {{ break-inside: avoid; }} }}
</style></head><body>
<div class="noprint"><button onclick="window.print()">🖨 Print</button></div>
<h1>{_esc(title)}{(' – ' + _esc(dog_name)) if dog_name else ''}</h1>
<div class="small">Batch for {n} meal{'s' if n > 1 else ''} · {_esc(batch_meals_text(meals, n).replace('**', ''))} · printed {today}</div>
{f'<p><b>{_esc(note)}</b></p>' if note else ''}
<p class="big">Cook <b>{m * n:.0f} g</b> in total → <b>{n} portion{'s' if n > 1 else ''} of
{m:.0f} g</b> ({kcal:.0f} kcal each).</p>
<h2>Ingredients</h2><table><tr><th>Ingredient</th><th class=n>One meal g</th>
<th class=n>Batch g</th>{'<th>Units</th>' if has_u else ''}<th>✓</th></tr>
{body}<tr><th>Total</th><th class=n>{m:.0f}</th><th class=n>{m * n:.0f}</th>
{'<th></th>' if has_u else ''}<th></th></tr></table>
<div class="small">Amounts are for cooked foods where the name says so (e.g.
"boiled"). {f'Units: {_esc(UNITS_NOTE)}.' if has_u else ''}</div>
<h2>Steps</h2><ol>
<li>Weigh each ingredient and tick it off.</li>
<li>Cook as usual, then mix everything thoroughly so each portion is the
same.</li>
<li>Weigh the whole batch and divide by {n} for the portion weight (about
{m:.0f} g; cooking can change the weight).</li>
<li>Cool quickly, portion into containers, label and freeze. Thaw in the
fridge.</li></ol>
<h2>Portion labels</h2><div class="labs">{labels}</div>
<p class="small">Approximate tool – not veterinary advice.</p>
</body></html>"""


def improvement_reasons(before, after, n=3):
    diffs = sorted(((before.get(k, 0) - after.get(k, 0), k)
                    for k in set(before) | set(after)), reverse=True)
    return [k for d, k in diffs[:n] if d > 1e-6]


CA_RICH = 5000          # mg Ca per 100 g: a calcium-rich supplement (5 %)


def calcium_supplements(recipe, db, t, min_share=0.4):
    """(share of total calcium, [names]) from calcium-rich supplements and
    binders when they give at least min_share of the recipe's calcium;
    else None."""
    if not t.get("ca"):
        return None
    items, ca = [], 0.0
    for n, g in recipe:
        if n in db and g > 0 and db[n]["category"] in ("supplement",
                                                        "binder"):
            c = db[n]["per100g"].get("ca") or 0
            if c >= CA_RICH:
                items.append(n)
                ca += c * g / 100
    share = ca / t["ca"]
    return (share, items) if items and share >= min_share else None


def water_note(t, miss, need_kcal):
    """Water supplied by the food vs the dog's total daily water need
    (about 1 ml per kcal of energy need)."""
    w = t.get("water") or 0
    if not need_kcal or w <= 0:
        return ""
    unk = bool(miss.get("water"))
    return (f"• Water: the food provides {'≥ ' if unk else '≈ '}{w:.0f} "
            f"ml/day, about {w / need_kcal * 100:.0f}% of the ~"
            f"{need_kcal:.0f} ml a dog this size needs in total – the rest "
            "comes from drinking. More water helps the kidneys: adding warm "
            "water to meals is commonly advised in CKD.")


_MEAT_FISH = re.compile(
    r"\b(chicken|beef|pork|lamb|mutton|turkey|duck|venison|rabbit|fish|"
    r"salmon|tuna|sardines?|cod|mackerel|herring|trout|whitefish|liver|"
    r"heart|kidneys?|tripe|meat|prawns?|shrimps?|mussels?|krill)\b", re.I)


def adds_taurine_carnitine(item):
    """{'taurine', 'carnitine'} the item declares as added: its 'adds'
    field if set, else what its label note mentions (labels of kibbles /
    balancers that add them)."""
    if item.get("adds") is not None:
        return {a for a in ("taurine", "carnitine")
                if a in str(item["adds"]).lower()}
    note = str(item.get("note", "")).lower()
    return {a for a in ("taurine", "carnitine") if a in note and not
            re.search(rf"\b(no|without|free of)\s+(l-)?{a}|{a}\s+(not|"
                      rf"none|free)", note)}


def taurine_carnitine_note(recipe, db):
    """One assessment line when a meat- and fish-free recipe has no food
    that declares added taurine and/or L-carnitine (plant foods contain
    practically none), else ''."""
    names = [n for n, g in recipe if n in db and g and g > 0]
    if not names:
        return ""
    if any(_MEAT_FISH.search(n) and "oil" not in n.lower() for n in names):
        return ""
    have = set()
    for n in names:
        have |= adds_taurine_carnitine(db[n])
    lack = [x for x in ("taurine", "carnitine") if x not in have]
    if not lack:
        return ""
    what = " or ".join("L-carnitine" if x == "carnitine" else x
                       for x in lack)
    return (f"• No added {what}: no food here declares "
            f"{'it' if len(lack) == 1 else 'them'}, and plant foods "
            "contain practically none. Dogs normally make both and there is "
            "no set requirement, but adding them to plant-based diets is a "
            "common precaution (DCM reports) – a balancer or kibble that "
            "adds them covers it. If unsure, ask the vet about a whole-blood "
            "taurine test.")


_PHOSPHATE_SALT = re.compile(
    r"\b((mono|di|tri|tetra)?(calcium|sodium|potassium|magnesium|ammonium|"
    r"iron|ferric)?[\s-]*(hydrogen\s+|dihydrogen\s+)?"
    r"(ortho|pyro|poly|tripoly|hexameta)?phosphates?|phosphoric acid)\b",
    re.I)
_NO_PHOSPHATE = re.compile(r"\b(no|without|free of|free from)\s+(added\s+)?"
                           r"phosphat|phosphate[\s-]*free", re.I)


def phosphate_salts(item):
    """Phosphate additives the item declares (its 'phosphate_salts' field
    if set, else found in its label note); [] if none."""
    v = item.get("phosphate_salts")
    if v is not None:
        return [str(v)] if v not in (False, "", 0) else []
    note = str(item.get("note", ""))
    if _NO_PHOSPHATE.search(note):
        return []
    out = []
    for m in _PHOSPHATE_SALT.finditer(note):
        t = " ".join(m.group(0).split()).lower()
        if t not in out:
            out.append(t)
    return out


def phosphate_note(recipe, db):
    """One assessment line naming foods with added phosphate salts."""
    hits = []
    for n, g in recipe:
        if n in db and g and g > 0:
            s = phosphate_salts(db[n])
            if s:
                hits.append(f"{n} ({', '.join(s)})")
    if not hits:
        return ""
    return ("• Added phosphate salts in: " + "; ".join(hits) + ". Phosphorus "
            "from phosphate additives is readily absorbed (unlike much of "
            "the phosphorus in plant foods), so it counts fully – for a "
            "kidney diet prefer products without them (e.g. a renal "
            "balancer).")


ZN_FE_MARGIN = 1.5      # plant diets: aim this × the AAFCO minimum (advice)


def zinc_iron_note(recipe, db, t, miss, kcal):
    """Advice line when a meat- and fish-free recipe only just meets the
    zinc or iron minimum (phytate lowers their absorption); '' else."""
    names = [n for n, g in recipe if n in db and g and g > 0]
    if not names or kcal <= 0 or any(
            _MEAT_FISH.search(n) and "oil" not in n.lower() for n in names):
        return ""
    low = []
    for k, lab in (("zn", "zinc"), ("fe", "iron")):
        if miss.get(k):
            continue
        per = t[k] / kcal * 1000
        lo = AAFCO[k]
        if lo <= per < ZN_FE_MARGIN * lo:
            low.append(f"{lab} {per:.0f} mg/1000 kcal (minimum {lo:g})")
    if not low:
        return ""
    return ("• Only just above the minimum: " + ", ".join(low) + ". Phytate "
            "in grains, legumes and seeds lowers zinc and iron absorption, "
            "so on plant-based recipes it is sensible to sit comfortably "
            f"above it (about {ZN_FE_MARGIN:g}×) – e.g. with a balancer that "
            "adds them. Advice, not a scored target.")


def assess_recipe(stage_name, recipe, db, t, miss, mass, kcal, need, capr,
                  acid, k1000, renal_mode, stage_note, fat_frac, ranges=None,
                  blood_note="", extended=False, assumed=None):
    """Plain-language assessment notes for a recipe."""
    R = ranges or get_ranges()
    out = [f"{stage_name}: {stage_note}"]
    if blood_note:
        out.append(blood_note)
    out.append("")
    if not kcal or not k1000:
        return "\n".join(out + ["Energy unknown – cannot assess."])
    per = {k: t[k] * k1000 for k in KEYS}

    p_eff = net_p(t) * k1000
    if renal_mode:
        lo, hi = R["p"]
        if p_eff > hi:
            out.append(f"• PHOSPHORUS {p_eff:.0f} mg/1000 kcal"
                       + (" (net of binder)" if t["p_bind"] else "") +
                       " is above "
                       f"the renal range ({lo}–{hi}). Phosphorus restriction "
                       "is the best-supported intervention: reduce "
                       "high-P foods (egg yolk, lentils, chickpeas, oats, "
                       "brown rice, tofu) or ask your vet about a binder.")
        if per["protein"] < R["protein"][0]:
            out.append(f"• PROTEIN is below {R['protein'][0]:g} g/1000 kcal – "
                       "risk of protein malnutrition and muscle loss.")
        elif per["protein"] > R["protein"][1]:
            out.append("• PROTEIN is above the renal range – may worsen "
                       "uraemic signs and adds phosphorus.")
        if per["na"] > R["na"][1]:
            out.append("• SODIUM above renal range – relevant for blood "
                       "pressure. Restrict gradually, not severely.")
        if per["k"] < R["k"][0]:
            out.append("• POTASSIUM below renal range – hypokalaemia is "
                       "common in CKD; supplement only per bloodwork.")
        elif per["k"] > R["k"][1]:
            out.append("• POTASSIUM above renal range – check bloodwork; "
                       "some CKD dogs run high.")
        if per["epa_dha"] < R["epa_dha"][0]:
            basis = ("therapeutic dose ≈ "
                     f"{OMEGA3_DOSE_MG_PER_KG075} mg × BW^0.75 a day, ACVN"
                     if R["epa_dha"][0] > RENAL["epa_dha"][0] else
                     "lowest commercial renal diet - enter body weight for "
                     "the therapeutic dose")
            out.append(f"• EPA+DHA {per['epa_dha']:.0f} mg/1000 kcal is "
                       f"below the {R['epa_dha'][0]:g} floor ({basis}) – add "
                       "long-chain omega-3 (fish or algal oil); agree the "
                       "dose with your vet.")
    else:
        if per["p"] > 2000:
            out.append("• Phosphorus is well above typical maintenance "
                       "levels; consider moderating even at stage 1.")

    if capr is not None and capr < R["ca_p"][0]:
        out.append(f"• Ca:P ratio {capr:.2f} is below {R['ca_p'][0]:g}:1. "
                   "Add P-free "
                   "calcium (calcium carbonate/citrate) rather than bone "
                   "meal, which also adds phosphorus.")
    if (capr is not None and capr > R["ca_p"][1]) or per["ca"] > R["ca_max"]:
        out.append(f"• CALCIUM is high (Ca:P {capr:.2f}, {per['ca']:.0f} "
                   f"mg/1000 kcal; limits {R['ca_p'][1]:g}:1 and "
                   f"{R['ca_max']:g}). In CKD blood "
                   "calcium can rise as well as fall, and high calcium "
                   "with high phosphorus promotes tissue calcification. "
                   "Reduce added calcium unless your vet advises it.")
    if t["p_bind"]:
        binders = [n for n, g in recipe if g > 0 and
                   db[n]["category"] == "binder"]
        ca_binders = [n for n in binders if
                      (db[n]["per100g"]["ca"] or 0) > 0]
        frac = min(t["p_bind"], t["p"]) / t["p"] if t["p"] else 0
        out.append(f"• Phosphate binder ({', '.join(binders)}): estimated "
                   f"to bind ≈{frac * 100:.0f}% of dietary phosphorus. "
                   "This is a human-derived estimate – the real effect is "
                   "judged by serum phosphate, rechecked every 4–6 weeks "
                   "until stable. Give with meals, at the prescribed dose.")
        if frac > 0.5:
            out.append("• The binder estimate exceeds half of dietary "
                       "phosphorus – the dose is probably high for this "
                       "diet, or the estimate overstates binding.")
        if ca_binders:
            out.append("• Calcium-based binder adds calcium (counted in Ca "
                       "and Ca:P above). Ask your vet to monitor (ionised) "
                       "calcium; a non-calcium binder is used if calcium "
                       "rises.")
        if not renal_mode:
            out.append("• A binder is usually only used from stage 2–3 "
                       "onwards, when diet alone does not keep phosphate "
                       "in the IRIS target.")
    low_b = [LABEL[k] for k in WATER_SOLUBLE if per[k] < AAFCO[k]]
    if low_b:
        out.append("• Below AAFCO minimum: " + ", ".join(low_b) +
                   ". CKD increases urinary loss of water-soluble "
                   "vitamins – renal diets are supplemented above these "
                   "minimums (B-complex).")
    for k in ("ca", "mg", "vit_a", "vit_e", "choline"):
        if per[k] < AAFCO[k]:
            out.append(f"• {LABEL[k]} below AAFCO minimum.")
    if per["vit_d"] > AAFCO_MAX["vit_d"]:
        out.append(f"• VITAMIN D {per['vit_d']:.0f} IU/1000 kcal is above "
                   "the AAFCO maximum (750). Excess vitamin D raises "
                   "calcium and phosphorus – a real risk in CKD.")
    elif per["vit_d"] < AAFCO["vit_d"]:
        out.append(f"• Vitamin D {per['vit_d']:.0f} IU/1000 kcal is below "
                   "the AAFCO minimum (125); plant foods contain almost "
                   "none. Cover it only through a vet-approved balancing "
                   "supplement – in CKD, vitamin D is managed by the vet "
                   "(calcitriol is a separate, prescribed treatment).")
    a_supps = [n for n, g in recipe if g > 0 and
               db[n]["category"] == "supplement" and
               (db[n]["per100g"]["vit_a"] or 0) > 0]
    if a_supps:
        out.append("• Vitamin A from supplements (" + ", ".join(a_supps) +
                   ") – UC Davis advises against vitamin A supplements in "
                   "renal failure.")
    if fat_frac > 0.5:
        out.append(f"• Fat provides {fat_frac * 100:.0f}% of calories. "
                   "Higher fat helps energy density and palatability but "
                   "watch for vomiting, diarrhoea, abdominal pain.")
    acid1000 = acid * k1000
    if renal_mode and acid1000 > 0:
        out.append(f"• Net acid load +{acid1000:.0f} mEq/1000 kcal "
                   "(PRAL, indicative). Renal diets are alkalinising; "
                   "potassium citrate is the usual addition if blood "
                   "bicarbonate is low.")
    if need:
        pct = kcal / need * 100
        out.append(f"• This recipe supplies {kcal:.0f} kcal = {pct:.0f}% of "
                   f"the estimated daily need ({need:.0f} kcal). "
                   f"Feed ≈ {need / kcal * mass:.0f} g/day to meet MER.")
    ca_n = calcium_supplements(recipe, db, t)
    if ca_n:
        share, items = ca_n
        out.append(f"• {share * 100:.0f}% of the calcium comes from "
                   f"calcium-rich supplements ({', '.join(items)}). Ask your "
                   "vet to check IONISED calcium (not only total calcium) "
                   "at blood tests – IRIS advises this with calcium-"
                   "containing binders and supplements; hypercalcaemia "
                   "occurs in some CKD dogs.")
    if renal_mode:
        w = water_note(t, miss, need or kcal)
        if w:
            out.append(w)
    for line in (phosphate_note(recipe, db),
                 zinc_iron_note(recipe, db, t, miss, kcal),
                 taurine_carnitine_note(recipe, db)):
        if line:
            out.append(line)
    missing = sorted({n for k in BASE_KEYS for n in miss[k]})
    if missing:
        out.append("• Incomplete data for: " + ", ".join(missing) +
                   " – values marked ≥ are minimums. Shortfalls in those "
                   "nutrients are not scored (only excesses are certain).")
    if extended and k1000:
        out += extended_notes(t, miss, k1000, assumed)
        out += ["", "Not checked: vitamin K, biotin. Amino acids are "
                "totals, not digestible amounts – plant proteins are less "
                "digestible, so a value just above the minimum may not be "
                "enough. A home-made renal diet should be balanced by a vet "
                "nutritionist. Never force-feed (food aversion)."]
    else:
        out += ["", "Not checked: trace minerals (Zn, Cu, Fe, I, Se), "
                "vitamin K, biotin, essential fatty acids, amino-acid "
                "balance (turn on extended nutrients to check most of "
                "these). A home-made renal diet should be balanced by a vet "
                "nutritionist. Never force-feed (food aversion)."]
    return "\n".join(out)


def extended_notes(t, miss, k1000, assumed=None):
    """Notes for the optional amino-acid / linoleic acid / trace-mineral
    check against AAFCO adult minimums (and I, Se maximums)."""
    low, high, unknown = [], [], []
    assumed = assumed or {}
    for k in EXT_KEYS:
        v = t[k] * k1000
        if miss[k]:
            unknown.append(LABEL[k])
            if k in AAFCO_MAX and v > AAFCO_MAX[k]:
                high.append(f"{LABEL[k]} ≥{fmt(v)}")
            continue
        if v < AAFCO[k]:
            low.append(f"{LABEL[k]} {fmt(v)} (min {AAFCO[k]:g})")
        elif k in AAFCO_MAX and v > AAFCO_MAX[k]:
            high.append(f"{LABEL[k]} {fmt(v)} (max {AAFCO_MAX[k]:g})")
    out = []
    if low:
        out.append("• Below AAFCO minimum per 1000 kcal: " + ", ".join(low)
                   + ". A balancing supplement or recipe change is needed.")
    if high:
        out.append("• Above AAFCO maximum per 1000 kcal: " + ", ".join(high)
                   + ".")
    if unknown:
        names = sorted({n for k in EXT_KEYS for n in miss[k]})
        out.append("• Extended nutrients not checked for lack of data: "
                   + ", ".join(unknown) + " (missing in: "
                   + ", ".join(names) + ").")
    elif not low and not high:
        out.append("• Amino acids, linoleic acid and trace minerals meet "
                   "AAFCO adult minimums (totals, not digestible amounts).")
    a_names = sorted({n for k in EXT_KEYS for n in assumed.get(k, [])})
    if a_names:
        out.append("• Assumed to supply exactly the AAFCO minimum of the "
                   "extended nutrients it has no values for (complete "
                   "food): " + ", ".join(a_names) + ". Replace with real "
                   "values from the manufacturer when available.")
    return out


BRK_KEYS = [("kcal", "kcal"), ("protein", "protein"), ("fat", "fat"),
            ("p", "p"), ("ca", "ca"), ("na", "na"), ("k", "k"),
            ("epa", "epa_dha")]
# Ingredient-breakdown columns: (id, heading, width px)
BRK_COLS = [("ing", "Ingredient", 260), ("g", "g", 75),
            ("pw", "% weight", 75), ("kcal", "kcal", 70),
            ("pk", "% kcal", 70), ("protein", "Protein g", 85),
            ("fat", "Fat g", 70), ("p", "P mg", 75), ("pp", "% of P", 70),
            ("ca", "Ca mg", 75), ("na", "Na mg", 70), ("k", "K mg", 70),
            ("epa", "EPA+DHA mg", 95)]
_BRK_SHOWN = {k for _, k in BRK_KEYS}


def breakdown_extra_keys(extended=False):
    """Nutrients added to the breakdown in extended mode: every other
    nutrient (vitamins, minerals, amino acids, trace minerals...)."""
    if not extended:
        return ["oxalate"]
    return [k for k in KEYS if k not in _BRK_SHOWN
            and k not in ("base_meq", "p_bind")]


def breakdown_columns(extended=False):
    """Breakdown columns: the standard ones, plus all other nutrients in
    extended mode."""
    return BRK_COLS + [(k, f"{LABEL[k]} {UNIT[k]}", 95)
                       for k in breakdown_extra_keys(extended)]


def breakdown_rows(recipe, db, mass, t, extended=False):
    """Per-ingredient contribution rows (strings) + TOTAL row. In extended
    mode every nutrient is included; '?' = unknown, '≈' = AAFCO minimum
    assumed (complete food)."""
    extra = breakdown_extra_keys(extended)
    rows = []
    for n, g in recipe:
        if n not in db or g <= 0:
            continue
        v = db[n]["per100g"]
        amt = {c: (None if value(db[n], k) is None else
                   value(db[n], k) * g / 100) for c, k in BRK_KEYS}
        assumed_c = {c for c, k in BRK_KEYS
                     if v[k] is None and value(db[n], k) is not None}

        def f(x, c=None):
            return "?" if x is None else ("≈" if c in assumed_c else "") \
                + fmt(x)

        pk = (amt["kcal"] / t["kcal"] * 100
              if amt["kcal"] is not None and t["kcal"] else None)
        pp = (amt["p"] / t["p"] * 100
              if amt["p"] is not None and t["p"] else None)
        row = (n, fmt(g), f"{g / mass * 100:.1f}", f(amt["kcal"]),
               "?" if pk is None else f"{pk:.0f}", f(amt["protein"]),
               f(amt["fat"]), f(amt["p"]),
               "?" if pp is None else f"{pp:.0f}",
               f(amt["ca"]), f(amt["na"], "na"), f(amt["k"], "k"),
               f(amt["epa"]))
        for k in extra:
            x = value(db[n], k)
            row += ("?" if x is None else
                    ("≈" if v[k] is None else "") + fmt(x * g / 100),)
        rows.append(row)
    total = ("TOTAL", fmt(mass), "100", fmt(t["kcal"]), "100",
             fmt(t["protein"]), fmt(t["fat"]), fmt(t["p"]), "100",
             fmt(t["ca"]), fmt(t["na"]), fmt(t["k"]), fmt(t["epa_dha"]))
    rows.append(total + tuple(fmt(t[k]) for k in extra))
    return rows


# Traffic lights for the ingredient breakdown ------------------------------
# Each nutrient cell is judged on that ingredient's own density (per 1000
# kcal) against the targets, so it shows which ingredients push the recipe
# out of range and which help. 'g' green / 'a' amber / 'r' red / None.
# Limit nutrients (renal protein, P, Na): green <= aim, amber up to max,
# red above max. Needed nutrients (Ca, EPA+DHA, vitamins/minerals): green
# >= minimum, amber 50-100 %, blank below; red only above a maximum.
# Potassium: green in range, amber at 50-100 % of the minimum, red above.
# Red = a cause of a recipe problem: the recipe total is flagged and the
# ingredient supplies >=10 % of it; otherwise a rich ingredient is amber.
# "% of P": red if its share of P is >1.5x its share of kcal.
LIGHT_LIMIT = ("protein", "p", "na")         # high is the problem (renal)
LIGHT_RANGE = ("k",)                          # both ends matter
_COL_KEY = {"protein": "protein", "fat": "fat", "p": "p", "ca": "ca",
            "na": "na", "k": "k", "epa": "epa_dha"}
_MIN_KCAL = 5.0          # per 100 g; below this (salt, minerals) no density


def _light_limit(d, aim, hi):
    if d > hi:
        return "r"
    return "a" if aim is not None and d > aim else "g"


def _light_need(d, lo, hi=None):
    if hi is not None and d > hi:
        return "r"
    if lo is None or lo <= 0:
        return None
    return "g" if d >= lo else ("a" if d >= 0.5 * lo else None)


def nutrient_light(k, d, renal, R, aims):
    """Light for density d (per 1000 kcal) of nutrient k."""
    if k in LIGHT_LIMIT and renal:
        lo, hi = R[k]
        return _light_limit(d, aims.get(k), hi)
    if k == "na":                                # non-renal: AAFCO only
        return None
    if k in LIGHT_RANGE and renal:
        lo, hi = R[k]
        return "r" if d > hi else ("g" if d >= lo else
                                   "a" if d >= 0.5 * lo else None)
    if k == "epa_dha":
        lo, hi = R["epa_dha"]
        return _light_need(d, lo, hi)
    if k == "ca":
        return _light_need(d, AAFCO["ca"], R["ca_max"])
    if k == "oxalate":
        lim = R.get("ox_max", OXALATE_MAX)
        return "r" if d > lim else ("a" if d > 0.5 * lim else "g")
    if k in AAFCO and k not in ("fat",):
        return _light_need(d, AAFCO[k], AAFCO_MAX.get(k))
    return None


_LIGHT_NAME = {"protein": "Protein", "p": "P", "pp": "P share", "ca": "Ca",
               "na": "Na", "k": "K", "epa": "EPA+DHA"}


def light_summary(row_lights, cols):
    """('r'|'a'|'g'|None, text) for one breakdown row - for displays that
    cannot colour individual cells (desktop)."""
    names = {"r": [], "a": [], "g": []}
    for (c, _, _), li in zip(cols, row_lights):
        if li in names:
            names[li].append(_LIGHT_NAME.get(c, LABEL.get(c, c)))
    worst = "r" if names["r"] else "a" if names["a"] else \
        "g" if names["g"] else None
    parts = []
    if names["r"]:
        parts.append("RED " + ", ".join(names["r"]))
    if names["a"]:
        parts.append("amber " + ", ".join(names["a"]))
    return worst, " · ".join(parts) or ("all green" if worst else "")


def breakdown_lights(recipe, db, t, renal, ranges=None, aims=None,
                     extended=False):
    """Light codes aligned with breakdown_rows() (ingredients + TOTAL)."""
    R = ranges or get_ranges()
    aims = aims or {}
    cols = [c for c, _, _ in breakdown_columns(extended)]
    keys = [_COL_KEY.get(c, c if c in KEYS else None) for c in cols]
    # TOTAL: recipe status, as in the composition table
    tot = [None] * len(cols)
    if t["kcal"] > 0:
        f = 1000.0 / t["kcal"]
        tag2 = {"ok": "g", "warn": "a", "bad": "r"}
        for i, k in enumerate(keys):
            if k is None or k == "kcal":
                continue
            v = (max(0.0, t["p"] - t["p_bind"]) if k == "p" else t[k]) * f
            tot[i] = tag2.get(status_for(k, v, renal, R)[1])
    # is the recipe total too HIGH for each column (same rule as ingredients)
    too_high = [False] * len(cols)
    if t["kcal"] > 0:
        for i, k in enumerate(keys):
            if k is None or k == "kcal":
                continue
            v = (max(0.0, t["p"] - t["p_bind"]) if k == "p" else t[k]) * f
            too_high[i] = nutrient_light(k, v, renal, R, aims) == "r"
    out = []
    for n, g in recipe:
        if n not in db or g <= 0:
            continue
        it = db[n]
        kc = it["per100g"]["kcal"] or 0.0
        row = [None] * len(cols)
        for i, (c, k) in enumerate(zip(cols, keys)):
            if c == "pp":                         # share of P vs share of kcal
                p, tk, tp = value(it, "p"), t["kcal"], t["p"]
                if p is not None and tp > 0 and tk > 0:
                    sp = p * g / 100 / tp
                    sk = kc * g / 100 / tk
                    r_ = sp / sk if sk > 0 else (9 if sp > 0.05 else 0)
                    row[i] = "r" if r_ > 1.5 else "a" if r_ > 1.0 else "g"
                continue
            if k == "oxalate":                    # judged per 100 g of food
                x = value(it, k)
                if x is not None:
                    row[i] = ("r" if x >= HIGH_OXALATE else
                              "a" if x >= 25 else "g")
                continue
            if k is None or k == "kcal" or kc < _MIN_KCAL:
                continue
            x = value(it, k)
            if x is None:
                continue
            li = nutrient_light(k, x * 1000.0 / kc, renal, R, aims)
            # red = a cause of a recipe problem: the recipe total is TOO
            # HIGH for this nutrient (same test, on the total) AND this is a
            # noticeable source (>=10 %); otherwise a rich ingredient is
            # amber (e.g. a sodium-rich food when the recipe is low in Na)
            if li == "r" and (not too_high[i] or
                              (t[k] > 0 and x * g / 100 / t[k] < 0.10)):
                li = "a"
            row[i] = li
        if "pp" in cols:                          # P share follows P status
            j = cols.index("pp")
            p_tot = t["p"]
            share = (value(it, "p") or 0.0) * g / 100 / p_tot if p_tot else 0
            if row[j] == "r" and (not too_high[cols.index("p")]
                                  or share < 0.10):
                row[j] = "a"
        out.append(row)
    out.append(tot)
    return out

def food_limit_status(grams, max_g):
    """Status text for the daily amount against the food limit."""
    if not max_g or grams is None:
        return ""
    if grams <= max_g:
        return f"within the {max_g:g} g/day limit"
    return (f"{grams - max_g:.0f} g over the {max_g:g} g/day limit – make it "
            "more energy-dense (less vegetable, a little more oil)")


def analyse_recipe(recipe, db, need, stage_name, sctx=None, meals=1):
    """Everything the results screens show, independent of the GUI.
    Returns dict: mass, totals, missing, summary [(name, unit, value,
    status)], rows [(values11, tag)] (… Per day, Per meal …), breakdown,
    notes. meals = meals per day (per-meal amounts = per day / meals)."""
    meals = max(1, int(meals or 1))
    ensure_caps(db)
    renal_mode, stage_note = STAGES[stage_name]
    if sctx and "renal" in sctx:
        renal_mode = sctx["renal"]
    ranges = get_ranges(sctx)
    mass, t, miss = compute(recipe, db)
    extended = bool((sctx or {}).get("extended"))
    res = {"mass": mass, "totals": t, "missing": miss, "summary": [],
           "meals": meals,
           "rows": [], "breakdown": [], "score": None, "terms": {},
           "breakdown_cols": breakdown_columns(extended)}
    if mass <= 0:
        res["notes"] = ("Add ingredients to the recipe.\n\nStage guidance: "
                        + stage_note)
        return res
    kcal = t["kcal"]
    dm = mass - t["water"]
    k1000 = 1000.0 / kcal if kcal > 0 else None
    day = need / 1000.0 if need else None
    prot_me = 3.5 * t["protein"]
    fat_me = 8.5 * t["fat"]
    carb_me = 3.5 * max(0.0, t["carb"] - t["fibre"])
    me_sum = prot_me + fat_me + carb_me or 1
    capr = t["ca"] / t["p"] if t["p"] else None
    acid = pral(t)
    summary = [
        ("Recipe weight", "g", fmt(mass), ""),
        ("Dry matter", "g", f"{fmt(dm)}  ({dm / mass * 100:.0f}% of weight)",
         ""),
        ("Energy density", "kcal/g", f"{kcal / mass:.2f} as fed, "
                                     f"{kcal / dm:.2f} DM" if dm > 0 else
         f"{kcal / mass:.2f}", ""),
        ("Energy split (protein/fat/carb)", "% ME",
         f"{prot_me / me_sum * 100:.0f} / {fat_me / me_sum * 100:.0f} / "
         f"{carb_me / me_sum * 100:.0f}", ""),
        ("Ca : P ratio", "", fmt(capr) + f"  (target {ranges['ca_p'][0]:g}–"
         f"{ranges['ca_p'][1]:g} : 1)", ""),
        ("Phosphorus net of binder (est.)", "mg/1000 kcal",
         (fmt(net_p(t) * k1000) + f"  (binds ≈{fmt(min(t['p_bind'], t['p']))}"
          " mg)") if (t["p_bind"] and k1000) else "no binder", ""),
        ("Acid load (PRAL − added alkali)", "mEq/1000 kcal",
         fmt(acid * k1000) if k1000 else "–", ""),
        ("Energy requirement (MER)", "kcal/day", fmt(need), ""),
        ("Recipe needed to meet MER", "g/day",
         fmt(need / kcal * mass) if kcal > 0 and need else "–",
         food_limit_status(need / kcal * mass if kcal > 0 and need else None,
                           (sctx or {}).get("max_g"))),
    ]
    if meals > 1 and kcal > 0 and need:
        summary.append((f"Per meal ({meals} meals/day)", "g · kcal",
                        f"{fmt(need / kcal * mass / meals)} g · "
                        f"{fmt(need / meals)} kcal", ""))
    if sctx and sctx["kcal_target"] > 0:
        names = [n for n, g in recipe if n in db]
        sc, terms = score_amounts([g for n, g in recipe if n in db],
                                  [_vec(db[n]) for n in names], sctx)
        res["score"], res["terms"] = sc, terms
        res["rating"], res["rating_parts"] = recipe_rating(
            names, [g for n, g in recipe if n in db], db, sctx)
        res["energy_text"], res["energy_tag"] = energy_of_target(
            kcal, sctx["kcal_target"])
        top = [k for k, v in sorted(terms.items(), key=lambda kv: -kv[1])
               if v > 1e-3][:3]
        summary.insert(0, ("Score (0 = all targets met)", "", f"{sc:.3f}",
                           "gaps: " + ", ".join(top) if top
                           else "all targets met"))
        rt, rp = recipe_rating(names, [g for n, g in recipe if n in db], db,
                               sctx)
        summary.insert(1, ("Rating (tie-breaker, higher = better)", "",
                           f"{rt:.0f}/100", " · ".join(
                               f"{RATING_LABELS[k]} {rp[k] * 100:.0f}%"
                               for k in RATING_W)))
    res["summary"] = summary

    assumed = assumed_in(recipe, db)
    for k in visible_keys(extended):
        if k in ("base_meq", "p_bind") and t[k] == 0:
            continue
        inc = "≥" if miss[k] else ""
        per100 = t[k] / mass * 100
        perdm = t[k] / dm * 100 if dm > 0 else None
        p1000 = t[k] * k1000 if k1000 else None
        pday = p1000 * day if (p1000 is not None and day) else None
        renal = (f"{ranges[k][0]:g}–{ranges[k][1]:g}" if k in RENAL else "")
        aafco = f"{AAFCO[k]:g}" if k in AAFCO else ""
        st, tag = ("", "")
        if p1000 is not None and k not in ("kcal", "p_bind"):
            st, tag = status_for(k, p1000, renal_mode, ranges)
        if miss[k]:
            st = (st + "; " if st else "") + f"data missing ({len(miss[k])})"
            if tag == "ok":
                tag = "warn"
        if assumed.get(k):
            st = (st + "; " if st else "") + \
                f"AAFCO min assumed ({len(assumed[k])})"
        pmeal = pday / meals if pday is not None else None
        res["rows"].append(((LABEL[k], UNIT[k], inc + fmt(t[k]),
                             inc + fmt(per100), inc + fmt(perdm),
                             inc + fmt(p1000), inc + fmt(pday),
                             inc + fmt(pmeal), renal, aafco,
                             st), tag))
    res["breakdown"] = breakdown_rows(recipe, db, mass, t, extended)
    res["breakdown_lights"] = breakdown_lights(
        recipe, db, t, renal_mode, ranges,
        (sctx or {}).get("aims") or AIMS.get(stage_name, {}), extended)
    res["notes"] = assess_recipe(stage_name, recipe, db, t, miss, mass, kcal,
                                 need, capr, acid, k1000, renal_mode,
                                 stage_note, fat_me / me_sum, ranges,
                                 (sctx or {}).get("blood_note", ""), extended,
                                 assumed)
    # ---- oxalate
    ox_lim = ranges.get("ox_max", OXALATE_MAX)
    ox1000 = t["oxalate"] * k1000 if k1000 else 0.0
    hi_ox = [(n, value(db[n], "oxalate")) for n, g in recipe
             if n in db and g > 0 and (value(db[n], "oxalate") or 0)
             >= HIGH_OXALATE]
    if hi_ox or ox1000 > ox_lim:
        res["notes"] += (
            f"\n• Oxalate {ox1000:.0f} mg/1000 kcal (app limit {ox_lim:g})"
            + (". High-oxalate ingredients: " + ", ".join(
                f"{n} (~{v:.0f} mg/100 g)" for n, v in hi_ox) if hi_ox
               else "")
            + ". Dietary oxalate can form calcium-oxalate crystals; with "
              "reduced kidney function they can damage the tubules. Prefer "
              "low-oxalate foods (e.g. cauliflower, cabbage, courgette, "
              "squash, white rice, eggs).")
    if miss.get("oxalate"):
        res["notes"] += ("\n• Oxalate unknown for " +
                         ", ".join(miss["oxalate"]) + ".")
    zero = sorted({n for k in ASSUME_ZERO for n in assumed.get(k, [])})
    if zero:
        res["notes"] += ("\n• EPA+DHA not declared for " + ", ".join(zero) +
                         " – counted as 0 (no AAFCO minimum, so a complete "
                         "food need not contain any). Ask the manufacturer.")
    core = {k: v for k, v in assumed.items() if k in ASSUME_CORE and v}
    if core:
        foods = sorted({n for v in core.values() for n in v})
        res["notes"] += ("\n• " + ", ".join(LABEL[k] for k in core) +
                         " not declared for " + ", ".join(foods) +
                         " – taken at the AAFCO minimum (complete food). Ask "
                         "the manufacturer for the real values.")
    # foods toxic to dogs first (TOXIC_FOODS), whatever else the notes say
    tox = toxic_foods_in([n for n, g in recipe if g])
    if tox:
        res["notes"] = "\n".join(
            f"• ⚠ {'TOXIC FOR DOGS – remove' if lv == 'toxic' else 'Caution'}"
            f": {n} – {t}." for n, lv, t in tox) + "\n" + res["notes"]
    return res


# the nutrients the phone app shows as "Key nutrients" (same set everywhere)
KEY_NUTRIENT_KEYS = ("kcal", "protein", "fat", "p", "ca", "na", "k",
                     "epa_dha")


def key_nutrients_in_range(res):
    """(in range, with a target, ["Calcium below", ...]) for the key
    nutrients of an analyse_recipe() result."""
    labels = {LABEL[k] for k in KEY_NUTRIENT_KEYS if k in LABEL}
    ok, n, off = 0, 0, []
    for r, _tag in res.get("rows", []):
        st = (r[-1] or "") if r[0] in labels else ""
        if not st:
            continue                      # no target for this nutrient
        n += 1
        if "above" in st:
            off.append(f"{r[0]} above")
        elif "below" in st:
            off.append(f"{r[0]} below")
        else:
            ok += 1
    return ok, n, off


def recipe_kcal(names, grams, db):
    """Total kcal of a recipe."""
    return sum((db[n]["per100g"]["kcal"] or 0) * g / 100
               for n, g in zip(names, grams) if n in db)


def energy_of_target(kcal, target, short=False):
    """(text, tag) for the energy against the target: 'Energy 100% of
    target (430 of 430 kcal)' (short: 'energy 100%'); tag 'ok' within
    ±5 %, 'warn' within ±15 %, else 'bad'."""
    if not target or target <= 0:
        return ("", "")
    pct = kcal / target * 100
    tag = ("ok" if abs(pct - 100) <= 5 else
           "warn" if abs(pct - 100) <= 15 else "bad")
    if short:
        return f"energy {pct:.0f}%", tag
    return (f"Energy {pct:.0f}% of target ({kcal:.0f} of {target:.0f} kcal)",
            tag)


def assessment_head(res):
    """Lines ('• ...') that open the assessment: score, rating and how many
    key nutrients are within range."""
    out = []
    extra = {lbl.split(" (")[0]: note for lbl, _, _, note in
             res.get("summary", []) if lbl.startswith(("Score", "Rating"))}
    if res.get("score") is not None:
        out.append(f"• Score {res['score']:.3f} (0 = every target met)"
                   + (f" – {extra['Score']}" if extra.get("Score") else ""))
    if res.get("rating") is not None:
        out.append(f"• Rating {res['rating']:.0f}/100 (higher = better)"
                   + (f" – {extra['Rating']}" if extra.get("Rating") else ""))
    if res.get("energy_text"):
        hint = {"ok": "", "warn": " – a little off: scale the recipe",
                "bad": " – scale the recipe (the score counts this "
                       "too)"}[res["energy_tag"]]
        out.append(f"• {res['energy_text']}{hint}")
    ok, n, off = key_nutrients_in_range(res)
    if n:
        out.append(f"• Key nutrients within range: {ok} of {n}"
                   + (" – outside: " + ", ".join(off) if off else ""))
    return out


LABEL_FIELDS = [("moist", "Moisture %"), ("protein", "Crude protein %"),
                ("fat", "Crude fat / oils %"), ("fibre", "Crude fibre %"),
                ("ash", "Crude ash %"), ("ca", "Calcium %"),
                ("p", "Phosphorus %"), ("na", "Sodium %"),
                ("k", "Potassium %"), ("mg", "Magnesium %"),
                ("epa_dha", "EPA + DHA %"), ("kcalkg", "Energy kcal/kg"),
                ("vitA_iu", "Vitamin A IU/kg"),
                ("vitD_iu", "Vitamin D3 IU/kg"),
                ("vitE_mg", "Vitamin E mg/kg (or IU/kg)"),
                ("choline_mg", "Choline mg/kg")]


def per100g_from_label(v):
    """Pet-food label (as-fed %, per-kg values; None = not stated) ->
    per-100 g nutrient dict. kcal estimated with modified Atwater factors
    if not given."""
    per = {k: None for k in KEYS}
    per.update(epa_dha=None, base_meq=0.0, p_bind=0.0)
    per["water"] = v["moist"]
    per["protein"] = v["protein"]
    per["fat"] = v["fat"]
    per["fibre"] = v["fibre"]
    core = [v[x] for x in ("moist", "protein", "fat", "fibre", "ash")]
    nfe = None
    if all(x is not None for x in core):
        nfe = max(0.0, 100 - sum(core))
        per["carb"] = nfe + v["fibre"]
    for k in ("ca", "p", "na", "k", "mg", "epa_dha"):
        if v[k] is not None:
            per[k] = v[k] * 1000.0          # % -> mg/100 g
    if v["kcalkg"] is not None:
        per["kcal"] = v["kcalkg"] / 10.0
    elif nfe is not None:
        per["kcal"] = 3.5 * v["protein"] + 8.5 * v["fat"] + 3.5 * nfe
    if v["vitA_iu"] is not None:
        per["vit_a"] = v["vitA_iu"] * 0.3 / 10.0  # IU/kg -> µg/100 g
    if v["vitD_iu"] is not None:
        per["vit_d"] = v["vitD_iu"] / 10.0        # IU/kg -> IU/100 g
    if v["vitE_mg"] is not None:      # pet-food vit E is the acetate:
        per["vit_e"] = v["vitE_mg"] / 10.0        # 1 mg = 1 IU
    if v["choline_mg"] is not None:
        per["choline"] = v["choline_mg"] / 10.0
    return per



# --------------------------------------------------------------------------
# Blood results -> stage, ranges, aims, priorities
# --------------------------------------------------------------------------
# Inputs use UK units. Thresholds: IRIS staging (creatinine, SDMA, UPC,
# blood pressure, phosphate targets by stage, bicarbonate 18-24 mmol/L);
# other cut-offs are typical canine reference intervals - labs differ, so
# the lab's own range wins. The size of each adjustment is this app's
# judgement, not a published rule. Everything here is for discussion with
# the vet, not a substitute for it.
BLOOD_FIELDS = [
    # key, label, unit, typical reference / IRIS cut-offs (text)
    ("creat", "Creatinine", "µmol/L", "IRIS: <125 st1, 125–250 st2, 251–440 st3, >440 st4"),
    ("sdma", "SDMA", "µg/dL", "IRIS: <18 st1, 18–35 st2, 36–54 st3, >54 st4"),
    ("phos", "Phosphate", "mmol/L", "IRIS target 0.9–1.5 (st1–2), <1.6 (st3), <1.9 (st4)"),
    ("upc", "Urine protein:creatinine (UPC)", "", "<0.2 normal, 0.2–0.5 borderline, >0.5 proteinuric"),
    ("urea", "Urea", "mmol/L", "typical ~2.5–9.6"),
    ("alb", "Albumin", "g/L", "typical ~23–40"),
    ("k", "Potassium", "mmol/L", "typical ~3.5–5.8"),
    ("tco2", "Bicarbonate / total CO2", "mmol/L", "IRIS target 18–24"),
    ("ica", "Ionised calcium", "mmol/L", "typical ~1.20–1.45"),
    ("tca", "Total calcium", "mmol/L", "typical ~2.2–3.0"),
    ("sbp", "Systolic blood pressure", "mmHg", "IRIS: <140 normal, 140–159 pre-, 160–179 hypertensive, ≥180 severe"),
    ("pcv", "PCV / haematocrit", "%", "typical ~37–55"),
    ("bcs", "Body condition score", "1–9", "ideal 4–5"),
    ("mcs", "Muscle condition (vet's score)", "0–3",
     "0 normal, 1 mild, 2 moderate, 3 severe muscle loss"),
]
DOG_PREF = "web_dog"     # My Dog + bloods, shared by the web and desktop apps


BLOOD_HISTORY_PATH = os.path.join(_prefs_dir(), "blood_history.json")
BLOOD_HISTORY_FORMAT = "renalfood-blood-history"


def blood_entry(bloods):
    """A clean history entry: date, weight trend and the numeric results
    (blank tests left out)."""
    b = bloods or {}
    e = {"date": str(b.get("date") or "").strip(),
         "weight_trend": b.get("weight_trend") or "stable"}
    for k, *_ in BLOOD_FIELDS:
        v = b.get(k)
        if isinstance(v, (int, float)) and v == v:
            e[k] = float(v)
    return e


def blood_entry_has_values(e):
    return any(isinstance((e or {}).get(k), (int, float))
               for k, *_ in BLOOD_FIELDS)


def blood_history_from_json(d):
    """Entries from a history file's data (also a bare list), sorted by
    date (oldest first); entries without results are dropped."""
    if isinstance(d, dict):
        d = d.get("entries", [])
    if not isinstance(d, list):
        raise ValueError("Not a blood results history file.")
    out = [blood_entry(e) for e in d if isinstance(e, dict)]
    out = [e for e in out if blood_entry_has_values(e)]
    return sorted(out, key=lambda e: e["date"] or "")


def blood_history_to_json(entries):
    return {"format": BLOOD_HISTORY_FORMAT, "version": 1,
            "entries": sorted((blood_entry(e) for e in entries),
                              key=lambda e: e["date"] or "")}


def load_blood_history(path=None):
    """The blood results history on disk ([] if none)."""
    try:
        with open(path or BLOOD_HISTORY_PATH, encoding="utf-8") as f:
            return blood_history_from_json(json.load(f))
    except (OSError, ValueError):
        return []


def save_blood_history(entries, path=None):
    """Write the history file; returns the path or raises OSError."""
    path = path or BLOOD_HISTORY_PATH
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(blood_history_to_json(entries), f, indent=1,
                  ensure_ascii=False)
    os.replace(tmp, path)
    return path


def add_blood_entry(entries, bloods):
    """History with these results added (an entry with the same date is
    replaced). Raises ValueError without a date or any result."""
    e = blood_entry(bloods)
    if not blood_entry_has_values(e):
        raise ValueError("Enter at least one result.")
    if not e["date"]:
        raise ValueError("Enter the test date.")
    out = [x for x in entries if x.get("date") != e["date"]] + [e]
    return sorted(out, key=lambda x: x["date"] or "")


def current_bloods(stored, history):
    """The results to show: the most recent in the history, unless the
    stored (last entered) ones are newer or not dated."""
    st_ = stored or {}
    if not history:
        return st_
    last = history[-1]
    if blood_entry_has_values(st_) and (
            (st_.get("date") or "") > (last.get("date") or "")
            or (not st_.get("date") and not any(
                blood_entry(st_) == e for e in history))):
        return st_
    return dict(last)


def blood_history_rows(entries):
    """Table rows for the history, newest date first: (test, unit,
    value per date...) for every test with at least one result; header
    = ['Test', 'Unit'] + dates."""
    ents = sorted(entries, key=lambda e: e.get("date") or "", reverse=True)
    head = ["Test", "Unit"] + [e.get("date") or "?" for e in ents]
    rows = []
    for k, lab, u, _ in BLOOD_FIELDS:
        vals = [e.get(k) for e in ents]
        if any(isinstance(v, (int, float)) for v in vals):
            rows.append([lab, u] + ["" if v is None else f"{v:g}"
                                    for v in vals])
    if any(e.get("weight_trend", "stable") != "stable" for e in ents):
        rows.append(["Weight trend", ""] + [e.get("weight_trend", "")
                                            for e in ents])
    return head, rows


def blood_summary(bloods, score_ctx=None):
    """One line for My Dog: the remembered results and whether the targets
    in use are adapted from them ('' if nothing entered)."""
    bl = bloods or {}
    vals = [f"{lab.split(' (')[0].split(' / ')[0]} {bl[k]:g}"
            + (f" {u}" if u and u not in ("1–9", "0–3") else "")
            for k, lab, u, _ in BLOOD_FIELDS
            if isinstance(bl.get(k), (int, float))]
    if not vals:
        return ""
    ap = (score_ctx or {}).get("bloods") or {}
    same = ap and all(ap.get(k) == bl.get(k) for k, *_ in BLOOD_FIELDS)
    return ((f"{bl['date']}: " if bl.get("date") else "") + ", ".join(vals)
            + (" · targets adapted from these ✓" if same else
               " · not applied to the targets"))


STAGE_NAMES = {1: "Stage 1 – non-proteinuric", 2: "Stage 2", 3: "Stage 3",
               4: "Stage 4"}
PHOS_TARGET = {1: (0.9, 1.5), 2: (0.9, 1.5), 3: (0.9, 1.6), 4: (0.9, 1.9)}


def _num(x):
    try:
        return None if x is None or x == "" else float(x)
    except (TypeError, ValueError):
        return None


def adapt_from_bloods(b, current_stage="Stage 2"):
    """b: dict of BLOOD_FIELDS keys (None = not tested) plus optional
    'weight_trend' ('stable'|'losing'|'gaining') and 'date'.
    Returns dict: stage, renal_force, aims, ranges, weights, mer_delta,
    findings [(test, value, reference, finding, change)], changes
    [(target, default, adapted)], note (one line)."""
    v = {k: _num(b.get(k)) for k, *_ in BLOOD_FIELDS}
    trend = b.get("weight_trend") or "stable"
    F = []                                    # findings

    def unit(k):
        return next(u for kk, _, u, _ in BLOOD_FIELDS if kk == k)

    def ref(k):
        return next(r for kk, _, _, r in BLOOD_FIELDS if kk == k)

    def fv(k):
        return f"{v[k]:g} {unit(k)}".strip()

    # ---- stage
    st_c = st_s = None
    if v["creat"] is not None:
        c = v["creat"]
        st_c = 1 if c < 125 else 2 if c <= 250 else 3 if c <= 440 else 4
        F.append(("Creatinine", fv("creat"), ref("creat"),
                  f"IRIS stage {st_c} range", ""))
    if v["sdma"] is not None:
        sd = v["sdma"]
        st_s = 1 if sd < 18 else 2 if sd <= 35 else 3 if sd <= 54 else 4
        F.append(("SDMA", fv("sdma"), ref("sdma"), f"IRIS stage {st_s} range",
                  "SDMA higher than creatinine stage → treat as the higher "
                  "stage (IRIS)" if st_c and st_s > st_c else ""))
    if st_c or st_s:
        n = max(x for x in (st_c, st_s) if x)
    else:
        n = next((k for k, nm in STAGE_NAMES.items() if nm == current_stage),
                 1 if current_stage.startswith("Stage 1") else 2)
    proteinuric = v["upc"] is not None and v["upc"] > 0.5
    stage = ("Stage 1 – proteinuric" if n == 1 and proteinuric
             else STAGE_NAMES[n])
    renal = STAGES[stage][0]
    renal_force = False

    aims = dict(AIMS[stage]) or {}
    R = {**RENAL, **DEFAULT_LIMITS}
    W = dict(OPT_WEIGHTS)
    mer_delta = 0.0

    # ---- phosphate
    if v["phos"] is not None:
        lo_t, hi_t = PHOS_TARGET[n]
        ph = v["phos"]
        base = aims.get("p", 900)
        if ph > hi_t:
            if not renal:
                renal_force = True
                aims.setdefault("protein", 45)
            ex = ph - hi_t
            cut = 150 if ex <= 0.2 else 250 if ex <= 0.5 else 350
            aims["p"] = max(450, base - cut)
            R["p"] = (400, aims["p"] + 150)
            W["phosphorus"] *= 2
            F.append(("Phosphate", fv("phos"), f"target {lo_t}–{hi_t}",
                      f"ABOVE target by {ex:.2f}",
                      f"Phosphorus aim → {aims['p']}, max → {R['p'][1]} "
                      "mg/1000 kcal. If still above target after 4–6 weeks "
                      "the vet may add a phosphate binder."))
        elif ph < lo_t:
            aims["p"] = min(1200, base + 200)
            R["p"] = (aims["p"] - 200, 1200)
            F.append(("Phosphate", fv("phos"), f"target {lo_t}–{hi_t}",
                      "BELOW target – probably over-restricted",
                      f"Phosphorus aim → {aims['p']}, min → {R['p'][0]}."))
        else:
            F.append(("Phosphate", fv("phos"), f"target {lo_t}–{hi_t}",
                      "within target", "Keep current phosphorus."))

    # ---- protein: proteinuria -> urea -> albumin (albumin sets the floor)
    p_lo, p_hi = R["protein"]
    if v["upc"] is not None:
        u = v["upc"]
        if u > 0.5:
            aims["protein"] = min(aims.get("protein", 45), 35)
            p_hi = 45
            W["protein"] *= 1.5
            F.append(("UPC", fv("upc"), ref("upc"), "PROTEINURIC",
                      "Protein aim → 35, max → 45 g/1000 kcal; omega-3 kept "
                      "up. The vet usually adds an ACE-inhibitor/ARB."))
            R["epa_dha"] = (max(R["epa_dha"][0], 300), R["epa_dha"][1])
        elif u >= 0.2:
            F.append(("UPC", fv("upc"), ref("upc"), "borderline",
                      "No change; recheck."))
        else:
            F.append(("UPC", fv("upc"), ref("upc"), "normal", ""))
    if v["urea"] is not None and renal | renal_force:
        if v["urea"] > 15:
            aims["protein"] = max(30, aims.get("protein", 45) - 5)
            F.append(("Urea", fv("urea"), ref("urea"), "HIGH",
                      f"Protein aim → {aims['protein']} g/1000 kcal (more so "
                      "if nausea, poor appetite, ammonia breath)."))
        elif v["urea"] > 9.6:
            F.append(("Urea", fv("urea"), ref("urea"),
                      "raised – expected in CKD",
                      "No change unless uraemic signs."))
        else:
            F.append(("Urea", fv("urea"), ref("urea"), "normal", ""))
    low_alb = v["alb"] is not None and v["alb"] < 25
    if v["alb"] is not None:
        if low_alb:
            p_lo = max(p_lo, 35)
            aims["protein"] = max(aims.get("protein", 40), 40)
            F.append(("Albumin", fv("alb"), ref("alb"), "LOW",
                      "Protein min → 35, aim ≥ 40 g/1000 kcal – do not cut "
                      "protein further; check energy intake. With "
                      "proteinuria this needs the vet promptly."))
        else:
            F.append(("Albumin", fv("alb"), ref("alb"), "ok", ""))
    wt_txt = trend if v["bcs"] is None else f"{trend}, BCS {v['bcs']:g}"
    if trend == "losing" or (v["bcs"] is not None and v["bcs"] < 4):
        p_lo = max(p_lo, 35)
        mer_delta += 0.2
        F.append(("Weight / BCS", wt_txt, "ideal BCS 4–5",
                  "losing weight / thin",
                  "MER factor +0.2, protein min → 35 g/1000 kcal."))
    elif v["bcs"] is not None and v["bcs"] >= 8:
        mer_delta -= 0.1
        F.append(("Weight / BCS", wt_txt, "ideal BCS 4–5", "obese",
                  "MER factor −0.1 – slow, vet-supervised loss only."))
    elif trend == "gaining" or (v["bcs"] is not None and v["bcs"] > 5):
        F.append(("Weight / BCS", wt_txt, "ideal BCS 4–5",
                  "slightly heavy" if v["bcs"] is not None and v["bcs"] > 5
                  else "gaining",
                  "No energy cut: in CKD dogs a slightly heavy condition "
                  "(BCS 6–7) was linked to longer survival – avoid slimming "
                  "below BCS 5. Reduce only if BCS reaches 8."))
    # muscle: any loss was linked to shorter survival (PLOS One 2020)
    if v["mcs"] is not None:
        m = v["mcs"]
        if m >= 1:
            p_lo = max(p_lo, 35 if m < 2 else 40)
            aims["protein"] = max(aims.get("protein", 45), p_lo + 10)
            add = 0.1 if m < 2 else 0.2
            mer_delta = max(mer_delta, add) if mer_delta >= 0 else add
            F.append(("Muscle condition", f"{m:g}", ref("mcs"),
                      ["", "mild", "moderate", "severe"][min(3, int(m))]
                      + " muscle loss",
                      f"Protein min → {p_lo}, aim ≥ {aims['protein']} g/1000 "
                      f"kcal; MER factor +{add:.1f}. Do not restrict protein "
                      "further; check appetite and energy intake with the "
                      "vet."))
        else:
            F.append(("Muscle condition", f"{m:g}", ref("mcs"), "normal",
                      ""))
    if p_lo > p_hi:
        p_hi = p_lo + 10
    if aims.get("protein", 0) > p_hi:
        aims["protein"] = p_hi
    if "protein" in aims and aims["protein"] < p_lo + 5:
        aims["protein"] = min(p_hi, p_lo + 5)   # weight loss/low albumin win
    R["protein"] = (p_lo, p_hi)

    # ---- potassium
    if v["k"] is not None:
        if v["k"] < 3.5:
            R["k"] = (1500, R["k"][1])
            W["potassium"] *= 3
            F.append(("Potassium", fv("k"), ref("k"), "LOW",
                      "Potassium min → 1500 mg/1000 kcal. The vet may "
                      "prescribe potassium (gluconate/citrate) – add it at "
                      "that dose and lock it."))
        elif v["k"] > 5.5:
            R["k"] = (R["k"][0], 1300)
            W["potassium"] *= 3
            F.append(("Potassium", fv("k"), ref("k"), "HIGH",
                      "Potassium max → 1300 mg/1000 kcal; avoid spinach, "
                      "potato, beet greens, banana; boil and drain "
                      "vegetables; no potassium citrate."))
        elif v["k"] > 5.1:
            R["k"] = (R["k"][0], 1700)
            W["potassium"] *= 1.5
            F.append(("Potassium", fv("k"), ref("k"), "high-normal",
                      "Potassium max → 1700 mg/1000 kcal; no added "
                      "potassium (citrate/gluconate) and go easy on "
                      "potassium-rich balancers and fruit; recheck. "
                      "(Potassium > 5.1 was linked to faster progression – "
                      "Miyakawa 2021.)"))
        else:
            F.append(("Potassium", fv("k"), ref("k"), "ok", ""))

    # ---- acid-base
    if v["tco2"] is not None:
        if v["tco2"] < 18:
            W["acid"] = 2.0
            F.append(("Bicarbonate", fv("tco2"), ref("tco2"),
                      "LOW – metabolic acidosis",
                      "Acid-load priority on (prefers alkalinising "
                      "recipes). Avoid methionine-rich supplements; the vet "
                      "may prescribe potassium citrate or sodium "
                      "bicarbonate."))
        elif v["tco2"] > 24:
            F.append(("Bicarbonate", fv("tco2"), ref("tco2"), "high",
                      "Do not add alkalinisers."))
        else:
            F.append(("Bicarbonate", fv("tco2"), ref("tco2"), "ok", ""))

    # ---- calcium (ionised preferred)
    ca_state = None
    if v["ica"] is not None:
        ca_state = "high" if v["ica"] > 1.45 else "low" if v["ica"] < 1.20 \
            else "ok"
        ca_row = ("Ionised calcium", fv("ica"), ref("ica"))
    elif v["tca"] is not None:
        ca_state = "high" if v["tca"] > 3.0 else "low" if v["tca"] < 2.2 \
            else "ok"
        ca_row = ("Total calcium", fv("tca"), ref("tca"))
    if ca_state == "high":
        R["ca_p"] = (R["ca_p"][0], 1.5)
        R["ca_max"] = 2500
        W["ca_p"] *= 2
        F.append(ca_row + ("HIGH", "Ca:P max → 1.5, Ca max → 2500 mg/1000 "
                           "kcal; cut added calcium. If on a calcium-based "
                           "binder the vet may switch; no vitamin D unless "
                           "prescribed."))
    elif ca_state == "low":
        F.append(ca_row + ("LOW", "No automatic change – discuss with the "
                           "vet (often improves once phosphate is "
                           "controlled)."))
    elif ca_state == "ok":
        F.append(ca_row + ("ok", ""))

    # ---- blood pressure
    if v["sbp"] is not None:
        if v["sbp"] >= 160:
            R["na"] = (R["na"][0], 800)
            W["sodium"] *= 3
            F.append(("Blood pressure", fv("sbp"), ref("sbp"), "HYPERTENSIVE",
                      "Sodium max → 800 mg/1000 kcal (reduce gradually). "
                      "Needs vet treatment."))
        elif v["sbp"] >= 140:
            R["na"] = (R["na"][0], 1000)
            W["sodium"] *= 2
            F.append(("Blood pressure", fv("sbp"), ref("sbp"),
                      "pre-hypertensive", "Sodium max → 1000 mg/1000 kcal."))
        else:
            F.append(("Blood pressure", fv("sbp"), ref("sbp"), "normal", ""))

    # ---- anaemia
    if v["pcv"] is not None:
        if v["pcv"] < 37:
            R["protein"] = (max(R["protein"][0], 30), R["protein"][1])
            F.append(("PCV", fv("pcv"), ref("pcv"), "LOW – anaemia",
                      "Protein min → 30; keep the vitamin/mineral supplement "
                      "(iron, B12). Treatment (e.g. EPO) is the vet's."))
        else:
            F.append(("PCV", fv("pcv"), ref("pcv"), "ok", ""))

    if not (renal or renal_force):          # stage 1 non-proteinuric
        aims = {}
    # ---- summary of changes vs defaults
    D = {**RENAL, **DEFAULT_LIMITS}
    d_aims = AIMS[stage]
    changes = []
    labels = {"protein": "Protein (g/1000 kcal)", "p": "Phosphorus (mg/1000 kcal)",
              "na": "Sodium (mg/1000 kcal)", "k": "Potassium (mg/1000 kcal)",
              "epa_dha": "EPA+DHA (mg/1000 kcal)", "ca_p": "Ca:P ratio",
              "ca_max": "Calcium max (mg/1000 kcal)"}
    for k, lab in labels.items():
        a, b2 = D[k], R[k]
        fa = f"{a[0]:g}–{a[1]:g}" if isinstance(a, tuple) else f"{a:g}"
        fb = f"{b2[0]:g}–{b2[1]:g}" if isinstance(b2, tuple) else f"{b2:g}"
        if k in ("protein", "p"):
            fa += f" (aim {d_aims[k]})" if k in d_aims else ""
            fb += f" (aim {aims[k]})" if k in aims else ""
        changes.append((lab, fa, fb))
    if W["acid"]:
        changes.append(("Acid-load priority", "off", f"{W['acid']:g}"))
    if mer_delta:
        changes.append(("MER factor", "current", f"{mer_delta:+.1f}"))
    diff = [c for c in changes if c[1] != c[2]]
    note = ("Targets adapted from blood results"
            + (f" of {b['date']}" if b.get("date") else "") + ": "
            + ("; ".join(f"{c[0].split(' (')[0]} {c[2]}" for c in diff)
               if diff else "no changes needed")
            + ". Discuss with your vet.")
    return {"stage": stage, "renal_force": renal_force, "aims": aims,
            "ranges": {k: R[k] for k in D}, "weights": W,
            "mer_delta": mer_delta, "findings": F, "changes": changes,
            "note": note}


def build_score_context(sc, stage, need, bw=None, extended=False,
                        max_g=None):
    """Scoring ctx from saved settings `sc` (optimiser run and/or blood
    adaptation). Saved aims/ranges only apply to the stage they were made
    for. bw (kg) sets the EPA+DHA dose floor; extended=True also checks
    amino acids, linoleic acid and trace minerals; max_g (g/day) limits
    the daily amount of food."""
    sc = sc or {}
    same = sc.get("stage") == stage
    ctx = {"kcal_target": sc.get("kcal_override") or need, "bw": bw,
           "extended": bool(extended), "max_g": max_g or None,
           "renal": STAGES[stage][0] or bool(same and sc.get("renal_force")),
           "weights": {**OPT_WEIGHTS, **sc.get("weights", {})},
           "aims": (dict(sc["aims"]) if same and "aims" in sc
                    else dict(AIMS[stage]))}
    if same and sc.get("ranges"):
        ctx["ranges"] = {k: tuple(v) if isinstance(v, (list, tuple)) else v
                         for k, v in sc["ranges"].items()}
    if same and sc.get("blood_note"):
        ctx["blood_note"] = sc["blood_note"]
    return ctx


def daily_targets(ctx):
    """Daily amounts for the key nutrients at the energy target: the same
    per-1000 kcal ranges, aims and limits the scoring uses, times
    kcal_target / 1000. Returns rows (nutrient, unit, range per day,
    aim per day or '', basis)."""
    kcal = ctx.get("kcal_target") or 0
    f = kcal / 1000.0
    R = get_ranges(ctx)
    aims = ctx.get("aims") or {}
    renal = ctx.get("renal", True)

    def n(v):
        v = v * f
        return f"{v:,.0f}" if v >= 100 else f"{v:.1f}"

    def rng(lo, hi):
        if lo is None:
            return f"≤ {n(hi)}"
        if hi is None:
            return f"≥ {n(lo)}"
        return f"{n(lo)} – {n(hi)}"
    rows = [("Energy", "kcal", f"{kcal:,.0f}", "", "daily energy need (MER)")]
    if renal:
        for k, why in (("protein", "ACVN renal range"),
                       ("p", "ACVN renal range; aim by IRIS stage"),
                       ("na", "ACVN renal range"),
                       ("k", "ACVN renal range")):
            lo, hi = R[k]
            rows.append((LABEL[k], UNIT[k], rng(lo, hi),
                         n(aims[k]) if aims.get(k) else "",
                         why + (" (adapted from bloods)"
                                if (ctx.get("ranges") or {}).get(k) else "")))
    else:
        for k in ("protein", "p", "na", "k"):
            rows.append((LABEL[k], UNIT[k], rng(AAFCO[k], None), "",
                         "AAFCO adult minimum"))
    p_ref = aims.get("p") if renal and aims.get("p") else (
        sum(R["p"]) / 2 if renal else AAFCO["p"])
    lo_r, hi_r = R["ca_p"]
    ca_lo = max(AAFCO["ca"], lo_r * p_ref)
    ca_hi = min(R["ca_max"], hi_r * p_ref)
    rows.append((LABEL["ca"], UNIT["ca"], rng(ca_lo, max(ca_lo, ca_hi)), "",
                 f"AAFCO minimum, and Ca:P {lo_r:g}–{hi_r:g} at "
                 f"{n(p_ref)} mg phosphorus"))
    rows.append(("Ca:P ratio", "", f"{lo_r:g} – {hi_r:g}", "", "ratio"))
    rows.append((LABEL["mg"], UNIT["mg"], rng(AAFCO["mg"], None), "",
                 "AAFCO adult minimum"))
    rows.append((LABEL["fat"], UNIT["fat"], rng(AAFCO["fat"], None), "",
                 "AAFCO minimum; ≤ 55 % of energy from fat"))
    if renal:
        lo, hi = R["epa_dha"]
        rows.append((LABEL["epa_dha"], UNIT["epa_dha"], rng(lo, hi), "",
                     f"Bauer 2011: {OMEGA3_DOSE_MG_PER_KG075} mg/kg^0.75 "
                     "dose to NRC safe upper limit" if ctx.get("bw")
                     else "renal diets to NRC safe upper limit"))
    rows.append((LABEL["oxalate"], UNIT["oxalate"],
                 rng(None, R.get("ox_max", OXALATE_MAX)), "",
                 "this app's limit"))
    rows.append(("Fibre", "g", rng(None, FIBRE_MAX), "", "bulk limit"))
    rows.append(("Treats", "kcal", f"≤ {TREAT_SHARE * kcal:,.0f}", "",
                 f"≤ {TREAT_SHARE * 100:.0f} % of energy"))
    return rows


def store_score_context(old, ctx, stage, need):
    """Settings to keep after an optimiser/generator result is applied
    (keeps any blood adaptation for the same stage)."""
    old = old or {}
    new = {"stage": stage, "weights": dict(ctx["weights"]),
           "aims": dict(ctx["aims"])}
    if ctx.get("ranges"):
        new["ranges"] = dict(ctx["ranges"])
    if old.get("stage") == stage:
        for k in ("renal_force", "bloods", "blood_note"):
            if k in old:
                new[k] = old[k]
    if abs(ctx["kcal_target"] - need) > 1:
        new["kcal_override"] = ctx["kcal_target"]
    return new


def blood_score_context(adapt, bloods):
    """Saved settings produced by applying a blood adaptation."""
    return {"stage": adapt["stage"], "weights": dict(adapt["weights"]),
            "aims": dict(adapt["aims"]), "ranges": dict(adapt["ranges"]),
            "renal_force": adapt["renal_force"], "bloods": dict(bloods),
            "blood_note": adapt["note"]}


# --------------------------------------------------------------------------
# GUI
# --------------------------------------------------------------------------
def to_clipboard(widget, text):
    widget.clipboard_clear()
    widget.clipboard_append(text)
    widget.update()          # keep clipboard after the window closes


def make_readonly(txt):
    """Text stays selectable/copyable but cannot be edited."""
    def on_key(e):
        ctrl = e.state & 0x4
        if ctrl and e.keysym.lower() in ("c", "a"):
            return None
        if e.keysym in ("Left", "Right", "Up", "Down", "Home", "End",
                        "Prior", "Next"):
            return None
        return "break"
    txt.bind("<Key>", on_key)
    txt.bind("<<Paste>>", lambda e: "break")
    txt.bind("<<Cut>>", lambda e: "break")


def text_copy_menu(txt):
    """Ctrl+A / right-click menu (Copy, Copy all) for a Text widget."""
    def sel_all(_e=None):
        txt.tag_add("sel", "1.0", "end-1c")
        return "break"

    def copy_sel():
        try:
            to_clipboard(txt, txt.get("sel.first", "sel.last"))
        except tk.TclError:          # nothing selected -> copy everything
            to_clipboard(txt, txt.get("1.0", "end-1c"))

    m = tk.Menu(txt, tearoff=0)
    m.add_command(label="Copy", command=copy_sel)
    m.add_command(label="Copy all",
                  command=lambda: to_clipboard(txt, txt.get("1.0", "end-1c")))
    m.add_command(label="Select all", command=sel_all)
    txt.bind("<Control-a>", sel_all)
    txt.bind("<Control-A>", sel_all)
    txt.bind("<Button-3>", lambda e: (txt.focus_set(),
                                      m.tk_popup(e.x_root, e.y_root)))
    txt.bind("<Button-1>", lambda e: txt.focus_set(), add="+")


class IngredientDialog(tk.Toplevel):
    """Add / edit an ingredient, values per 100 g. Blank = unknown."""

    def __init__(self, parent, item=None):
        super().__init__(parent)
        self.title("Edit ingredient" if item else "New ingredient")
        self.transient(parent)
        self.result = None
        item = item or {"name": "", "category": "food", "note": "",
                        "per100g": {k: None for k in KEYS}}
        self.kept = dict(item["per100g"])      # values of hidden fields
        ext_on = getattr(parent, "ext", None)
        keys = visible_keys(bool(ext_on.get()) if ext_on else False)
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="Name").grid(row=0, column=0, sticky="w")
        self.name = ttk.Entry(frm, width=40)
        self.name.insert(0, item["name"])
        self.name.grid(row=0, column=1, columnspan=3, sticky="we", pady=2)
        ttk.Label(frm, text="Category").grid(row=1, column=0, sticky="w")
        self.cat = ttk.Combobox(frm, values=["food", "supplement", "binder",
                                             "commercial food", "imported",
                                             "treat", "custom"])
        self.cat.set(item["category"])
        self.cat.grid(row=1, column=1, sticky="we", pady=2)
        self.assume = tk.BooleanVar(value=bool(item.get("assume_aafco")))
        self.role = item.get("role")
        ttk.Checkbutton(frm, variable=self.assume,
                        text="Complete food: assume AAFCO minimums for "
                             "missing extended nutrients").grid(
            row=1, column=2, columnspan=2, sticky="w", padx=(8, 0))
        ttk.Label(frm, text="Note").grid(row=2, column=0, sticky="w")
        self.note = ttk.Entry(frm, width=40)
        self.note.insert(0, item.get("note", ""))
        self.note.grid(row=2, column=1, columnspan=3, sticky="we", pady=2)
        mdf = ttk.Frame(frm)
        mdf.grid(row=3, column=0, columnspan=4, sticky="w", pady=(4, 0))
        ttk.Label(mdf, text="Recommended max g/day").pack(side="left")
        self.max_dose = ttk.Entry(mdf, width=34)
        self.max_dose.insert(0, item.get("max_dose", ""))
        self.max_dose.pack(side="left", padx=4)
        ttk.Label(mdf, foreground="#555",
                  text="e.g. 7  ·  0.18/kg  ·  5:4, 10:8 (up to kg : g); "
                       "blank = none").pack(side="left")
        ttk.Label(frm, text="Values per 100 g (leave blank if unknown)",
                  font=("TkDefaultFont", 9, "italic")).grid(
            row=4, column=0, columnspan=4, sticky="w", pady=(8, 2))

        self.entries = {}
        half = (len(keys) + 1) // 2
        for i, k in enumerate(keys):
            r, c = 5 + i % half, (i // half) * 2
            ttk.Label(frm, text=f"{LABEL[k]} ({UNIT[k]})").grid(
                row=r, column=c, sticky="w", padx=(0, 4))
            e = ttk.Entry(frm, width=12)
            v = item["per100g"].get(k)
            if v is not None:
                e.insert(0, f"{v:g}")
            e.grid(row=r, column=c + 1, sticky="w", pady=1, padx=(0, 12))
            self.entries[k] = e

        btns = ttk.Frame(frm)
        btns.grid(row=6 + half, column=0, columnspan=4, pady=(10, 0))
        ttk.Button(btns, text="Save", command=self.ok).pack(side="left",
                                                            padx=4)
        ttk.Button(btns, text="Cancel", command=self.destroy).pack(
            side="left", padx=4)
        self.grab_set()
        self.name.focus_set()

    def ok(self):
        name = self.name.get().strip()
        if not name:
            messagebox.showerror("Ingredient", "Name is required.", parent=self)
            return
        vals = {k: self.kept.get(k) for k in KEYS}
        for k, e in self.entries.items():
            try:
                vals[k] = to_float(e.get())
            except ValueError:
                messagebox.showerror("Ingredient",
                                     f"Invalid number for {LABEL[k]}.",
                                     parent=self)
                return
        md = self.max_dose.get().strip()
        try:
            parse_max_dose(md)
        except (ValueError, TypeError):
            messagebox.showerror("Ingredient", "Recommended max: write e.g. "
                                 "7, 0.18/kg or 5:4, 10:8.", parent=self)
            return
        self.result = {"name": name, "category": self.cat.get() or "food",
                       "note": self.note.get().strip(), "per100g": vals,
                       "assume_aafco": self.assume.get(), "role": self.role,
                       "max_dose": md}
        self.destroy()


class LabelDialog(tk.Toplevel):
    """Create an ingredient from a pet-food label (guaranteed analysis, %)."""
    FIELDS = LABEL_FIELDS

    def __init__(self, parent):
        super().__init__(parent)
        self.title("Add from pet-food label")
        self.transient(parent)
        self.result = None
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Name").grid(row=0, column=0, sticky="w")
        self.name = ttk.Entry(frm, width=36)
        self.name.grid(row=0, column=1, sticky="we", pady=2)
        self.entries = {}
        for i, (k, lab) in enumerate(self.FIELDS, start=1):
            ttk.Label(frm, text=lab).grid(row=i, column=0, sticky="w")
            e = ttk.Entry(frm, width=12)
            e.grid(row=i, column=1, sticky="w", pady=1)
            self.entries[k] = e
        ttk.Label(frm, wraplength=330, foreground="#555",
                  text="As-fed values from the label. Blank = unknown. If "
                       "kcal/kg is missing it is estimated with modified "
                       "Atwater factors (3.5 / 8.5 / 3.5).").grid(
            row=len(self.FIELDS) + 1, column=0, columnspan=2, pady=6)
        b = ttk.Frame(frm)
        b.grid(row=len(self.FIELDS) + 2, column=0, columnspan=2)
        ttk.Button(b, text="Save", command=self.ok).pack(side="left", padx=4)
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="left",
                                                                padx=4)
        self.grab_set()

    def ok(self):
        name = self.name.get().strip()
        if not name:
            messagebox.showerror("Label", "Name is required.", parent=self)
            return
        try:
            v = {k: to_float(e.get()) for k, e in self.entries.items()}
        except ValueError:
            messagebox.showerror("Label", "Invalid number.", parent=self)
            return
        per = per100g_from_label(v)
        self.result = {"name": name, "category": "commercial food",
                       "note": "From label (as fed).", "per100g": per}
        self.destroy()


class BatchWindow(tk.Toplevel):
    """Every recipe amount × the number of meals to prepare (the recipe
    is not changed); the printout gets a batch column."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Batch cooking")
        self.transient(app)
        if not app.recipe or app.plan:
            messagebox.showinfo(
                "Batch cooking", "The recipe is empty." if not app.recipe
                else "A meal plan is active: its printout already has a "
                     "batch for each meal.", parent=app)
            self.destroy()
            return
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="both", expand=True)
        top = ttk.Frame(frm)
        top.pack(fill="x")
        ttk.Label(top, text="Number of meals to prepare").pack(side="left")
        self.n = tk.StringVar(value=str(getattr(app, "batch_n", 1) or 1))
        sp = ttk.Spinbox(top, from_=1, to=60, textvariable=self.n, width=5,
                         command=self.fill)
        sp.pack(side="left", padx=6)
        sp.bind("<KeyRelease>", lambda e: self.fill())
        cols = ("one", "batch", "units")
        self.tv = ttk.Treeview(frm, columns=cols, height=12)
        self.tv.heading("#0", text="Ingredient")
        self.tv.column("#0", width=260)
        for c, t_, w in zip(cols, ("One meal g", "Batch g", "Batch units"),
                            (80, 80, 160)):
            self.tv.heading(c, text=t_)
            self.tv.column(c, width=w, anchor="e" if c != "units" else "w")
        self.tv.pack(fill="both", expand=True, pady=4)
        self.lbl = ttk.Label(frm, foreground="#555", wraplength=560,
                             justify="left")
        self.lbl.pack(anchor="w")
        bb = ttk.Frame(frm)
        bb.pack(fill="x", pady=(6, 0))
        ttk.Button(bb, text="Print batch sheet…",
                   command=self.print_sheet).pack(side="left")
        ttk.Button(bb, text="Print recipe with batch column…",
                   command=self.print_).pack(side="left", padx=6)
        ttk.Button(bb, text="Close", command=self.destroy).pack(
            side="right")
        self.fill()

    def count(self):
        try:
            return max(1, min(60, int(float(self.n.get()))))
        except ValueError:
            return 1

    def fill(self):
        n = self.count()
        self.app.batch_n = n
        self.tv.delete(*self.tv.get_children())
        mpd = self.app.meals_n()
        for nm, g in self.app.recipe:
            g = g / mpd
            self.tv.insert("", "end", text=nm, values=(
                fmt_g(g), fmt_g(g * n), household_units(nm, g * n)))
        m = sum(g for _, g in self.app.recipe) / mpd
        self.lbl.config(text=batch_meals_text(mpd, n).replace("**", "")
                        + f"\nCook {m * n:.0f} g in total and split into "
                             f"{n} equal portions of {m:.0f} g. The "
                             "recipe is unchanged. The batch sheet is a "
                             "kitchen page with tick boxes and portion "
                             "labels.")

    def print_(self):
        self.fill()
        self.app.print_recipe()

    def print_sheet(self):
        import pathlib
        import tempfile
        import webbrowser
        n = self.count()
        self.fill()
        fd, path = tempfile.mkstemp(suffix=".html", prefix="batch_print_")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(batch_print_html(self.app.recipe, self.app.db, n,
                                     meals=self.app.meals_n(),
                                     note=self.app.recipe_note))
        webbrowser.open(pathlib.Path(path).resolve().as_uri())


class DailyTargetsWindow(tk.Toplevel):
    """Key nutrients per day at the dog's energy target."""

    def __init__(self, app):
        super().__init__(app)
        self.title("Daily targets")
        self.transient(app)
        try:
            ctx = app.score_context()
        except Exception as e:                       # noqa: BLE001
            messagebox.showerror("Daily targets", str(e), parent=app)
            self.destroy()
            return
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, font=("TkDefaultFont", 10, "bold"),
                  text=f"{app.stage.get()} · {ctx['kcal_target']:.0f} "
                       f"kcal/day · {app.bw.get()} kg").pack(anchor="w")
        cols = ("Unit", "Range per day", "Aim per day", "Basis")
        tv = ttk.Treeview(frm, columns=cols, height=14)
        tv.heading("#0", text="Nutrient")
        tv.column("#0", width=120)
        for c, w in zip(cols, (50, 120, 90, 360)):
            tv.heading(c, text=c)
            tv.column(c, width=w, anchor="w")
        for nm, u, r_, aim, why in daily_targets(ctx):
            tv.insert("", "end", text=nm, values=(u, r_, aim, why))
        tv.pack(fill="both", expand=True, pady=4)
        ttk.Label(frm, foreground="#555", wraplength=720, justify="left",
                  text="The same targets the analysis, optimiser and "
                       "generator use (per 1000 kcal × energy ÷ 1000), for "
                       "the whole day including kibble, treats and "
                       "supplements. Change weight, factor or stage, or "
                       "adapt them from blood results, and reopen.").pack(
            anchor="w")
        ttk.Button(frm, text="Close", command=self.destroy).pack(
            anchor="e", pady=(6, 0))


class SaveFoodDialog(tk.Toplevel):
    """Save the recipe (or one meal of a meal plan) as one library food:
    a meal ('custom') or biscuits ('treat', per 100 g baked)."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Save as a library food")
        self.transient(app)
        self.sources = {"Whole recipe": [tuple(r) for r in app.recipe]}
        if app.plan:
            for tg in plan_tags(app.plan):
                if isinstance(tg, int):
                    self.sources[MEAL_NAMES[tg]] = [
                        (n, g) for t_, n, g in plan_items(app.plan)
                        if t_ == tg]
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="both", expand=True)
        ttk.Label(frm, text="Name").grid(row=0, column=0, sticky="w")
        self.name = ttk.Entry(frm, width=36)
        self.name.grid(row=0, column=1, columnspan=2, sticky="we", pady=2)
        ttk.Label(frm, text="What").grid(row=1, column=0, sticky="w")
        self.src = ttk.Combobox(frm, values=list(self.sources),
                                state="readonly")
        self.src.set("Whole recipe")
        self.src.grid(row=1, column=1, columnspan=2, sticky="we", pady=2)
        self.kind = tk.StringVar(value="custom")
        ttk.Radiobutton(frm, text="Meal (custom)", value="custom",
                        variable=self.kind).grid(row=2, column=1,
                                                 sticky="w")
        ttk.Radiobutton(frm, text="Biscuits (treat)", value="treat",
                        variable=self.kind).grid(row=2, column=2,
                                                 sticky="w")
        ttk.Label(frm, text="Baked weight (g)").grid(row=3, column=0,
                                                     sticky="w")
        self.n = tk.StringVar(value="")
        ttk.Entry(frm, textvariable=self.n, width=8).grid(
            row=3, column=1, sticky="w", pady=2)
        ttk.Label(frm, foreground="#555",
                  text="biscuits: batch weighed after baking (blank = "
                       "estimate)").grid(row=3, column=2, sticky="w")
        ttk.Label(frm, foreground="#555", wraplength=380, justify="left",
                  text="Saved as one food (values per 100 g of the mix). "
                       "Saved foods can be added to recipes; the generator "
                       "uses a saved meal only when it is in Always include "
                       "(it never suggests them).").grid(
            row=4, column=0, columnspan=3, sticky="w", pady=(6, 4))
        b = ttk.Frame(frm)
        b.grid(row=5, column=0, columnspan=3, sticky="e")
        ttk.Button(b, text="Save", command=self.save).pack(side="left",
                                                           padx=2)
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="left")
        self.name.focus_set()

    def save(self):
        nm = self.name.get().strip()
        if not nm:
            messagebox.showerror("Save", "Enter a name.", parent=self)
            return
        if nm in self.app.db:
            messagebox.showerror("Save", f"'{nm}' is already in the library"
                                 " – choose another name.", parent=self)
            return
        kind = self.kind.get()
        try:
            txt = self.n.get().strip()
            n = float(txt) if kind == "treat" and txt else None
            item = recipe_to_ingredient(self.sources[self.src.get()],
                                        self.app.db, nm, kind, n)
        except ValueError as e:
            messagebox.showerror("Save", str(e), parent=self)
            return
        self.app.db[nm] = item
        save_db(self.app.db)
        self.app.refresh_list()
        messagebox.showinfo("Save", f"Saved '{nm}' to the library "
                            f"(category {kind}).", parent=self)
        self.destroy()


class BloodDialog(tk.Toplevel):
    """Enter blood/urine results; adapt stage, ranges, aims, priorities."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Blood results → adapted targets")
        self.transient(app)
        self.adapt = None
        self.hist = load_blood_history()
        prev = (app.bloods or (app.score_ctx or {}).get("bloods")
                or (self.hist[-1] if self.hist else {}))
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="both", expand=True)
        hb = ttk.Frame(frm)
        hb.pack(fill="x", pady=(0, 6))
        ttk.Button(hb, text="➕ Add new blood results",
                   command=self.new_results).pack(side="left")
        ttk.Button(hb, text="💾 Save to history",
                   command=self.save_history).pack(side="left", padx=6)
        ttk.Button(hb, text="History…",
                   command=lambda: BloodHistoryWindow(self)).pack(
            side="left")
        self.hist_lbl = ttk.Label(hb, foreground="#555")
        self.hist_lbl.pack(side="left", padx=8)
        self._hist_text()
        top = ttk.Frame(frm)
        top.pack(fill="x")
        ttk.Label(top, text="Test date").pack(side="left")
        self.date = tk.StringVar(value=prev.get("date", ""))
        ttk.Entry(top, textvariable=self.date, width=12).pack(side="left",
                                                              padx=4)
        ttk.Label(top, text="   Weight trend").pack(side="left")
        self.trend = ttk.Combobox(top, values=["stable", "losing", "gaining"],
                                  state="readonly", width=9)
        self.trend.set(prev.get("weight_trend", "stable"))
        self.trend.pack(side="left", padx=4)
        ttk.Label(top, foreground="#555", text="   leave blank anything not "
                  "tested · use your lab's ranges if they differ").pack(
            side="left")

        g = ttk.Frame(frm)
        g.pack(fill="x", pady=6)
        for c, h in enumerate(("Test", "Value", "Unit", "Reference / IRIS")):
            ttk.Label(g, text=h, font=("TkDefaultFont", 10, "bold")).grid(
                row=0, column=c, sticky="w", padx=4)
        self.e = {}
        for r, (k, lab, unit, ref) in enumerate(BLOOD_FIELDS, start=1):
            ttk.Label(g, text=lab).grid(row=r, column=0, sticky="w", padx=4)
            var = tk.StringVar(value="" if prev.get(k) is None
                               else f"{prev[k]:g}")
            ttk.Entry(g, textvariable=var, width=9).grid(row=r, column=1,
                                                         padx=4, pady=1)
            ttk.Label(g, text=unit).grid(row=r, column=2, sticky="w", padx=4)
            ttk.Label(g, text=ref, foreground="#555").grid(
                row=r, column=3, sticky="w", padx=4)
            self.e[k] = var

        b = ttk.Frame(frm)
        b.pack(fill="x", pady=(4, 4))
        ttk.Button(b, text="Evaluate", command=self.evaluate).pack(
            side="left")
        self.mer_too = tk.BooleanVar(value=True)
        ttk.Checkbutton(b, text="also adjust MER factor",
                        variable=self.mer_too).pack(side="left", padx=8)
        self.apply_btn = ttk.Button(b, text="Apply to targets",
                                    command=self.apply)
        self.apply_btn.pack(side="left")
        self.apply_btn.state(["disabled"])
        ttk.Button(b, text="Reset targets to defaults",
                   command=self.reset).pack(side="left", padx=6)
        ttk.Button(b, text="Close", command=self.destroy).pack(side="right")

        self.out = tk.Text(frm, height=18, wrap="word",
                           font=("TkFixedFont", 10))
        self.out.pack(fill="both", expand=True)
        make_readonly(self.out)
        text_copy_menu(self.out)
        if prev:
            self.evaluate()

    def _hist_text(self):
        h = self.hist
        self.hist_lbl.config(
            text=(f"History: {len(h)} date{'s' if len(h) > 1 else ''}, most "
                  f"recent {h[-1]['date']}" if h else "History: empty")
            + f"  ({BLOOD_HISTORY_PATH})")

    def fill(self, e):
        """Show these results in the form."""
        e = e or {}
        self.date.set(e.get("date", ""))
        self.trend.set(e.get("weight_trend", "stable"))
        for k, var in self.e.items():
            v = e.get(k)
            var.set("" if v is None else f"{v:g}")
        self.adapt = None
        self.apply_btn.state(["disabled"])
        self.out.delete("1.0", "end")

    def new_results(self):
        import datetime
        self.fill({"date": datetime.date.today().isoformat()})
        self.out.insert("end", "Enter the new results (and the test date), "
                        "then Save to history. Evaluate / Apply to targets "
                        "as usual.")

    def save_history(self, quiet=False):
        try:
            b = self.values()
            hist = add_blood_entry(self.hist, b)
            save_blood_history(hist)
        except ValueError as e:
            if not quiet:
                messagebox.showerror("Blood results", str(e), parent=self)
            return False
        except OSError as e:
            messagebox.showerror("Blood results", "Could not write the "
                                 f"history file:\n{e}", parent=self)
            return False
        self.hist = hist
        self.app.bloods = dict(b)
        self.app.remember_dog()
        self._hist_text()
        if not quiet:
            messagebox.showinfo("Blood results", f"Saved the results of "
                                f"{b['date']} to the history.", parent=self)
        return True

    def values(self):
        d = {"date": self.date.get().strip(), "weight_trend": self.trend.get()}
        for k, var in self.e.items():
            d[k] = to_float(var.get())
        return d

    def evaluate(self):
        try:
            b = self.values()
        except ValueError:
            messagebox.showerror("Blood results", "Values must be numbers.",
                                 parent=self)
            return
        self.adapt = a = adapt_from_bloods(b, self.app.stage.get())
        self.bvals = b
        self.app.bloods = dict(b)           # remembered, even if not applied
        self.app.remember_dog()
        L = [f"Suggested stage: {a['stage']}"
             + ("  (renal ranges applied because of high phosphate)"
                if a["renal_force"] else ""), ""]
        if a["findings"]:
            L.append("FINDINGS")
            for t, v, ref, f, ch in a["findings"]:
                L.append(f"  {t:<16} {v:<14} {f}")
                if ch:
                    L.append(f"  {'':<16} → {ch}")
        else:
            L.append("No results entered.")
        L += ["", "TARGETS (per 1000 kcal)", f"  {'':<28} {'default':<20} "
              "adapted"]
        for lab, d0, d1 in a["changes"]:
            flag = "  *" if d0 != d1 else ""
            L.append(f"  {lab:<28} {d0:<20} {d1}{flag}")
        L += ["", "Adjustment sizes are this app's rules of thumb – review "
              "with your vet. Recheck phosphate/calcium 4–6 weeks after a "
              "change, then every 12 weeks (IRIS)."]
        self.out.delete("1.0", "end")
        self.out.insert("end", "\n".join(L))
        self.apply_btn.state(["!disabled"])

    def apply(self):
        if not self.adapt:
            return
        a, app = self.adapt, self.app
        app.bloods = dict(self.bvals)
        self.save_history(quiet=True)     # applied results go in the history
        app.stage.set(a["stage"])
        app.score_ctx = blood_score_context(a, self.bvals)
        if self.mer_too.get() and a["mer_delta"]:
            try:
                f = float(app.factor.get().replace(",", "."))
                app.factor.set(f"{min(3.0, max(0.8, f + a['mer_delta'])):.1f}")
            except ValueError:
                pass
        app.recalc()
        messagebox.showinfo("Blood results", f"Applied: {a['stage']}.\n\n"
                            + a["note"] + "\n\nThe optimiser and generator "
                            "now use these targets.", parent=self)

    def reset(self):
        self.app.score_ctx = None
        self.app.recalc()
        messagebox.showinfo("Blood results", "Targets reset to the defaults "
                            "for the current stage.", parent=self)


class BloodHistoryWindow(tk.Toplevel):
    """All saved blood results, newest first; show one in the form or
    delete it."""

    def __init__(self, dlg):
        super().__init__(dlg)
        self.dlg = dlg
        self.title("Blood results history")
        self.transient(dlg)
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="both", expand=True)
        self.tv = ttk.Treeview(frm, height=16, show="headings")
        self.tv.pack(fill="both", expand=True)
        b = ttk.Frame(frm)
        b.pack(fill="x", pady=(6, 0))
        ttk.Label(b, text="Date").pack(side="left")
        self.pick = ttk.Combobox(b, state="readonly", width=12)
        self.pick.pack(side="left", padx=4)
        ttk.Button(b, text="Show in the form", command=self.show).pack(
            side="left")
        ttk.Button(b, text="Delete", command=self.delete).pack(side="left",
                                                               padx=6)
        ttk.Button(b, text="Close", command=self.destroy).pack(side="right")
        self.refresh()

    def refresh(self):
        head, rows = blood_history_rows(self.dlg.hist)
        self.tv.configure(columns=[str(i) for i in range(len(head))])
        for i, h in enumerate(head):
            self.tv.heading(str(i), text=h)
            self.tv.column(str(i), width=210 if i == 0 else 80,
                           anchor="w" if i < 2 else "e")
        self.tv.delete(*self.tv.get_children())
        for r in rows:
            self.tv.insert("", "end", values=r)
        dates = head[2:]
        self.pick.configure(values=dates)
        if dates:
            self.pick.set(dates[0])

    def entry(self):
        d = self.pick.get()
        return next((e for e in self.dlg.hist if e.get("date") == d), None)

    def show(self):
        e = self.entry()
        if e:
            self.dlg.fill(e)
            self.dlg.evaluate()

    def delete(self):
        e = self.entry()
        if not e or not messagebox.askyesno(
                "Blood results", f"Delete the results of {e['date']} from "
                "the history?", parent=self):
            return
        hist = [x for x in self.dlg.hist if x is not e]
        try:
            save_blood_history(hist)
        except OSError as err:
            messagebox.showerror("Blood results", str(err), parent=self)
            return
        self.dlg.hist = hist
        self.dlg._hist_text()
        app = self.dlg.app
        if (app.bloods or {}).get("date") == e["date"]:
            app.bloods = current_bloods({}, hist)
            app.remember_dog()
            self.dlg.fill(app.bloods)
        self.refresh()


class GeneratorDialog(tk.Toplevel):
    """Generate balanced recipes from the library without choosing
    ingredients first."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Generate balanced recipes")
        self.transient(app)
        self._cancel = False
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="both", expand=True)
        ctx = app.score_context()

        rm = ttk.Frame(frm)
        rm.pack(fill="x", pady=(0, 6))
        ttk.Label(rm, text="Make:").pack(side="left")
        self.mode = tk.StringVar(value="meals")
        ttk.Radiobutton(rm, text="Daily recipes", value="meals",
                        variable=self.mode).pack(side="left", padx=4)
        ttk.Radiobutton(rm, text="Meal plan (different recipe per meal)",
                        value="plan", variable=self.mode).pack(side="left",
                                                               padx=4)
        ttk.Radiobutton(rm, text="Renal-friendly biscuits (treats)",
                        value="biscuits", variable=self.mode).pack(
            side="left", padx=4)
        ttk.Label(rm, text="   batch (g dough)").pack(side="left")
        self.batch = tk.StringVar(value="300")
        ttk.Entry(rm, textvariable=self.batch, width=6).pack(side="left",
                                                             padx=4)
        rp = ttk.Frame(frm)
        rp.pack(fill="x", pady=(0, 6))
        ttk.Label(rp, text="Meal plan: home-made meals").pack(side="left")
        self.plan_meals = tk.StringVar(value="2")
        ttk.Spinbox(rp, from_=2, to=3, width=3,
                    textvariable=self.plan_meals).pack(side="left", padx=4)
        ttk.Label(rp, text="  energy split %").pack(side="left")
        self.plan_split = tk.StringVar(value="50/50")
        ttk.Entry(rp, textvariable=self.plan_split, width=10).pack(
            side="left", padx=4)
        ttk.Label(rp, text="  treat g/day").pack(side="left")
        self.plan_treat = tk.StringVar(value="None")
        ttk.Combobox(rp, textvariable=self.plan_treat, state="readonly",
                     width=22, values=["None"] + sorted(
                         n for n in app.db
                         if app.db[n]["category"] == "treat")).pack(
            side="left", padx=2)
        self.plan_treat_n = tk.StringVar(value="15")
        ttk.Spinbox(rp, from_=1, to=200, increment=1, width=4,
                    textvariable=self.plan_treat_n).pack(side="left",
                                                          padx=2)
        ttk.Label(rp, foreground="#555",
                  text="each meal its own recipe (to cook and freeze); only "
                       "the day is balanced. Fixed base (e.g. kibble) "
                       "counts as an extra meal. Biscuits use the ticked "
                       "foods (and Always-include foods that suit a "
                       "dough).").pack(side="left", padx=6)

        r0 = ttk.Frame(frm)
        r0.pack(fill="x")
        ttk.Label(r0, text=f"{app.stage.get()}  –  target kcal/day").pack(
            side="left")
        self.kcal = tk.StringVar(value=f"{ctx['kcal_target']:.1f}")
        ttk.Entry(r0, textvariable=self.kcal, width=7).pack(side="left",
                                                            padx=4)
        ttk.Label(r0, text="   recipes").pack(side="left")
        self.n = tk.StringVar(value="5")
        ttk.Spinbox(r0, from_=1, to=10, textvariable=self.n, width=4).pack(
            side="left", padx=4)
        ttk.Label(r0, text="   max. foods each (+ up to 3 salt/"
                           "supplements/oils)").pack(side="left")
        self.max_ing = tk.StringVar(value="6")
        self._max_sb = ttk.Spinbox(r0, from_=3, to=9,
                                   textvariable=self.max_ing, width=4)
        self._max_sb.pack(side="left", padx=4)
        self.unlimited = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            r0, variable=self.unlimited,
            text="No limit (best recipe, any number of foods; slower)",
            command=lambda: self._max_sb.state(
                ["disabled"] if self.unlimited.get() else ["!disabled"])
        ).pack(side="left", padx=(8, 0))

        r1 = ttk.Frame(frm)
        r1.pack(fill="x", pady=(6, 0))
        ttk.Label(r1, text="Vegetables (non-starchy; potato = starch)  "
                           "min").pack(side="left")
        self.n_veg = tk.StringVar(value="1")
        ttk.Spinbox(r1, from_=0, to=6, textvariable=self.n_veg,
                    width=3).pack(side="left", padx=2)
        ttk.Label(r1, text="max").pack(side="left")
        self.veg_max = tk.StringVar(value="3")
        ttk.Spinbox(r1, from_=0, to=6, textvariable=self.veg_max,
                    width=3).pack(side="left", padx=2)
        ttk.Label(r1, text="   same vegetable in max.").pack(side="left")
        self.veg_uses = tk.StringVar(value="2")
        ttk.Spinbox(r1, from_=1, to=10, textvariable=self.veg_uses,
                    width=4).pack(side="left", padx=4)
        ttk.Label(r1, text="recipes   min. g per vegetable").pack(
            side="left")
        self.veg_min = tk.StringVar(value=f"{round(0.04 * ctx['kcal_target'])}")
        ttk.Entry(r1, textvariable=self.veg_min, width=6).pack(side="left",
                                                               padx=4)

        self.use_fixed = tk.BooleanVar(value=False)
        fixed_txt = ", ".join(f"{n} {g:g} g" for n, g in app.recipe) or \
            "The recipe is empty."
        fxr = ttk.Frame(frm)
        fxr.pack(anchor="w", pady=(8, 2))
        ttk.Checkbutton(fxr, variable=self.use_fixed,
                        text="Keep current recipe as fixed base").pack(
            side="left")
        ttk.Button(fxr, text="?", width=2, command=lambda: messagebox.showinfo(
            "Fixed base", "Uses what is on the recipe page now, at its current amounts, as a fixed part of every generated recipe (e.g. 30 g breakfast kibble). The generator never changes or removes these items and builds the rest of the day around them so the day total meets the targets. Unticked: the current recipe is ignored and recipes start from scratch. In a meal plan the fixed items are a separate 'Fixed' section every day. Fixed amounts are not checked against Max g – set the amount you want before generating." + "\n\nNow: " + fixed_txt,
            parent=self)).pack(side="left", padx=4)
        if not app.recipe:
            self.use_fixed.set(False)
        self.ignore_vit = tk.BooleanVar(value=True)
        ttk.Checkbutton(frm, variable=self.ignore_vit,
                        text="Ignore vitamin minimums (A, B vitamins, folate, "
                             "choline, D, E) – I will add a vitamin "
                             "supplement").pack(
            anchor="w", pady=2)
        ttk.Label(frm, foreground="#555", wraplength=700, justify="left",
                  text="Recommended: whole eggs are the only B12 source in "
                       "the library, so without this every recipe is pushed "
                       "towards egg yolk. Home-made diets need a balancing "
                       "supplement anyway. Fat, calcium and magnesium "
                       "minimums still apply.").pack(anchor="w")

        ttk.Label(frm, foreground="#555", wraplength=700, justify="left",
                  text="Uses the priorities and aims from the last "
                       "optimiser run for this stage (or the defaults). "
                       "Roles are assigned automatically from each "
                       "ingredient's energy split. Untick anything you do "
                       "not want used (e.g. animal products). Binders are "
                       "never added.").pack(anchor="w", pady=4)

        lf = ttk.Frame(frm)
        lf.pack(fill="both", expand=True)
        self.names = sorted(
            (n for n in app.db
             if app.db[n]["per100g"]["kcal"] is not None
             and ingredient_role(app.db[n]) != "binder"
             and app.db[n]["category"] != "treat"),
            key=lambda n: (ROLES.index(ingredient_role(app.db[n])),
                           n.lower()))
        self.lb = tk.Listbox(lf, selectmode="multiple", height=16,
                             exportselection=False, width=70)
        sb = ttk.Scrollbar(lf, command=self.lb.yview)
        self.lb.configure(yscrollcommand=sb.set)
        excluded = load_excluded()
        for i, n in enumerate(self.names):
            self.lb.insert("end", "[saved meal – Always include only]  "
                           + n if app.db[n]["category"] == "custom" else
                           f"[{ingredient_role(app.db[n])}]  {n}")
            if n not in excluded:
                self.lb.select_set(i)
        self.lb.bind("<<ListboxSelect>>", lambda e: self.save_excl())
        self.bind("<FocusIn>", lambda e: self._sync_excl(e, self.lb,
                                                         self.names))
        self.lb.pack(side="left", fill="both", expand=True)
        sb.pack(side="left", fill="y")
        cf = ttk.Frame(frm)
        cf.pack(fill="x", pady=(2, 0))
        self.full_only = tk.BooleanVar(value=False)
        self.full_ch = tk.BooleanVar(value=True)
        ttk.Checkbutton(cf, variable=self.full_only,
                        text="Only ingredients with complete data").pack(
            side="left")
        ttk.Checkbutton(cf, variable=self.full_ch,
                        text="…but allow missing choline").pack(
            side="left", padx=8)
        ext_switch(cf, app).pack(side="left", padx=(16, 0))
        bb = ttk.Frame(frm)
        bb.pack(fill="x", pady=2)
        self._all_ref = select_all_tick(bb, self.lb, self.save_excl)
        ttk.Label(bb, foreground="#555",
                  text="Unticked foods are remembered (also for the "
                       "optimiser's additions).").pack(side="left", padx=8)
        ttk.Label(frm, foreground="#777", font=("TkDefaultFont", 8),
                  text=f"Remembered settings: {PREFS_PATH}").pack(anchor="w")

        ff = ttk.LabelFrame(frm, text="Always include (amount optimised, "
                                      "at least the minimum)", padding=6)
        ff.pack(fill="x", pady=(6, 0))
        r2 = ttk.Frame(ff)
        r2.pack(fill="x")
        self.f_pick = ttk.Combobox(r2, values=sorted(app.db, key=str.lower),
                                   width=42)
        self.f_pick.pack(side="left")
        ttk.Label(r2, text=" min g").pack(side="left")
        self.f_min = tk.StringVar(value="")
        ttk.Entry(r2, textvariable=self.f_min, width=6).pack(side="left",
                                                             padx=4)
        ttk.Button(r2, text="Add", command=self.add_forced).pack(side="left")
        ttk.Button(r2, text="Remove selected",
                   command=self.remove_forced).pack(side="left", padx=4)
        self.forced = {}
        self.f_list = tk.Listbox(ff, height=3, exportselection=False)
        self.f_list.pack(fill="x", pady=(4, 0))
        ttk.Label(ff, foreground="#555", wraplength=700, justify="left",
                  text="A forced protein, starch or vegetable fills that role "
                       "(no second one is added). Blank min = 5 g (0.5 g for "
                       "oils/supplements). These lists are remembered.").pack(
            anchor="w")

        mf = ttk.LabelFrame(frm, text="Maximum amount (g/day, whenever the "
                                      "ingredient is used)", padding=6)
        mf.pack(fill="x", pady=(6, 0))
        r3 = ttk.Frame(mf)
        r3.pack(fill="x")
        self.m_pick = ttk.Combobox(r3, values=sorted(app.db, key=str.lower),
                                   width=42)
        self.m_pick.pack(side="left")
        ttk.Label(r3, text=" max g").pack(side="left")
        self.m_max = tk.StringVar(value="")
        ttk.Entry(r3, textvariable=self.m_max, width=6).pack(side="left",
                                                             padx=4)
        ttk.Button(r3, text="Add", command=self.add_max).pack(side="left")
        ttk.Button(r3, text="Remove selected",
                   command=self.remove_max).pack(side="left", padx=4)
        self.max_each = {}
        self.m_list = tk.Listbox(mf, height=3, exportselection=False)
        self.m_list.pack(fill="x", pady=(4, 0))
        gs = load_gen_settings()          # remembered from last time
        self.forced = {n: gs["min"].get(n) for n in gs["forced"]
                       if n in app.db}
        self.max_each = {n: v for n, v in gs["max"].items() if n in app.db}
        self._refresh_forced()
        self._refresh_max()

        bot = ttk.Frame(frm)
        bot.pack(fill="x", pady=(8, 0))
        self.run_btn = ttk.Button(bot, text="Generate", command=self.run)
        self.run_btn.pack(side="left")
        ttk.Button(bot, text="Stop", command=self.stop).pack(side="left",
                                                             padx=4)
        ttk.Button(bot, text="Close", command=self.close).pack(side="left")
        ttk.Button(bot, text="Load biscuits (JSON)…",
                   command=lambda: load_biscuits_dialog(app, self)).pack(
            side="left", padx=(12, 0))
        self.pb = ttk.Progressbar(bot, length=220, mode="determinate")
        self.pb.pack(side="left", padx=10)
        self.status = ttk.Label(bot, foreground="#555")
        self.status.pack(side="left")
        self.protocol("WM_DELETE_WINDOW", self.close)

    def _sync_excl(self, e, lb, names):
        sync_excluded_list(self, e, lb, names)
        if hasattr(self, "_all_ref"):
            self._all_ref()

    def save_excl(self):
        sel = set(self.lb.curselection())
        save_excluded(merge_excluded(
            load_excluded(), self.names,
            [n for i, n in enumerate(self.names) if i not in sel]))

    def save_gen(self):
        gs = load_gen_settings()
        was = set(gs["forced"])
        gs["forced"] = list(self.forced)
        for n in was - set(self.forced):
            gs["min"].pop(n, None)
        for n, m in self.forced.items():
            if m is None:
                gs["min"].pop(n, None)
            else:
                gs["min"][n] = m
        gs["max"] = dict(self.max_each)
        save_gen_settings(gs)

    def add_forced(self):
        n = self.f_pick.get().strip()
        if n not in self.app.db:
            messagebox.showerror("Always include", "Pick an ingredient from "
                                 "the list.", parent=self)
            return
        try:
            m = to_float(self.f_min.get())
        except ValueError:
            messagebox.showerror("Always include", "Min g must be a number.",
                                 parent=self)
            return
        self.forced[n] = m
        self._refresh_forced()
        self.save_gen()

    def remove_forced(self):
        for i in reversed(self.f_list.curselection()):
            self.forced.pop(list(self.forced)[i], None)
        self._refresh_forced()
        self.save_gen()

    def _refresh_forced(self):
        self.f_list.delete(0, "end")
        for n, m in self.forced.items():
            self.f_list.insert("end", f"{n}  –  min "
                               + (f"{m:g} g" if m else "default"))

    def add_max(self):
        n = self.m_pick.get().strip()
        if n not in self.app.db:
            messagebox.showerror("Maximum amount", "Pick an ingredient from "
                                 "the list.", parent=self)
            return
        try:
            m = to_float(self.m_max.get())
        except ValueError:
            m = None
        if m is None or m < 0:
            messagebox.showerror("Maximum amount", "Max g must be a number "
                                 "(0 or more).", parent=self)
            return
        self.max_each[n] = m
        self._refresh_max()
        self.save_gen()

    def remove_max(self):
        for i in reversed(self.m_list.curselection()):
            self.max_each.pop(list(self.max_each)[i], None)
        self._refresh_max()
        self.save_gen()

    def _refresh_max(self):
        self.m_list.delete(0, "end")
        for n, m in self.max_each.items():
            self.m_list.insert("end", f"{n}  –  max {m:g} g")

    def stop(self):
        self._cancel = True

    def close(self):
        self._cancel = True
        self.destroy()

    def run(self):
        app = self.app
        try:
            ctx = app.score_context()
            ctx["kcal_target"] = float(self.kcal.get())
            if self.ignore_vit.get():
                ctx["weights"]["vitamins"] = 0.0
            n = int(self.n.get())
            max_ing = int(self.max_ing.get())
            n_veg = int(self.n_veg.get())
            veg_max = int(self.veg_max.get())
            if veg_max < n_veg:
                raise ValueError("vegetable max < min")
            veg_uses = int(self.veg_uses.get())
            veg_min = to_float(self.veg_min.get()) or 0.0
        except ValueError:
            messagebox.showerror("Generate", "Check the numbers.", parent=self)
            return
        clash = [n for n, m in self.forced.items()
                 if m and n in self.max_each and m > self.max_each[n]]
        if clash:
            messagebox.showerror("Generate", "Min g is larger than max g "
                                 "for: " + ", ".join(clash), parent=self)
            return
        pool = [self.names[i] for i in self.lb.curselection()]
        if self.full_only.get():
            pool = complete_only(pool, app.db, app.ext.get(),
                                 self.full_ch.get(),
                                 keep=set(self.forced) |
                                 ({n for n, _ in app.recipe}
                                  if self.use_fixed.get() else set()))
        pool += [n for n in self.forced if n not in pool]
        if len(pool) < 2:
            messagebox.showerror("Generate", "Select more ingredients.",
                                 parent=self)
            return
        fixed = [(nm, g) for nm, g in app.recipe] if self.use_fixed.get() \
            else []
        self._cancel = False
        self.run_btn.state(["disabled"])
        if self.mode.get() == "biscuits":
            self.run_biscuits(ctx, pool, n)
            return
        if self.mode.get() == "plan":
            self.run_plan(ctx, pool, n, fixed)
            return

        def progress(text, i, total):
            if not self.winfo_exists():
                return
            self.pb["maximum"] = max(1, total)
            self.pb["value"] = i
            self.status.config(text=(text if "/" in text else f"{text} ({i}/{total})"))
            self.update()

        try:
            res = generate_recipes(app.db, pool, ctx, n, max_ing, fixed,
                                   progress, lambda: self._cancel,
                                   n_veg=n_veg, veg_max=veg_max,
                                   veg_max_uses=veg_uses,
                                   veg_min_g=veg_min,
                                   forced=dict(self.forced),
                                   max_each=dict(self.max_each),
                                   unlimited=self.unlimited.get())
        except tk.TclError:              # window closed mid-run
            return
        if not self.winfo_exists():
            return
        self.run_btn.state(["!disabled"])
        self.pb["value"] = 0
        if self._cancel:
            self.status.config(text="Stopped.")
            return
        self.status.config(text=f"Done – {len(res)} recipes.")
        if res:
            GenResultsWindow(app, ctx, res, len(fixed), set(self.forced))


    def run_biscuits(self, ctx, pool, n):
        app = self.app
        try:
            batch = float(self.batch.get())
            if batch <= 0:
                raise ValueError
        except ValueError:
            self.run_btn.state(["!disabled"])
            messagebox.showerror("Biscuits", "Batch must be a positive "
                                 "number of grams.", parent=self)
            return

        def progress(text, i, total):
            if not self.winfo_exists():
                return
            self.pb["maximum"] = max(1, total)
            self.pb["value"] = i
            self.status.config(text=f"{text} ({i}/{total})")
            self.update()
        try:
            res = generate_biscuits(app.db, pool, ctx, n, batch,
                                    dict(self.forced), None,
                                    progress, lambda: self._cancel)
        except tk.TclError:
            return
        if not self.winfo_exists():
            return
        self.run_btn.state(["!disabled"])
        self.pb["value"] = 0
        if self._cancel:
            self.status.config(text="Stopped.")
            return
        if not res:
            self.status.config(text="No biscuit recipes – tick at least one "
                                    "flour and one moist binder.")
            return
        self.status.config(text=f"Done – {len(res)} biscuit recipes.")
        ctx = dict(ctx, stage_name=app.stage.get())
        BiscuitResultsWindow(app, ctx, res, ctx["kcal_target"])


    def run_plan(self, ctx, pool, n, fixed):
        app = self.app
        try:
            nm = int(self.plan_meals.get())
            parts = [float(x) for x in
                     self.plan_split.get().replace(",", "/").split("/")
                     if x.strip()]
            if len(parts) != nm:
                parts = [1.0] * nm
            if nm not in (2, 3) or min(parts) <= 0:
                raise ValueError
        except ValueError:
            self.run_btn.state(["!disabled"])
            messagebox.showerror("Meal plan", "Meals must be 2 or 3; split "
                                 "like 50/50 or 40/30/30.", parent=self)
            return

        def progress(text, i, total):
            if not self.winfo_exists():
                return
            self.pb["maximum"] = max(1, total)
            self.pb["value"] = i
            self.status.config(text=(text if "/" in text
                                     else f"{text} ({i}/{total})"))
            self.update()
        try:
            tr = self.plan_treat.get()
            treats = []
            if tr in app.db:
                try:
                    k = float(self.plan_treat_n.get())
                except ValueError:
                    k = 15.0
                treats = [(tr, k)] if k > 0 else []
            res = generate_meal_plan(app.db, pool, ctx, n, parts, fixed,
                                     dict(self.forced), dict(self.max_each),
                                     progress, lambda: self._cancel,
                                     treats=treats)
        except tk.TclError:
            return
        if not self.winfo_exists():
            return
        self.run_btn.state(["!disabled"])
        self.pb["value"] = 0
        if self._cancel:
            self.status.config(text="Stopped.")
            return
        if not res:
            self.status.config(text="No meal plans – tick more foods "
                                    "(proteins, starches, vegetables).")
            return
        self.status.config(text=f"Done – {len(res)} meal plans.")
        PlanResultsWindow(app, dict(ctx, stage_name=app.stage.get()), res)


class PlanOptionsWindow(tk.Toplevel):
    """Optimiser options for an active meal plan, best first."""
    def __init__(self, app, ctx, plan, current, options):
        super().__init__(app)
        self.app, self.ctx, self.plan, self.options = app, ctx, plan, options
        self.title("Optimiser – meal plan options, best first")
        self.geometry("980x760")
        frm = ttk.Frame(self, padding=8)
        frm.pack(fill="both", expand=True)
        txt = tk.Text(frm, wrap="word", font=("TkFixedFont", 10))
        sb = ttk.Scrollbar(frm, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(fill="both", expand=True)
        en = lambda o: energy_of_target(recipe_kcal(  # noqa: E731
            o["names"], o["grams"], app.db), ctx["kcal_target"], True)[0]
        L = [f"Current plan: day score {current['score']:.3f}, rating "
             f"{current['rating']:.0f}/100, {en(current)}. Ranked by score, "
             "then rating.",
             "", "OPTIONS – best first (* = recommended)"]
        for i, o in enumerate(options, start=1):
            L.append(f" {'*' if o['best'] else ' '}{i:>2}. {o['kind']:<12} "
                     f"score {o['score']:.3f}  rating {o['rating']:.0f}/100  "
                     f"{en(o)}  {o['change']}")
        was = {(str(t), n): g for t, n, g in plan_items(plan)}
        for i, o in enumerate(options, start=1):
            L.append("\n" + "-" * 78)
            L.append(f"OPTION #{i} – {o['kind']}: score {o['score']:.3f}, "
                     f"rating {o['rating']:.0f}/100, {en(o)}")
            p = o["plan"]
            tags = plan_tags(p)
            for t in tags:
                its = [(n, g) for tt, n, g in plan_items(p) if tt == t]
                if not its:
                    continue
                kc = sum(g * (app.db[n]["per100g"]["kcal"] or 0) / 100
                         for n, g in its)
                L.append(f"  {plan_tag_label(t)} ({kc:.0f} kcal)")
                for n, g in its:
                    w_ = was.get((str(t), n))
                    L.append(f"     {n:<44} "
                             + ("   new " if w_ is None else f"{w_:>6.1f}")
                             + f" → {g:>6.1f} g")
            gaps = [(k, v) for k, v in sorted(o["terms"].items(),
                                              key=lambda kv: -kv[1])
                    if v > 1e-3]
            L.append("  Remaining gaps: " + (", ".join(
                f"{k} ({v:.3f})" for k, v in gaps[:5]) or "none"))
        txt.insert("end", "\n".join(L))
        make_readonly(txt)
        text_copy_menu(txt)
        self.txt = txt
        b = ttk.Frame(self, padding=(8, 0, 8, 8))
        b.pack(fill="x")
        self.pick = tk.StringVar(value="1")
        if options:
            ttk.Label(b, text="Option #").pack(side="left")
            ttk.Spinbox(b, from_=1, to=len(options), width=4,
                        textvariable=self.pick).pack(side="left", padx=4)
            ttk.Button(b, text="Apply this option",
                       command=self.apply).pack(side="left")
        ttk.Button(b, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(b, text="Copy all", command=lambda: to_clipboard(
            self, self.txt.get("1.0", "end-1c"))).pack(side="right", padx=6)

    def apply(self):
        try:
            o = self.options[int(self.pick.get()) - 1]
        except (ValueError, IndexError):
            return
        self.app.apply_recipe(o["names"], o["grams"], o["score"],
                              f"Meal plan optimised ({o['kind'].lower()}: "
                              f"{o['change'][:60]})", self.ctx, self,
                              plan=o["plan"])


class PlanResultsWindow(tk.Toplevel):
    def __init__(self, app, ctx, plans):
        super().__init__(app)
        self.app, self.ctx, self.plans = app, ctx, plans
        self.title("Meal plans – different recipe per meal")
        self.geometry("900x760")
        frm = ttk.Frame(self, padding=8)
        frm.pack(fill="both", expand=True)
        txt = tk.Text(frm, wrap="word", font=("TkFixedFont", 10))
        sb = ttk.Scrollbar(frm, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(fill="both", expand=True)
        txt.insert("end", meal_plan_report(plans, app.db, ctx))
        make_readonly(txt)
        text_copy_menu(txt)
        self.txt = txt
        b = ttk.Frame(self, padding=(8, 0, 8, 8))
        b.pack(fill="x")
        ttk.Label(b, text="Plan #").pack(side="left")
        self.pick = tk.StringVar(value="1")
        ttk.Spinbox(b, from_=1, to=len(plans), width=4,
                    textvariable=self.pick).pack(side="left", padx=4)
        ttk.Button(b, text="Use this meal plan", command=self.apply).pack(
            side="left")
        ttk.Label(b, text="   batch days").pack(side="left")
        self.days = tk.StringVar(value="7")
        ttk.Spinbox(b, from_=1, to=30, width=4,
                    textvariable=self.days).pack(side="left", padx=4)
        ttk.Button(b, text="Print…", command=self.print_one).pack(
            side="left")
        ttk.Button(b, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(b, text="Copy all", command=lambda: to_clipboard(
            self, self.txt.get("1.0", "end-1c"))).pack(side="right", padx=6)

    def picked(self):
        try:
            return self.plans[int(self.pick.get()) - 1]
        except (ValueError, IndexError):
            return None

    def apply(self):
        p = self.picked()
        if not p:
            return
        day = meal_plan_day(p)
        self.app.apply_recipe([n for n, _ in day], [g for _, g in day],
                              p["score"], f"Meal plan #{self.pick.get()}",
                              self.ctx, self, plan=p)

    def print_one(self):
        import tempfile
        import webbrowser
        p = self.picked()
        if not p:
            return
        try:
            days = max(1, int(self.days.get()))
        except ValueError:
            days = 7
        f = tempfile.NamedTemporaryFile("w", suffix=".html", delete=False,
                                        encoding="utf-8")
        app = self.app
        try:
            bw, factor = float(app.bw.get()), float(app.factor.get())
        except ValueError:
            bw = factor = None
        f.write(recipe_print_html(
            meal_plan_day(p), app.db, app.current_mer(), app.stage.get(),
            self.ctx, 1, f"Meal plan #{self.pick.get()}", bw, factor,
            plan=p, days=days))
        f.close()
        webbrowser.open("file://" + f.name)


def load_biscuits_dialog(app, parent=None):
    """Ask for a biscuit JSON file and show its recipes (re-checked with
    the current settings) in a BiscuitResultsWindow."""
    parent = parent or app
    path = filedialog.askopenfilename(
        parent=parent, title="Load biscuit recipes",
        filetypes=[("Biscuit recipes", "*.json"), ("All files", "*.*")])
    if not path:
        return
    ctx = dict(app.score_context(), stage_name=app.stage.get())
    try:
        with open(path, encoding="utf-8") as f:
            res, names, skipped = biscuits_from_json(json.load(f), app.db,
                                                     ctx)
    except (OSError, ValueError) as e:
        messagebox.showerror("Load biscuits", f"Could not load the file:\n"
                             f"{e}", parent=parent)
        return
    if skipped:
        messagebox.showwarning("Load biscuits", "Left out foods not in the "
                               "library: " + ", ".join(skipped),
                               parent=parent)
    BiscuitResultsWindow(app, ctx, res, ctx["kcal_target"], names)


class BiscuitResultsWindow(tk.Toplevel):
    def __init__(self, app, ctx, results, need, names=None):
        super().__init__(app)
        self.app, self.ctx, self.results, self.need = app, ctx, results, need
        self.names = list(names or [])
        self.title("Renal-friendly biscuits")
        self.geometry("860x720")
        frm = ttk.Frame(self, padding=8)
        frm.pack(fill="both", expand=True)
        txt = tk.Text(frm, wrap="word", font=("TkFixedFont", 10))
        sb = ttk.Scrollbar(frm, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(fill="both", expand=True)
        txt.insert("end", biscuit_report(results, app.db, ctx, need))
        make_readonly(txt)
        text_copy_menu(txt)
        self.txt = txt
        b = ttk.Frame(self, padding=(8, 0, 8, 8))
        b.pack(fill="x")
        ttk.Label(b, text="Recipe #").pack(side="left")
        self.pick = tk.StringVar(value="1")
        ttk.Spinbox(b, from_=1, to=len(results), width=4,
                    textvariable=self.pick).pack(side="left", padx=4)
        ttk.Button(b, text="Print…", command=self.print_one).pack(
            side="left")
        ttk.Button(b, text="Save as ingredient",
                   command=self.save_one).pack(side="left", padx=4)
        ttk.Button(b, text="Add to meal plan",
                   command=self.add_to_plan).pack(side="left")
        ttk.Button(b, text="Save JSON…",
                   command=self.save_json).pack(side="left", padx=4)
        ttk.Button(b, text="Load JSON…", command=lambda: load_biscuits_dialog(
            app, self)).pack(side="left")
        ttk.Button(b, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(b, text="Copy all", command=lambda: to_clipboard(
            self, self.txt.get("1.0", "end-1c"))).pack(side="right", padx=6)

    def name_of(self, i):
        return (self.names[i] if i < len(self.names) and self.names[i]
                else f"Renal biscuits {i + 1}")

    def save_json(self):
        """Save all these biscuit recipes to a JSON file."""
        path = filedialog.asksaveasfilename(
            parent=self, title="Save biscuit recipes",
            defaultextension=".json", initialfile="renal_biscuits.json",
            filetypes=[("Biscuit recipes", "*.json")])
        if not path:
            return
        data = biscuits_to_json(self.results, [
            self.name_of(i) for i in range(len(self.results))])
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1, ensure_ascii=False)
        except OSError as e:
            messagebox.showerror("Save biscuits", str(e), parent=self)
            return
        messagebox.showinfo("Save biscuits", f"Saved {len(self.results)} "
                            f"recipe(s) to {os.path.basename(path)}.",
                            parent=self)

    def save_one(self):
        """Save the picked biscuit recipe as a library treat; returns its
        name (None if cancelled)."""
        try:
            i = int(self.pick.get()) - 1
            b = self.results[i]
        except (ValueError, IndexError):
            return None
        name = simpledialog.askstring("Save biscuits", "Name:",
                                      initialvalue=self.name_of(i),
                                      parent=self)
        if not name or not name.strip():
            return None
        bw = simpledialog.askfloat(
            "Save biscuits", "Batch weight after baking, g (0 = estimate "
            "at ~8 % moisture):", initialvalue=0, minvalue=0, parent=self)
        if bw is None:
            return None
        name = name.strip()
        self.app.db[name] = biscuit_to_ingredient(b, self.app.db, name,
                                                  bw or None)
        save_db(self.app.db)
        self.app.refresh_list()
        return name

    def add_to_plan(self):
        app = self.app
        if not app.plan:
            messagebox.showinfo("Meal plan", "Use a meal plan first "
                                "(generator → Make: Meal plan → Use this "
                                "meal plan).", parent=self)
            return
        name = self.save_one()
        if not name:
            return
        kg = app.db[name]["per100g"]["kcal"] / 100
        g0 = round(TREAT_SHARE * self.need / kg) if self.need and kg else 15
        k = simpledialog.askfloat("Meal plan", "Grams of baked biscuit a "
                                  f"day ({kg:.1f} kcal/g):",
                                  initialvalue=float(g0),
                                  minvalue=1, maxvalue=500, parent=self)
        if not k:
            return
        items = [x for x in plan_items(app.plan)
                 if not (x[0] == "treats" and x[1] == name)]
        items.append(("treats", name, k))
        app._set_plan(plan_from_items(items, app.plan["shares"]))
        app.refresh_recipe()
        messagebox.showinfo("Meal plan", f"Added {k:g} g of {name} a day. "
                            "Optimise the plan to rebalance the meals.",
                            parent=self)

    def print_one(self):
        import tempfile
        import webbrowser
        try:
            b = self.results[int(self.pick.get()) - 1]
        except (ValueError, IndexError):
            return
        html_ = biscuit_print_html(b, self.app.db, self.ctx, self.need)
        f = tempfile.NamedTemporaryFile("w", suffix=".html", delete=False,
                                        encoding="utf-8")
        f.write(html_)
        f.close()
        webbrowser.open("file://" + f.name)


class GenResultsWindow(tk.Toplevel):
    def __init__(self, app, ctx, results, n_fixed, forced=()):
        super().__init__(app)
        self.app, self.ctx, self.results = app, ctx, results
        self.forced = set(forced)
        self.title("Generated recipes")
        self.geometry("900x760")
        frm = ttk.Frame(self, padding=8)
        frm.pack(fill="both", expand=True)
        txt = tk.Text(frm, wrap="word", font=("TkFixedFont", 10))
        sb = ttk.Scrollbar(frm, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(fill="both", expand=True)
        txt.insert("end", self.report(n_fixed))
        make_readonly(txt)
        text_copy_menu(txt)
        self.txt = txt
        b = ttk.Frame(self, padding=(8, 0, 8, 8))
        b.pack(fill="x")
        ttk.Label(b, text="Recipe #").pack(side="left")
        self.pick = tk.StringVar(value="1")
        ttk.Spinbox(b, from_=1, to=len(results), width=4,
                    textvariable=self.pick).pack(side="left")
        ttk.Button(b, text="Apply to main screen",
                   command=self.apply).pack(side="left", padx=6)
        ttk.Button(b, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(b, text="Copy all", command=lambda: to_clipboard(
            self, self.txt.get("1.0", "end-1c"))).pack(side="right", padx=6)

    def report(self, n_fixed):
        db, ctx = self.app.db, self.ctx
        L = [f"{len(self.results)} recipes, best first  ({self.app.stage.get()}"
             f", {ctx['kcal_target']:.0f} kcal/day). Score 0 = every target "
             "met.", ""]
        for i, (names, g, s, terms) in enumerate(self.results, start=1):
            vecs = [_vec(db[n]) for n in names]
            kcal, per, _ = per1000_from(g, vecs)
            rt, rp = recipe_rating(names, g, db, ctx)
            L.append(f"RECIPE {i}   score {s:.3f}   rating {rt:.0f}/100   "
                     f"({sum(g):.0f} g/day, {kcal:.0f} kcal, " +
                     energy_of_target(kcal, ctx["kcal_target"], True)[0]
                     + ")")
            L.append("  rating: " + ", ".join(
                f"{RATING_LABELS[k]} {rp[k] * 100:.0f}%" for k in RATING_W))
            w = max(len(n) for n in names) + 2
            for j, (n, a) in enumerate(zip(names, g)):
                kc = (db[n]["per100g"]["kcal"] or 0) * a / 100
                tag = ("  (fixed)" if j < n_fixed else
                       "  (forced)" if n in self.forced else "")
                L.append(f"  {n:<{w}} {a:>7.1f} g  {kc:>5.0f} kcal"
                         f"  [{ingredient_role(db[n])}]{tag}"
                         f"{units_note(n, a)}")
            capr = per["ca"] / per["p"] if per["p"] else 0
            L.append(f"  per 1000 kcal: protein {per['protein']:.0f} g, "
                     f"P {max(0, per['p'] - per['p_bind']):.0f} mg, "
                     f"Na {per['na']:.0f}, K {per['k']:.0f} mg, "
                     f"Ca:P {capr:.2f}, EPA+DHA {per['epa_dha']:.0f} mg")
            gaps = [f"{k} {v:.3f}" for k, v in
                    sorted(terms.items(), key=lambda kv: -kv[1])[:4]
                    if v > 1e-3]
            L.append("  remaining gaps: " + (", ".join(gaps) or "none"))
            L.append("")
        if ctx["weights"].get("vitamins", 1) == 0:
            L.append("Vitamin minimums were IGNORED for these recipes – add a "
                     "vitamin supplement (B-complex incl. B12; vitamin A only "
                     "if your vet agrees). The Composition tab still shows "
                     "where each vitamin stands.\n")
        L.append("Notes: unknown nutrient values count as 0. Gaps no food can "
                 "close (often B12) need a supplement – add your product and "
                 "regenerate. Check any new diet with your vet and switch "
                 "gradually.")
        return "\n".join(L)

    def apply(self):
        try:
            i = int(self.pick.get()) - 1
            names, g, s, _ = self.results[i]
        except (ValueError, IndexError):
            return
        self.app.apply_recipe(names, g, s, f"Generated recipe #{i + 1}",
                              self.ctx, self)


def scale_to_target(recipe, db, target_kcal, fixed):
    """Scale non-fixed amounts so the day's recipe supplies target_kcal.
    Returns (new recipe, scale factor) or raises ValueError."""
    kc = {n: (db[n]["per100g"]["kcal"] or 0.0) for n, _ in recipe}
    k_fix = sum(g * kc[n] / 100 for n, g in recipe if n in fixed)
    k_free = sum(g * kc[n] / 100 for n, g in recipe if n not in fixed)
    if k_free <= 0:
        raise ValueError("No energy-providing ingredients left to scale.")
    s = (target_kcal - k_fix) / k_free
    if s <= 0:
        raise ValueError(f"The fixed items already supply {k_fix:.0f} kcal, "
                         f"more than the target {target_kcal:.0f} kcal.")
    out = []
    for n, g in recipe:
        if n in fixed:
            out.append([n, g])
        else:
            v = g * s
            out.append([n, round(v, 1) if v < 20 else round(v)])
    return out, s


class ScaleDialog(tk.Toplevel):
    """Rescale the recipe to the dog's daily energy need (body weight)."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Scale amounts to body weight")
        self.transient(app)
        frm = ttk.Frame(self, padding=10)
        frm.pack(fill="both", expand=True)
        _, t, _ = compute(app.recipe, app.db)
        need = app.current_mer()
        ttk.Label(frm, text=f"Body weight {app.bw.get()} kg × MER factor "
                            f"{app.factor.get()}  →  daily need ≈ {need:.0f} "
                            f"kcal\nCurrent recipe supplies {t['kcal']:.0f} "
                            "kcal").grid(row=0, column=0, columnspan=3,
                                         sticky="w")
        ttk.Label(frm, text="Target kcal/day").grid(row=1, column=0,
                                                    sticky="w", pady=6)
        self.target = tk.StringVar(value=f"{need:.0f}")
        ttk.Entry(frm, textvariable=self.target, width=8).grid(
            row=1, column=1, sticky="w")
        ttk.Label(frm, text="Ingredient", font=("TkDefaultFont", 10,
                                                "bold")).grid(row=2, column=0,
                                                              sticky="w")
        ttk.Label(frm, text="Current g", font=("TkDefaultFont", 10,
                                               "bold")).grid(row=2, column=1)
        ttk.Label(frm, text="Keep fixed", font=("TkDefaultFont", 10,
                                                "bold")).grid(row=2, column=2)
        self.fix = {}
        for r, (n, g) in enumerate(app.recipe, start=3):
            binder = app.db[n]["category"] == "binder"
            var = tk.BooleanVar(value=binder)
            ttk.Label(frm, text=n).grid(row=r, column=0, sticky="w", padx=4)
            ttk.Label(frm, text=f"{g:g}").grid(row=r, column=1, padx=4)
            cb = ttk.Checkbutton(frm, variable=var)
            cb.grid(row=r, column=2)
            if binder:
                cb.state(["disabled"])
            self.fix[n] = var
        r = len(app.recipe) + 3
        ttk.Label(frm, foreground="#555", wraplength=480, justify="left",
                  text="Everything not fixed is scaled by the same factor, so "
                       "the proportions (and the per-1000 kcal analysis) stay "
                       "the same. Tick e.g. the breakfast kibble to keep it at "
                       "its set amount. If she is over- or underweight use her "
                       "ideal weight; in CKD weigh her regularly and adjust "
                       "the MER factor to keep weight stable.").grid(
            row=r, column=0, columnspan=3, sticky="w", pady=8)
        b = ttk.Frame(frm)
        b.grid(row=r + 1, column=0, columnspan=3)
        ttk.Button(b, text="Scale", command=self.apply).pack(side="left",
                                                             padx=4)
        ttk.Button(b, text="Cancel", command=self.destroy).pack(side="left",
                                                                padx=4)
        self.grab_set()

    def apply(self):
        try:
            target = float(self.target.get().replace(",", "."))
            fixed = {n for n, v in self.fix.items() if v.get()}
            new, s = scale_to_target(self.app.recipe, self.app.db, target,
                                     fixed)
        except ValueError as e:
            messagebox.showerror("Scale", str(e), parent=self)
            return
        self.app.recipe = new
        self.app.refresh_recipe()
        self.destroy()
        messagebox.showinfo("Scale", f"Scaled by ×{s:.2f} to {target:.0f} "
                            "kcal/day.")


class OptimiseDialog(tk.Toplevel):
    """Set bounds, priorities and aims; run the optimiser."""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title(f"Optimise recipe  (v{ENGINE_VERSION})")
        self.transient(app)
        stage = app.stage.get()
        ctx0 = app.score_context()
        self.renal = ctx0["renal"]
        self.ranges = ctx0.get("ranges", {})
        self.bw = ctx0.get("bw")
        self.extended = ctx0.get("extended", False)
        self.max_g = ctx0.get("max_g")
        R0 = get_ranges(ctx0)
        # scrollable body (the dialog is tall; laptop screens may be short)
        self._cv = tk.Canvas(self, highlightthickness=0)
        self._sb = ttk.Scrollbar(self, orient="vertical",
                                 command=self._cv.yview)
        self._cv.configure(yscrollcommand=self._sb.set)
        self._cv.pack(side="left", fill="both", expand=True)
        frm = ttk.Frame(self._cv, padding=10)
        self._win = self._cv.create_window(0, 0, window=frm, anchor="nw")
        frm.bind("<Configure>", lambda e: self._cv.configure(
            scrollregion=self._cv.bbox("all")))
        self._cv.bind("<Configure>", lambda e: self._cv.itemconfigure(
            self._win, width=e.width))
        self._cv.bind_all("<MouseWheel>", self._wheel, add="+")
        self._body = frm

        top = ttk.Frame(frm)
        top.pack(fill="x")
        ttk.Label(top, text=f"{stage}  –  target energy (kcal/day)").pack(
            side="left")
        self.kcal = tk.StringVar(value=f"{app.current_mer():.0f}")
        ttk.Entry(top, textvariable=self.kcal, width=8).pack(side="left",
                                                             padx=4)
        ttk.Label(top, foreground="#555",
                  text="default = MER; covers the whole day, so lock "
                       "breakfast kibble if it is in the recipe").pack(
            side="left")

        ing = ttk.LabelFrame(frm, text="Recipe ingredients (g/day)",
                             padding=6)
        ing.pack(fill="x", pady=6)
        self._ing = ing
        for c, h in enumerate(("Ingredient", "Current", "Min", "Max",
                               "Lock at current", "Max from")):
            ttk.Label(ing, text=h, font=("TkDefaultFont", 10, "bold")).grid(
                row=0, column=c, sticky="w", padx=4)
        self.rows = []
        self.plan = app.plan
        self.row_tags = []
        _rows = plan_items(app.plan) if app.plan else \
            [(None, n, g) for n, g in app.recipe]
        if app.plan:
            ttk.Label(frm, foreground="#1b5e20",
                      text="Meal plan active: the optimiser keeps each "
                           "meal's share of energy and scores the whole "
                           "day; foods are tried in each meal, supplements "
                           "at serving.").pack(anchor="w", before=ing)
        for r, (t_, n, g) in enumerate(_rows, start=1):
            self.row_tags.append(t_)
            lo, hi = default_bounds(app.db[n], app.current_mer(),
                                    app.current_bw())
            rec = recommended_max(app.db[n], app.current_bw(),
                                  app.current_mer())
            vmin = tk.StringVar(value=f"{lo:g}")
            vmax = tk.StringVar(value=f"{hi if rec else max(hi, g):g}")
            is_binder = app.db[n]["category"] == "binder"
            lk = tk.BooleanVar(value=is_binder or t_ in LOCKED_TAGS)
            ttk.Label(ing, text=(f"[{plan_tag_label(t_)}] " if app.plan
                                 else "") + n +
                      ("  (binder – vet dose, locked)"
                       if is_binder else "")).grid(
                row=r, column=0, sticky="w", padx=4)
            ttk.Label(ing, text=f"{g:g}").grid(row=r, column=1, sticky="e",
                                               padx=4)
            ttk.Entry(ing, textvariable=vmin, width=7).grid(row=r, column=2,
                                                            padx=4)
            ttk.Entry(ing, textvariable=vmax, width=7).grid(row=r, column=3,
                                                            padx=4)
            cbt = ttk.Checkbutton(ing, variable=lk)
            cbt.grid(row=r, column=4)
            if is_binder:
                cbt.state(["disabled"])
            if rec:
                ttk.Label(ing, foreground="#a00" if g > rec[0] + 1e-9
                          else "#555",
                          text=f"recommended: {rec[1]}" +
                               (" – current is above it" if g > rec[0] + 1e-9
                                else "")).grid(row=r, column=5, sticky="w",
                                               padx=4)
            self.rows.append((n, g, vmin, vmax, lk))

        wf = ttk.LabelFrame(frm, text="Priorities (higher = more important;"
                                      " 0 = ignore)", padding=6)
        wf.pack(fill="x", pady=4)
        self.w = {}
        for i, (k, v) in enumerate(ctx0["weights"].items()):
            r, c = (i // 5) * 2, i % 5
            ttk.Label(wf, text=WEIGHT_LABELS.get(k, k)).grid(row=r, column=c,
                                                      sticky="w", padx=6)
            var = tk.StringVar(value=f"{v:g}")
            ttk.Entry(wf, textvariable=var, width=7).grid(
                row=r + 1, column=c, sticky="w", padx=6, pady=(0, 4))
            self.w[k] = var

        self.aims = {}
        if self.renal:
            af = ttk.LabelFrame(frm, text="Aims per 1000 kcal (editable; "
                                          + ("adapted from blood results"
                                             if self.ranges else
                                             "defaults inside the ACVN range")
                                          + ")", padding=6)
            af.pack(fill="x", pady=4)
            for c, k in enumerate(("protein", "p")):
                ttk.Label(af, text=f"{LABEL[k]} ({UNIT[k]}), range "
                                   f"{R0[k][0]:g}–{R0[k][1]:g}").grid(
                    row=0, column=c * 2, sticky="w", padx=6)
                var = tk.StringVar(value=f"{ctx0['aims'].get(k, ''):}")
                ttk.Entry(af, textvariable=var, width=8).grid(
                    row=0, column=c * 2 + 1, padx=6)
                self.aims[k] = var

        of = ttk.LabelFrame(frm, text="Goal – renal targets or match a "
                                      "commercial reference diet", padding=6)
        of.pack(fill="x", pady=(4, 0), before=self._ing)
        self.refs = load_references()
        objs = ["Renal targets"] + (["Match a reference diet",
                                     "Renal targets + reference diet"]
                                    if self.refs else [])
        ttk.Label(of, text="Objective").pack(side="left")
        self.obj = ttk.Combobox(of, state="readonly", width=30, values=objs)
        self.obj.current(0)
        self.obj.pack(side="left", padx=4)
        ttk.Label(of, text="reference").pack(side="left")
        self.ref_pick = ttk.Combobox(of, state="readonly", width=40,
                                     values=[r["name"] for r in self.refs])
        if self.refs:
            self.ref_pick.current(0)
        self.ref_pick.pack(side="left", padx=4)
        if not self.refs:
            ttk.Label(of, foreground="#a00",
                      text="no reference diets – add them with Compare with "
                           "reference… → Import").pack(side="left")

        sf = ttk.LabelFrame(frm, text="Changes allowed",
                            padding=6)
        sf.pack(fill="both", expand=True, pady=4)
        row0 = ttk.Frame(sf)
        row0.pack(fill="x")
        self.do_all = tk.BooleanVar(value=True)
        ttk.Checkbutton(row0, text="Allow everything (adjust amounts, add, "
                                   "swap and remove foods)",
                        variable=self.do_all,
                        command=self._sync_all).pack(side="left")
        row = ttk.Frame(sf)
        row.pack(fill="x")
        self.do_suggest = tk.BooleanVar(value=True)
        self.do_subs = tk.BooleanVar(value=True)
        self.do_rem = tk.BooleanVar(value=True)
        self._each = [ttk.Checkbutton(row, text=t, variable=v) for t, v in (
            ("Add foods", self.do_suggest),
            ("Swap foods (same type)", self.do_subs),
            ("Remove foods", self.do_rem))]
        for i, cb in enumerate(self._each):
            cb.pack(side="left", padx=(0 if i == 0 else 8, 0))
        self._sync_all()
        self.full_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(row, text="Only foods with complete data",
                        variable=self.full_only).pack(side="left",
                                                      padx=(8, 0))
        ext_switch(row, self.app).pack(side="left", padx=(8, 0))
        ttk.Label(row, text="   max. to combine").pack(side="left")
        self.max_add = tk.StringVar(value="3")
        ttk.Spinbox(row, from_=1, to=6, textvariable=self.max_add,
                    width=4).pack(side="left", padx=4)
        self._all_row = row
        self.share_ex = tk.BooleanVar(value=opt_shares_exclusions())
        ttk.Checkbutton(sf, variable=self.share_ex, command=self._share_changed,
                        text="Use the recipe generator's exclusions (one "
                             "shared list)").pack(anchor="w", pady=(4, 0))
        self.cand_lbl = ttk.Label(sf, foreground="#555")
        self.cand_lbl.pack(anchor="w")
        self._cand_text()
        self.cand_names = sorted(
            (n for n in app.db if n not in dict(app.recipe)
             and app.db[n]["category"] not in ("binder",) + COMPOSITE_CATS
             and app.db[n]["per100g"]["kcal"] is not None), key=str.lower)
        self.cand = tk.Listbox(sf, selectmode="multiple", height=9,
                               exportselection=False)
        excluded = load_excluded(opt_excluded_key())
        for i, n in enumerate(self.cand_names):
            self.cand.insert("end", n)
            if n not in excluded:
                self.cand.select_set(i)
        self.cand.bind("<<ListboxSelect>>", lambda e: self.save_excl())
        self.bind("<FocusIn>", lambda e: (sync_excluded_list(
            self, e, self.cand, self.cand_names, opt_excluded_key),
            self._all_ref()))
        self.cand.pack(fill="both", expand=True)
        af = ttk.Frame(self._all_row)
        af.pack(side="right")
        self._all_ref = select_all_tick(af, self.cand, self.save_excl)

        bot = ttk.Frame(frm)
        bot.pack(fill="x", pady=(8, 0))
        self.run_btn = ttk.Button(bot, text="Find options",
                                  command=self.run)
        self.run_btn.pack(side="left")
        ttk.Button(bot, text="Close", command=self.destroy).pack(side="left",
                                                                 padx=6)
        self.status = ttk.Label(bot, foreground="#555")
        self.status.pack(side="left", padx=10)
        self.update_idletasks()             # fit small (laptop) screens
        over = self._body.winfo_reqheight() + 80 - self.winfo_screenheight()
        if over > 0:
            self.cand.config(height=max(4, 9 - over // 17 - 1))
            self.update_idletasks()
        h = self._body.winfo_reqheight()
        maxh = self.winfo_screenheight() - 80
        self._cv.configure(width=self._body.winfo_reqwidth(),
                           height=min(h, maxh))
        if h > maxh:
            self._sb.pack(side="right", fill="y")

    def _wheel(self, e):
        try:
            if self.winfo_exists() and str(e.widget).startswith(str(self)) \
                    and not isinstance(e.widget, tk.Listbox):
                self._cv.yview_scroll(int(-e.delta / 120) or
                                      (-1 if e.delta > 0 else 1), "units")
        except tk.TclError:
            pass

    def _sync_all(self):
        on = self.do_all.get()
        for v in (self.do_suggest, self.do_subs, self.do_rem):
            if on:
                v.set(True)
        for cb in self._each:
            cb.state(["disabled"] if on else ["!disabled"])

    def save_excl(self):
        sel = set(self.cand.curselection())
        key = opt_excluded_key()
        save_excluded(merge_excluded(
            load_excluded(key), self.cand_names,
            [n for i, n in enumerate(self.cand_names) if i not in sel]), key)

    def _cand_text(self):
        self.cand_lbl.config(
            text="Candidates (click to include/exclude, e.g. untick animal "
                 "products; remembered" + (", shared with the generator):"
                                           if self.share_ex.get() else
                                           ", optimiser only):"))

    def _share_changed(self):
        """Switch between the shared list and the optimiser's own list;
        the own list starts as a copy of the shared one."""
        on = self.share_ex.get()
        if not on and "opt_excluded" not in load_prefs():
            save_excluded(load_excluded(), "opt_excluded")
        set_opt_shares_exclusions(on)
        self._cand_text()
        sync_excluded_list(self, None, self.cand, self.cand_names,
                           opt_excluded_key())
        self._all_ref()

    def run(self):
        app = self.app
        try:
            ctx = {"kcal_target": float(self.kcal.get()), "bw": self.bw,
                   "extended": self.extended, "max_g": self.max_g,
                   "renal": self.renal, "ranges": dict(self.ranges),
                   "weights": {k: float(v.get()) for k, v in self.w.items()},
                   "aims": {k: to_float(v.get()) for k, v in
                            self.aims.items()}}
            ctx["aims"] = {k: v for k, v in ctx["aims"].items() if v}
            if self.obj.current() > 0 and self.refs:
                ctx = reference_context(
                    ctx, self.refs[max(0, self.ref_pick.current())],
                    "match" if self.obj.current() == 1 else "both")
            names, bounds, x0 = [], [], []
            for n, g, vmin, vmax, lk in self.rows:
                lo, hi = float(vmin.get()), float(vmax.get())
                if lo > hi:
                    raise ValueError(f"Min > max for {n}")
                names.append(n)
                bounds.append((lo, hi, lk.get()))
                x0.append(g)
            max_add = int(self.max_add.get())
        except ValueError as e:
            messagebox.showerror("Optimise", f"Check the inputs:\n{e}",
                                 parent=self)
            return
        if ctx["kcal_target"] <= 0 or not names:
            messagebox.showerror("Optimise", "Need a recipe and a positive "
                                 "energy target.", parent=self)
            return
        self.run_btn.state(["disabled"])
        vecs = [_vec(app.db[n]) for n in names]
        before = score_amounts(x0, vecs, ctx)

        def progress(i, total, name):
            self.status.config(text=f"Testing {i + 1}/{total}: {name}")
            self.update()

        if self.plan:
            cands = [self.cand_names[i] for i in self.cand.curselection()]
            if self.full_only.get():
                cands = complete_only(cands, app.db, self.extended)
            try:
                cur, opts = plan_options(
                    self.plan, app.db, ctx, bounds, cands,
                    self.do_suggest.get(), self.do_subs.get(),
                    self.do_rem.get(), max_add, progress)
            finally:
                if self.winfo_exists():
                    self.run_btn.state(["!disabled"])
                    self.status.config(text="Done.")
            PlanOptionsWindow(app, ctx, self.plan, cur, opts)
            return

        try:
            if self.do_suggest.get():
                cands = [self.cand_names[i] for i in self.cand.curselection()]
                if self.full_only.get():
                    cands = complete_only(cands, app.db, self.extended)
                base, singles, combo = suggest_additions(
                    names, app.db, bounds, x0, ctx, cands, max_add, progress)
            else:
                self.status.config(text="Optimising…")
                self.update()
                base, singles, combo = (optimise(names, app.db, bounds, x0,
                                                 ctx), [], None)
            subs = []
            if self.do_subs.get():
                pool_s = ([self.cand_names[i] for i in self.cand.curselection()]
                          if self.do_suggest.get() else
                          [n for n in app.db if n not in
                           load_excluded(opt_excluded_key())])
                if self.full_only.get():
                    pool_s = complete_only(pool_s, app.db, self.extended)
                subs = suggest_substitutions(
                    names, app.db, bounds, base, ctx, pool_s,
                    lambda i, t, nm: progress(i, t, "swap " + nm))
            rems = []
            if self.do_rem.get():
                rems = suggest_removals(
                    names, app.db, bounds, base, ctx,
                    lambda i, t, nm: progress(i, t, "without " + nm))
        finally:
            if self.winfo_exists():
                self.run_btn.state(["!disabled"])
                self.status.config(text="Done.")
        ResultsWindow(app, ctx, names, x0, before, base, singles, combo,
                      bounds, subs=subs, rems=rems)


class ResultsWindow(tk.Toplevel):
    """Optimiser results as one ranked list of options (best first), with
    details, Apply option # and a panel to add/remove foods yourself."""
    def __init__(self, app, ctx, names, x0, before, base, singles, combo,
                 bounds=None, title="Optimiser – options, best first",
                 subs=(), rems=()):
        super().__init__(app)
        self.app = app
        self.bounds = bounds
        self.subs = list(subs or [])
        self.rems = list(rems or [])
        self.title(title)
        self.geometry("1020x780")
        self.names, self.base, self.singles, self.combo = (names, base,
                                                           singles, combo)
        self.x0 = list(x0)
        self.ctx = ctx
        self.current, self.options = optimiser_options(
            {"ctx": ctx, "names": names, "x0": x0, "base": base,
             "singles": singles, "combo": combo, "subs": self.subs,
             "rems": self.rems}, app.db)
        if bounds is None:                  # result of "your changes"
            for o in self.options:
                o["kind"] = "Your changes"
        frm = ttk.Frame(self, padding=8)
        frm.pack(fill="both", expand=True)
        txt = tk.Text(frm, wrap="word", font=("TkFixedFont", 10))
        sb = ttk.Scrollbar(frm, command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        txt.pack(fill="both", expand=True)
        txt.insert("end", self.report(ctx, x0, before))
        make_readonly(txt)
        text_copy_menu(txt)
        self.txt = txt

        b = ttk.Frame(self, padding=(8, 0, 8, 8))
        b.pack(fill="x")
        self.pick = tk.StringVar(value="1")
        if self.options:
            ttk.Label(b, text="Option #").pack(side="left")
            ttk.Spinbox(b, from_=1, to=len(self.options), width=4,
                        textvariable=self.pick).pack(side="left", padx=4)
            ttk.Button(b, text="Apply this option",
                       command=self.apply_option).pack(side="left")
            ttk.Label(b, foreground="#555",
                      text="  (#1 = ★ recommended; nothing changes until you "
                           "apply – Undo is on the main window)").pack(
                side="left")
        ttk.Button(b, text="Close", command=self.destroy).pack(side="right")
        ttk.Button(b, text="Copy all", command=lambda: to_clipboard(
            self, self.txt.get("1.0", "end-1c"))).pack(side="right", padx=6)

        if bounds is not None:
            mf = ttk.LabelFrame(self, padding=6,
                                text="Fine-tune yourself: add or remove foods "
                                     "and re-optimise, starting from the "
                                     "Option # above (min = max fixes the "
                                     "amount; blank = default)")
            mf.pack(fill="x", padx=8, pady=(0, 8))
            r = ttk.Frame(mf)
            r.pack(fill="x")
            self.m_pick = ttk.Combobox(
                r, width=40, values=sorted(
                    (n for n in app.db
                     if app.db[n]["per100g"]["kcal"] is not None),
                    key=str.lower))
            self.m_pick.pack(side="left")
            ttk.Label(r, text=" min g").pack(side="left")
            self.m_lo = tk.StringVar()
            ttk.Entry(r, textvariable=self.m_lo, width=6).pack(side="left")
            ttk.Label(r, text=" max g").pack(side="left")
            self.m_hi = tk.StringVar()
            ttk.Entry(r, textvariable=self.m_hi, width=6).pack(side="left")
            ttk.Button(r, text="Add", command=self.add_manual).pack(
                side="left", padx=4)
            ttk.Button(r, text="Remove selected",
                       command=self.remove_manual).pack(side="left")
            r2 = ttk.Frame(mf)
            r2.pack(fill="x", pady=(4, 0))
            ttk.Label(r2, text="Remove").pack(side="left")
            self.m_rm_pick = ttk.Combobox(
                r2, width=40, state="readonly",
                values=sorted({n for o in self.options for n in o["names"]}
                              | set(names), key=str.lower))
            self.m_rm_pick.pack(side="left", padx=4)
            ttk.Button(r2, text="Remove from recipe",
                       command=self.add_removal).pack(side="left")
            self.manual = {}
            self.manual_rm = []
            self.m_list = tk.Listbox(mf, height=3, exportselection=False)
            self.m_list.pack(fill="x", pady=4)
            ttk.Button(mf, text="Re-optimise with these",
                       command=self.run_manual).pack(anchor="w")

    def picked(self):
        try:
            return self.options[int(self.pick.get()) - 1]
        except (ValueError, IndexError):
            return None

    def apply_option(self):
        o = self.picked()
        if o:
            self.apply(o["names"], o["grams"], o["score"],
                       f"Optimised ({o['kind'].lower()}: {o['change'][:60]})")

    def add_removal(self):
        n = self.m_rm_pick.get().strip()
        if n and n not in self.manual_rm:
            self.manual_rm.append(n)
            self._refresh_manual()

    def _refresh_manual(self):
        self.m_list.delete(0, "end")
        for n in self.manual_rm:
            self.m_list.insert("end", f"REMOVE  {n}")
        for k, (a, b) in self.manual.items():
            self.m_list.insert("end", f"{k}  –  min "
                               f"{'default' if a is None else f'{a:g} g'}, max "
                               f"{'default' if b is None else f'{b:g} g'}")

    def add_manual(self):
        n = self.m_pick.get().strip()
        if n not in self.app.db:
            messagebox.showerror("Add ingredient", "Pick an ingredient from "
                                 "the list.", parent=self)
            return
        try:
            lo, hi = to_float(self.m_lo.get()), to_float(self.m_hi.get())
        except ValueError:
            messagebox.showerror("Add ingredient", "Min/max must be numbers.",
                                 parent=self)
            return
        if lo is not None and hi is not None and lo > hi:
            messagebox.showerror("Add ingredient", "Min is larger than max.",
                                 parent=self)
            return
        self.manual[n] = (lo, hi)
        self.m_pick.set("")
        self.m_lo.set("")
        self.m_hi.set("")
        self._refresh_manual()

    def remove_manual(self):
        nr = len(self.manual_rm)
        keys = list(self.manual)
        for i in sorted(self.m_list.curselection(), reverse=True):
            if i < nr:
                self.manual_rm.pop(i)
            else:
                self.manual.pop(keys[i - nr], None)
        self._refresh_manual()

    def run_manual(self):
        if not self.manual and not self.manual_rm:
            messagebox.showinfo("Add ingredient", "Add or remove at least "
                                "one ingredient first.", parent=self)
            return
        o = self.picked() or {"names": self.names, "grams": self.base[0],
                              "score": self.base[1]}
        cn, cg, cs = o["names"], o["grams"], o["score"]
        bm = dict(zip(self.names, self.bounds))
        cb = [bm.get(n) or (*default_bounds(self.app.db[n],
                                            self.ctx["kcal_target"],
                                            self.ctx.get("bw")), False)
              for n in cn]
        rm_ = [n for n in self.manual_rm if n in cn]
        adds = [(n, lo, hi) for n, (lo, hi) in self.manual.items()
                if n not in cn]
        if not rm_ and not adds:
            messagebox.showinfo("Add ingredient", "Those changes are already "
                                "in this option.", parent=self)
            return
        if len(rm_) >= len(cn) and not adds:
            messagebox.showerror("Remove", "That would remove everything.",
                                 parent=self)
            return
        n2, g2, s2, t2 = remove_and_add(cn, self.app.db, cb, cg, self.ctx,
                                        rm_, adds)
        was = dict(zip(self.names, self.x0))
        x0 = [was.get(n, 0.0) for n in n2]
        ResultsWindow(self.app, self.ctx, n2, x0, (cs,), (g2, s2, t2), [],
                      None, None, title="Optimised with your changes")

    def report(self, ctx, x0, before):
        db = self.app.db
        L = []
        rm = ctx.get("ref_match")
        goal = ("every target met" if not rm else
                f"same as {rm['name']} per 1000 kcal" +
                ("" if rm["only"] else " and every renal target met"))
        cur = self.current
        L.append(f"Score: 0 = {goal}. Ranked by score, then rating (0-100, "
                 "higher = better).")
        L.append(f"Energy target: {ctx['kcal_target']:.0f} kcal/day")
        en = lambda o: energy_of_target(recipe_kcal(  # noqa: E731
            o["names"], o["grams"], self.app.db), ctx["kcal_target"],
            True)[0]
        L.append(f"Current recipe: score {cur['score']:.3f}, rating "
                 f"{cur['rating']:.0f}/100, {en(cur)}\n")
        L.append("OPTIONS – best first (* = recommended)")
        for i, o in enumerate(self.options, start=1):
            L.append(f" {'*' if o['best'] else ' '}{i:>2}. {o['kind']:<12} "
                     f"score {o['score']:.3f}  rating {o['rating']:.0f}/100  "
                     f"{en(o)}  {o['change']}")
            if o["why"] != "–":
                L.append(f"       improves: {o['why']}")
        ref = next((r for r in load_references() if rm and
                    r["name"] == rm["name"]), None)
        c0 = {k: v for k, v in ctx.items() if k != "ref_match"}
        was = dict(zip(self.names, x0))
        for i, o in enumerate(self.options, start=1):
            names, g = o["names"], o["grams"]
            L.append("\n" + "-" * 78)
            L.append(f"OPTION #{i}{' (recommended)' if o['best'] else ''} – "
                     f"{o['kind']}: score {o['score']:.3f} "
                     f"{score_change(o['score'], cur['score'])}, rating "
                     f"{o['rating']:.0f}/100, {en(o)}")
            w = max(len(n) for n in list(names) + list(self.names)) + 2
            for n, b_ in zip(names, g):
                a_ = was.get(n)
                L.append(f"  {n:<{w}} "
                         + ("    new  " if a_ is None else f"{a_:>7.1f} g")
                         + f" → {b_:>7.1f} g{units_note(n, b_)}")
            for n in self.names:
                if n not in names:
                    L.append(f"  {n:<{w}} {was[n]:>7.1f} g →  removed")
            L.append("")
            L += self.metrics(names, g, ctx)
            L.append("  Remaining gaps: " + (", ".join(
                f"{k} ({v:.3f})" for k, v in sorted(
                    o["terms"].items(), key=lambda kv: -kv[1])[:6]
                if v > 1e-4) or "none – all targets met"))
            if ref:
                _, tot, miss = compute(list(zip(names, g)), db)[:3]
                L.append(f"\n  vs {ref['name']} (per 1000 kcal)")
                for row in reference_rows(tot, ref, miss, ctx.get("extended")):
                    n_, u_, a2, b2, d_ = [str(x).replace("≥", ">=")
                                          for x in row]
                    L.append(f"    {n_:<26} {u_:<7} {a2:>10} {b2:>10} "
                             f"{d_:>7}")
                L.append(f"    Usual score (renal targets): reference "
                         f"{reference_score(ref, c0)[0]:.3f}, this option "
                         f"{score_amounts(g, [_vec(db[n]) for n in names], c0)[0]:.3f}")
        L.append("\nNOTES\n  • Unknown nutrient values count as 0 here, so "
                 "items with missing data can look better than they are.\n"
                 "  • Gaps that no food in the library can close (often B12, "
                 "vitamin A, Ca on plant-based recipes) point to a supplement "
                 "– add your product via New/From label and re-run.\n"
                 "  • Aims are this app's editable defaults inside the ACVN "
                 "range, not published targets. Check any change with your "
                 "vet, and switch foods gradually.")
        return "\n".join(L)

    def metrics(self, names, g, ctx):
        vecs = [_vec(self.app.db[n]) for n in names]
        kcal, per, t = per1000_from(g, vecs)
        rows = [f"Per 1000 kcal  ({kcal:.0f} kcal/day, {sum(g):.0f} g/day):"]
        for k in ("protein", "p", "na", "k", "ca", "epa_dha"):
            R = get_ranges(ctx)
            st, _ = status_for(k, per[k], ctx["renal"], R)
            rng = (f"renal {R[k][0]:g}–{R[k][1]:g}" if ctx["renal"] and
                   k in RENAL else f"AAFCO ≥{AAFCO.get(k, '–')}")
            rows.append(f"  {LABEL[k]:<12} {per[k]:>8.1f} {UNIT[k]:<4} "
                        f"[{rng}]  {st}")
        if per["p_bind"]:
            pe = max(0.0, per["p"] - per["p_bind"])
            rows.append(f"  P net of binder (est.) {pe:>8.1f} mg")
        if per["p"]:
            rows.append(f"  Ca:P ratio   {per['ca'] / per['p']:>8.2f}      "
                        f"[1–2]")
        return rows

    @staticmethod
    def gaps(terms):
        items = sorted(terms.items(), key=lambda kv: -kv[1])
        return ([f"  {k:<26} {v:.3f}" for k, v in items[:8] if v > 1e-4]
                or ["  none – all targets met"])

    def apply(self, names, g, score, label):
        self.app.apply_recipe(names, g, score, label, self.ctx, self)


class RefCompareWindow(tk.Toplevel):
    """Recipe vs a reference diet (renal_references.json), per 1000 kcal;
    also imports / exports / deletes reference diets."""
    COLS = [("n", "Nutrient", 200), ("u", "Unit", 70),
            ("r", "Recipe /1000 kcal", 140), ("f", "Reference /1000 kcal",
                                               160), ("d", "Difference", 100)]

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Compare with a reference diet")
        self.geometry("780x740")
        frm = ttk.Frame(self, padding=8)
        frm.pack(fill="both", expand=True)
        top = ttk.Frame(frm)
        top.pack(fill="x")
        ttk.Label(top, text="Reference").pack(side="left")
        self.pick = ttk.Combobox(top, state="readonly", width=46)
        self.pick.pack(side="left", padx=6)
        self.pick.bind("<<ComboboxSelected>>", lambda e: self.fill())
        bar = ttk.Frame(frm)
        bar.pack(fill="x", pady=(6, 0))
        for txt, cmd in [("Import CSV/JSON…", self.do_import),
                         ("CSV template…", self.do_template),
                         ("Export…", self.do_export),
                         ("Delete selected", self.do_delete)]:
            ttk.Button(bar, text=txt, command=cmd).pack(side="left", padx=1)
        box, self.tree = scrolled_tree(frm, columns=[c for c, _, _ in
                                                     self.COLS],
                                       show="headings", height=16)
        for c, t, w in self.COLS:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor="w" if c in "nu" else "e")
        box.pack(fill="both", expand=True, pady=6)
        self.score_lbl = ttk.Label(frm, wraplength=740, justify="left",
                                   font=("TkDefaultFont", 10, "bold"))
        self.score_lbl.pack(anchor="w", pady=(0, 4))
        self.note = ttk.Label(frm, foreground="#555", wraplength=740,
                              justify="left")
        self.note.pack(anchor="w")
        self.reload()

    def reload(self, select=None):
        self.refs = load_references()
        names = [r["name"] for r in self.refs]
        self.pick["values"] = names
        if names:
            self.pick.current(names.index(select) if select in names else 0)
        else:
            self.pick.set("")
        self.fill()

    def fill(self):
        self.tree.delete(*self.tree.get_children())
        if not self.refs:
            self.score_lbl.config(text="")
            self.note.config(text="No reference diets loaded - use Import "
                                  "(CSV template or JSON; an ingredient JSON "
                                  "also works).")
            return
        ref = self.refs[max(0, self.pick.current())]
        a = analyse_recipe(self.app.recipe, self.app.db,
                           self.app.current_mer(), self.app.stage.get(),
                           self.app.score_context())
        if a["mass"] > 0:
            for row in reference_rows(a["totals"], ref, a["missing"],
                                      self.app.ext.get()):
                self.tree.insert("", "end", values=[
                    str(x).replace("≥", ">=") for x in row])
        rsc, rterms, rg = reference_score(ref, self.app.score_context())
        gaps = ", ".join(f"{k} ({v:.3f})" for k, v in
                         sorted(rterms.items(), key=lambda kv: -kv[1])
                         if v > 1e-3)[:200]
        self.score_lbl.config(
            text=(f"Usual score - reference: {rsc:.3f}   this recipe: "
                  + (f"{a['score']:.3f}" if a.get("score") is not None
                     else "-") + f"   (reference fed at {rg:.0f} g/day; "
                  f"gaps: {gaps or 'none'}; undeclared EPA+DHA = 0)")
            if rsc is not None else "")
        self.note.config(
            text="For comparison only - not an ingredient. '>=' = lower "
                 "bound: label gives only added amounts, or an ingredient's "
                 "value is unknown. " + ref.get("note", "")
                 + ("\nSource: " + ref["source"] if ref.get("source")
                    else ""))

    def do_import(self):
        path = filedialog.askopenfilename(parent=self, filetypes=[
            ("CSV or JSON", "*.csv *.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            with open(path, encoding="utf-8-sig") as f:
                items = parse_references(path, f.read())
            n_new, n_upd = import_references(items)
        except (OSError, ValueError, KeyError, TypeError) as e:
            messagebox.showerror("Import", f"Import failed:\n{e}",
                                 parent=self)
            return
        self.reload(items[0]["name"] if items else None)
        messagebox.showinfo("Import", f"Imported {len(items)} ({n_new} new, "
                            f"{n_upd} updated).", parent=self)

    def do_template(self):
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".csv",
            initialfile="reference_template.csv")
        if path:
            with open(path, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerows(reference_template_rows())

    def do_export(self):
        path = filedialog.asksaveasfilename(
            parent=self, defaultextension=".json",
            initialfile="renal_references.json")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.refs, f, indent=1, ensure_ascii=False)

    def do_delete(self):
        if not self.refs:
            return
        name = self.refs[max(0, self.pick.current())]["name"]
        if messagebox.askyesno("Delete", f"Delete reference '{name}'?",
                               parent=self):
            delete_reference(name)
            self.reload()


def scrolled_tree(parent, **kw):
    """Treeview with vertical + horizontal scrollbars (grid in its own
    frame) and Shift+wheel for sideways scrolling. Returns (frame, tree)."""
    box = ttk.Frame(parent)
    tree = ttk.Treeview(box, **kw)
    vs = ttk.Scrollbar(box, orient="vertical", command=tree.yview)
    hs = ttk.Scrollbar(box, orient="horizontal", command=tree.xview)
    tree.configure(yscrollcommand=vs.set, xscrollcommand=hs.set)
    tree.grid(row=0, column=0, sticky="nsew")
    vs.grid(row=0, column=1, sticky="ns")
    hs.grid(row=1, column=0, sticky="ew")
    box.rowconfigure(0, weight=1)
    box.columnconfigure(0, weight=1)

    def side(e):
        step = -1 if (getattr(e, "delta", 0) > 0 or e.num == 4) else 1
        tree.xview_scroll(step * 3, "units")
        return "break"
    tree.bind("<Shift-MouseWheel>", side)          # Windows / macOS
    tree.bind("<Shift-Button-4>", side)            # Linux
    tree.bind("<Shift-Button-5>", side)
    return box, tree


FLAG_COL = ("flags", "Traffic light", 230)


def tk_brk_cols(cols):
    """Desktop breakdown columns: traffic-light summary after the name."""
    return [cols[0], FLAG_COL] + list(cols[1:])


class App(tk.Tk):
    RES_COLS = [("nutrient", "Nutrient", 230), ("unit", "Unit", 90),
                ("total", "Recipe total", 170), ("per100", "/100 g fed", 95),
                ("dm", "/100 g DM", 95), ("per1000", "/1000 kcal", 100),
                ("day", "Per day", 90), ("meal", "Per meal", 80),
                ("renal", "Renal range", 110),
                ("aafco", "AAFCO min", 100), ("status", "Status", 260)]

    BRK_COLS = BRK_COLS

    def __init__(self):
        super().__init__()
        self.title(f"Renal Diet Composition Calculator (dogs)  –  v{ENGINE_VERSION}")
        self.geometry("1500x860")
        self._style()
        self.db = load_db()
        self.recipe = []            # list of [name, grams]
        self.plan = None            # active meal plan (recipe = its day)
        self.score_ctx = None       # settings from the last optimiser run
        self.recipe_note = ""       # e.g. "Optimised recipe – score 0.29"
        self.applied_recipe = None  # snapshot of the applied recipe
        self.hist, self.hist_pos = [], -1   # undo / redo of recipe changes
        self.bloods = {}            # last blood results entered
        self._dog_saved, self._dog_job = None, None
        self._build()
        self._load_dog()
        self.refresh_list()
        self.recalc()

    # ---------------- layout
    def _style(self):
        """Size table rows from the real font height so text is never
        clipped on high-DPI / scaled displays."""
        st = ttk.Style(self)
        fonts = [tkfont.nametofont(n) for n in
                 ("TkDefaultFont", "TkTextFont", "TkHeadingFont")]
        line = max(f.metrics("linespace") for f in fonts)
        st.configure("Treeview", rowheight=int(line * 1.45))
        st.configure("Treeview.Heading", padding=(4, 4))

    def _build(self):
        top = ttk.Frame(self, padding=(8, 6))
        top.pack(fill="x")
        ttk.Label(top, text="Body weight (kg)").pack(side="left")
        self.bw = tk.StringVar(value="6")
        ttk.Entry(top, textvariable=self.bw, width=6).pack(side="left",
                                                           padx=(2, 12))
        ttk.Label(top, text="Age (y)").pack(side="left")
        self.age = tk.StringVar(value="")
        ttk.Entry(top, textvariable=self.age, width=4).pack(side="left",
                                                            padx=(2, 6))
        self.activity = tk.StringVar(value="normal")
        ttk.Combobox(top, textvariable=self.activity, values=ACTIVITY,
                     state="readonly", width=7).pack(side="left",
                                                     padx=(0, 6))
        ttk.Button(top, text="Suggest factor",
                   command=self.suggest_factor).pack(side="left",
                                                     padx=(0, 12))
        ttk.Label(top, text="MER factor (× 70·BW^0.75)").pack(side="left")
        self.factor = tk.StringVar(value="1.6")
        ttk.Entry(top, textvariable=self.factor, width=5).pack(side="left",
                                                               padx=(2, 12))
        ttk.Label(top, text="Max food (g/day)").pack(side="left")
        self.max_g = tk.StringVar(value="")
        ttk.Entry(top, textvariable=self.max_g, width=6).pack(side="left",
                                                              padx=(2, 12))
        ttk.Label(top, text="Meals/day").pack(side="left")
        self.meals = tk.StringVar(value="2")
        ttk.Spinbox(top, from_=1, to=6, textvariable=self.meals,
                    width=3).pack(side="left", padx=(2, 12))
        ttk.Label(top, text="IRIS stage").pack(side="left")
        self.stage = tk.StringVar(value="Stage 2")
        cb = ttk.Combobox(top, textvariable=self.stage, values=list(STAGES),
                          state="readonly", width=26)
        cb.pack(side="left", padx=(2, 12))
        cb.bind("<<ComboboxSelected>>", lambda e: self.recalc())
        self.ext = tk.BooleanVar(value=False)   # switch: generator/optimiser
        for var in (self.bw, self.factor):
            var.trace_add("write", lambda *a: self._dog_changed())
        self.max_g.trace_add("write", lambda *a: self.recalc())
        self.meals.trace_add("write", lambda *a: self.refresh_recipe())
        ttk.Button(top, text="Export results CSV",
                   command=self.export_results).pack(side="right")
        ttk.Button(top, text="Daily targets",
                   command=lambda: DailyTargetsWindow(self)).pack(
            side="right", padx=6)
        ttk.Button(top, text="Compare with reference…",
                   command=lambda: RefCompareWindow(self)).pack(
            side="right", padx=6)
        ttk.Button(top, text="Copy results",
                   command=lambda: self.copy_table(False, notes=True)).pack(
            side="right", padx=6)

        bl = ttk.Frame(self, padding=(8, 0, 8, 2))
        bl.pack(fill="x")
        ttk.Label(bl, text="🩸 Blood results:",
                  font=("TkDefaultFont", 9, "bold")).pack(side="left")
        self.blood_line = ttk.Label(bl, text="", foreground="#444")
        self.blood_line.pack(side="left", padx=4)
        ttk.Button(bl, text="Enter / view…",
                   command=lambda: BloodDialog(self)).pack(side="left",
                                                           padx=6)
        for var in (self.age, self.activity, self.meals, self.stage,
                    self.ext, self.max_g):
            var.trace_add("write", lambda *a: self.remember_dog())

        pw = ttk.PanedWindow(self, orient="horizontal")
        pw.pack(fill="both", expand=True, padx=6, pady=4)

        # ---- left: ingredient library + recipe
        left = ttk.Frame(pw, padding=4)
        pw.add(left, weight=1)
        lib = ttk.LabelFrame(left, text="Ingredient library", padding=4)
        lib.pack(fill="both", expand=True)
        self.search = tk.StringVar()
        self.search.trace_add("write", lambda *a: self.refresh_list())
        ttk.Entry(lib, textvariable=self.search).pack(fill="x")
        self.lib_list = tk.Listbox(lib, height=14, exportselection=False)
        self.lib_list.pack(fill="both", expand=True, pady=3)
        self.lib_list.bind("<Double-Button-1>", lambda e: self.add_to_recipe())
        self.lib_list.bind("<<ListboxSelect>>", self.show_note)
        self.note_lbl = ttk.Label(lib, foreground="#555", wraplength=380)
        self.note_lbl.pack(fill="x")
        row = ttk.Frame(lib)
        row.pack(fill="x", pady=3)
        ttk.Label(row, text="Amount (g)").pack(side="left")
        self.amount = tk.StringVar(value="100")
        ttk.Entry(row, textvariable=self.amount, width=8).pack(side="left",
                                                               padx=4)
        ttk.Button(row, text="Add to recipe →",
                   command=self.add_to_recipe).pack(side="left")
        r2 = ttk.Frame(lib)
        r2.pack(fill="x")
        for txt, cmd in [("New", self.new_ing), ("Edit", self.edit_ing),
                         ("Delete", self.delete_ing),
                         ("From label…", self.label_ing)]:
            ttk.Button(r2, text=txt, command=cmd).pack(side="left", padx=1)
        r3 = ttk.Frame(lib)
        r3.pack(fill="x", pady=(2, 0))
        for txt, cmd in [("Import CSV/JSON", self.import_db),
                         ("CSV template", self.export_template),
                         ("Export library", self.export_db)]:
            ttk.Button(r3, text=txt, command=cmd).pack(side="left", padx=1)

        rec = ttk.LabelFrame(left, text="Recipe (double-click to change grams)",
                             padding=4)
        rec.pack(fill="both", expand=True, pady=(6, 0))
        rtbox, self.rec_tree = scrolled_tree(rec, columns=("g", "gm", "kcal"),
                                             height=10)
        self.rec_tree.heading("#0", text="Ingredient")
        self.rec_tree.heading("g", text="g/day")
        self.rec_tree.heading("gm", text="g/meal")
        self.rec_tree.heading("kcal", text="kcal")
        self.rec_tree.column("#0", width=200, minwidth=120, stretch=True)
        # wide enough for '60 (1.2 eggs)'
        self.rec_tree.column("g", width=100, anchor="e", stretch=False)
        self.rec_tree.column("gm", width=100, anchor="e", stretch=False)
        self.rec_tree.column("kcal", width=60, anchor="e", stretch=False)
        rtbox.pack(fill="both", expand=True)
        self.rec_tree.bind("<Double-Button-1>", lambda e: self.edit_amount())
        r4 = ttk.Frame(rec)
        r4.pack(fill="x", pady=3)
        ttk.Button(rec, text="🩸  Blood results → adapt targets…",
                   command=lambda: BloodDialog(self)).pack(fill="x",
                                                           pady=(4, 0))
        ttk.Button(rec, text="✨  Generate balanced recipes from library…",
                   command=self.open_generator).pack(fill="x", pady=(4, 0))
        ttk.Button(rec, text="⚖  Scale amounts to body weight…",
                   command=self.open_scale).pack(fill="x", pady=(4, 0))
        ttk.Button(rec, text="⚙  Optimise amounts & suggest additions…",
                   command=self.open_optimiser).pack(fill="x", pady=(4, 0))
        ttk.Button(rec, text="📚  Save recipe as a library food…",
                   command=self.save_as_food).pack(fill="x", pady=(4, 0))
        ttk.Button(rec, text="🍲  Batch cooking (several meals)…",
                   command=lambda: BatchWindow(self)).pack(fill="x",
                                                          pady=(4, 0))
        for txt, cmd in [("Change g", self.edit_amount),
                         ("Remove", self.remove_item),
                         ("Clear recipe", self.clear),
                         ("Save recipe", self.save_recipe),
                         ("Load recipe", self.load_recipe),
                         ("Print…", self.print_recipe)]:
            ttk.Button(r4, text=txt, command=cmd).pack(side="left", padx=1)
        self.end_plan_btn = ttk.Button(r4, text="End meal plan",
                                       command=self.end_plan)
        self.end_plan_btn.pack(side="left", padx=1)
        self.end_plan_btn.state(["disabled"])
        r5 = ttk.Frame(rec)
        r5.pack(fill="x", pady=(2, 0))
        self.undo_btn = ttk.Button(r5, text="Undo (Ctrl+Z)",
                                   command=self.undo)
        self.undo_btn.pack(side="left", padx=1)
        self.redo_btn = ttk.Button(r5, text="Redo (Ctrl+Y)",
                                   command=self.redo)
        self.redo_btn.pack(side="left", padx=1)
        self.bind_all("<Control-z>", lambda e: self.undo())
        self.bind_all("<Control-y>", lambda e: self.redo())
        self.bind_all("<Control-Z>", lambda e: self.redo())

        # ---- right: results
        right = ttk.Frame(pw, padding=4)
        pw.add(right, weight=3)
        self.info_lbl = ttk.Label(right, foreground="#1b5e20",
                                  font=("TkDefaultFont", 11, "bold"))
        self.info_lbl.pack(fill="x", pady=(0, 4))
        self.tabs = ttk.Notebook(right)
        self.tabs.pack(fill="both", expand=True)
        comp = ttk.Frame(self.tabs)
        brk = ttk.Frame(self.tabs)
        self.tabs.add(comp, text="Composition")
        self.tabs.add(brk, text="Ingredient breakdown")

        self.brk_cols = tk_brk_cols(self.BRK_COLS)   # changes w/ extended
        bbox, self.brk = scrolled_tree(brk, show="headings")
        self._set_brk_cols(self.brk_cols)
        self.brk.tag_configure("head", background="#eef2f7")
        self.brk.tag_configure("light_r", foreground="#c0392b")
        self.brk.tag_configure("light_a", foreground="#b36b00")
        self.brk.tag_configure("light_g", foreground="#1b7a1b")
        bbox.pack(fill="both", expand=True)
        ttk.Label(brk, foreground="#555", wraplength=1000, justify="left",
                  text="What each ingredient contributes to the recipe. "
                  "'?' = value unknown; '~' (≈) = AAFCO minimum assumed "
                  "(complete food). Traffic light: each nutrient judged on "
                  "the ingredient's density per 1000 kcal against the "
                  "targets - RED = a cause of a problem in this recipe "
                  "(total too high, >= 10 % from this ingredient), amber = rich "
                  "in a nutrient to limit or partly meets a need. Row colour "
                  "= worst light; TOTAL = recipe status.").pack(anchor="w",
                                                               pady=2)
        self._tree_copy(self.brk, self.brk_cols)

        cols = [c for c, _, _ in self.RES_COLS]
        rbox, self.res = scrolled_tree(comp, columns=cols, show="headings",
                                       height=24)
        for c, t, w in self.RES_COLS:
            self.res.heading(c, text=t.replace("\n", " "))
            self.res.column(c, width=w, minwidth=40, stretch=False,
                            anchor="w" if c in ("nutrient", "status", "unit")
                            else "e")
        self.res.tag_configure("ok", foreground="#1b7a1b")
        self.res.tag_configure("warn", foreground="#b36b00")
        self.res.tag_configure("bad", foreground="#c0392b")
        self.res.tag_configure("head", background="#eef2f7")
        rbox.pack(fill="both", expand=True)
        nb = ttk.LabelFrame(right, text="Assessment & notes", padding=4)
        nb.pack(fill="both", expand=False, pady=(6, 0))
        self.notes = tk.Text(nb, height=13, wrap="word", font=(
            "TkDefaultFont", 10))
        self.notes.pack(fill="both", expand=True)
        make_readonly(self.notes)
        text_copy_menu(self.notes)

        # copy from the results table (tab-separated -> pastes into Excel)
        self._tree_copy(self.res, self.RES_COLS, with_notes=True)

    def _set_brk_cols(self, cols):
        self.brk["columns"] = [c for c, _, _ in cols]
        for c, t, w in cols:
            self.brk.heading(c, text=t)
            self.brk.column(c, width=w, minwidth=40, stretch=False,
                            anchor="w" if c in ("ing", "flags") else "e")

    def _tree_copy(self, tree, cols, with_notes=False):
        menu = tk.Menu(tree, tearoff=0)
        menu.add_command(label="Copy selected rows",
                         command=lambda: self.copy_tree(tree, cols, True))
        menu.add_command(label="Copy whole table",
                         command=lambda: self.copy_tree(tree, cols, False))
        if with_notes:
            menu.add_command(label="Copy table + notes",
                             command=lambda: self.copy_table(False, True))

        def popup(e):
            row = tree.identify_row(e.y)
            if row and row not in tree.selection():
                tree.selection_set(row)
            menu.tk_popup(e.x_root, e.y_root)
        tree.bind("<Button-3>", popup)
        tree.bind("<Control-c>", lambda e: self.copy_tree(tree, cols, True))
        tree.bind("<Control-C>", lambda e: self.copy_tree(tree, cols, True))
        tree.bind("<Control-a>", lambda e: tree.selection_set(
            tree.get_children()))

    # ---------------- library actions
    def refresh_list(self):
        q = self.search.get().lower().strip()
        self.lib_list.delete(0, "end")
        self._shown = sorted((n for n in self.db if q in n.lower()),
                             key=lambda n: (self.db[n]["category"] != "food",
                                            n.lower()))
        for n in self._shown:
            cat = self.db[n]["category"]
            self.lib_list.insert("end", ("⚠ TOXIC  " if is_toxic(n) else "")
                                 + (n if cat == "food" else f"{n}  [{cat}]"))

    def selected_lib(self):
        sel = self.lib_list.curselection()
        return self._shown[sel[0]] if sel else None

    def show_note(self, _e=None):
        n = self.selected_lib()
        if n:
            item = self.db[n]
            unk = [LABEL[k] for k in visible_keys(self.ext.get())
                   if item["per100g"][k] is None]
            txt = item.get("note", "")
            warn = toxic_warning(n)
            if warn:
                txt = warn + ("  " + txt if txt else "")
            if unk:
                txt += ("  " if txt else "") + "Unknown: " + ", ".join(unk)
            if item.get("assume_aafco"):
                txt += ("  " if txt else "") + ("Complete food: AAFCO "
                                                "minimums assumed for missing "
                                                "extended nutrients.")
            self.note_lbl.config(text=txt)

    def _store(self, item, old_name=None):
        if old_name and old_name != item["name"]:
            self.db.pop(old_name, None)
            for r in self.recipe:
                if r[0] == old_name:
                    r[0] = item["name"]
        self.db[item["name"]] = normalise(item)
        save_db(self.db)
        self.refresh_list()
        self.refresh_recipe()
        warn = toxic_warning(item["name"])
        if warn:
            messagebox.showwarning("Food check", warn + "\n\n" + (
                "It is saved, but the recipe generator and optimiser will "
                "never use it." if is_toxic(item["name"]) else
                "It is saved and can be used.") + f"\n\nSource: {TOXIC_REF}")

    def new_ing(self):
        d = IngredientDialog(self)
        self.wait_window(d)
        if d.result:
            if d.result["name"] in self.db and not messagebox.askyesno(
                    "Overwrite", f"'{d.result['name']}' exists. Overwrite?"):
                return
            self._store(d.result)

    def edit_ing(self):
        n = self.selected_lib()
        if not n:
            return
        d = IngredientDialog(self, self.db[n])
        self.wait_window(d)
        if d.result:
            self._store(d.result, old_name=n)

    def label_ing(self):
        d = LabelDialog(self)
        self.wait_window(d)
        if d.result:
            self._store(d.result)

    def delete_ing(self):
        n = self.selected_lib()
        if n and messagebox.askyesno("Delete", f"Delete '{n}' from library?"):
            self.db.pop(n)
            self.recipe = [r for r in self.recipe if r[0] != n]
            save_db(self.db)
            self.refresh_list()
            self.refresh_recipe()

    def import_db(self):
        path = filedialog.askopenfilename(filetypes=[
            ("CSV or JSON", "*.csv *.json"), ("All files", "*.*")])
        if not path:
            return
        try:
            items = []
            if path.lower().endswith(".json"):
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
                items = data if isinstance(data, list) else [data]
            else:
                with open(path, newline="", encoding="utf-8-sig") as f:
                    for row in csv.DictReader(f):
                        row = {(k or "").strip().lower(): v
                               for k, v in row.items()}
                        nm = (row.get("name") or "").strip()
                        if not nm or nm.startswith("#"):
                            continue
                        per = {k: (0.0 if (k in OPTIONAL_ZERO and k not in row)
                                   else to_float(row.get(k, "") or ""))
                               for k in KEYS}
                        items.append({"name": row["name"].strip(),
                                      "category": (row.get("category") or
                                                   "imported").strip(),
                                      "note": (row.get("note") or "").strip(),
                                      "per100g": per,
                                      "assume_aafco":
                                          row.get("assume_aafco", ""),
                                      "max_dose": row.get("max_dose", "")})
            new = sum(1 for i in items if i["name"] not in self.db)
            for i in items:
                self.db[str(i["name"]).strip()] = normalise(i)
            save_db(self.db)
            self.refresh_list()
            self.recalc()
            messagebox.showinfo("Import", f"Imported {len(items)} "
                                f"({new} new, {len(items) - new} updated).")
            bad = [n for n, lv, _ in toxic_foods_in(
                str(i["name"]).strip() for i in items) if lv == "toxic"]
            if bad:
                messagebox.showwarning(
                    "Food check", "Toxic for dogs (never used by the "
                    "generator or optimiser): " + ", ".join(bad) +
                    f"\n\nSource: {TOXIC_REF}")
        except (OSError, ValueError, KeyError) as e:
            messagebox.showerror("Import", f"Import failed:\n{e}")

    def export_template(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                            initialfile="ingredients_template.csv")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["name", "category", "note"] + KEYS +
                       ["assume_aafco", "max_dose"])
            w.writerow(["# units per 100 g ->", "", ""] +
                       [UNIT[k] for k in KEYS] + ["1 = complete food",
                                                  "g/day: 7, 0.18/kg or "
                                                  "5:4, 10:8"])
            ex = self.db.get("Lentils, boiled")
            if ex:
                w.writerow([ex["name"] + " (example)", ex["category"], ""] +
                           ["" if ex["per100g"][k] is None else
                            ex["per100g"][k] for k in KEYS] + [""])
        messagebox.showinfo("Template", "Template saved. Delete the units "
                            "row and example before importing (rows whose "
                            "name starts with '#' are skipped anyway).")

    def export_db(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                            initialfile="ingredient_library.csv")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["name", "category", "note"] + KEYS +
                       ["assume_aafco", "max_dose"])
            for n in sorted(self.db, key=str.lower):
                it = self.db[n]
                w.writerow([n, it["category"], it.get("note", "")] +
                           ["" if it["per100g"][k] is None else
                            it["per100g"][k] for k in KEYS] +
                           [1 if it.get("assume_aafco") else "",
                            it.get("max_dose", "")])

    # ---------------- recipe actions
    def add_to_recipe(self):
        n = self.selected_lib()
        if not n:
            return
        try:
            g = float(self.amount.get().replace(",", "."))
        except ValueError:
            messagebox.showerror("Amount", "Enter grams as a number.")
            return
        warn = toxic_warning(n)
        if warn and is_toxic(n) and not messagebox.askyesno(
                "Toxic for dogs", warn + "\n\nAdd it to the recipe anyway?",
                icon="warning"):
            return
        if self.plan:                     # add to a meal of the plan
            nm = len(self.plan["meals"])
            if self.db[n]["category"] == "supplement":
                tag = "serving"
            else:
                letters = "ABC"[:nm]
                a = simpledialog.askstring(
                    "Meal plan", f"Add {n} to which meal? "
                    f"({', '.join(letters)}; S = at serving)",
                    initialvalue="A", parent=self)
                if not a:
                    return
                a = a.strip().upper()[:1]
                tag = "serving" if a == "S" else (
                    letters.index(a) if a in letters else None)
                if tag is None:
                    return
            items = plan_items(self.plan) + [(tag, n, g)]
            self._set_plan(plan_from_items(items, self.plan["shares"]))
            self.refresh_recipe()
            return
        for r in self.recipe:
            if r[0] == n:
                r[1] += g
                break
        else:
            self.recipe.append([n, g])
        self.refresh_recipe()

    def save_as_food(self):
        if not self.recipe:
            messagebox.showinfo("Save", "The recipe is empty.")
            return
        SaveFoodDialog(self)

    def print_recipe(self):
        """Write the printable page to a temporary file and open it in the
        web browser (print from there)."""
        if not self.recipe:
            messagebox.showinfo("Print", "The recipe is empty.")
            return
        import tempfile
        import webbrowser
        try:
            bw = float(self.bw.get())
        except ValueError:
            bw = None
        try:
            factor = float(self.factor.get())
        except ValueError:
            factor = None
        html_ = recipe_print_html(self.recipe, self.db,
                                  self.current_mer(), self.stage.get(),
                                  self.score_context(), self.meals_n(),
                                  self.recipe_note, bw, factor,
                                  plan=self.plan,
                                  batch=getattr(self, "batch_n", 1))
        fd, path = tempfile.mkstemp(suffix=".html", prefix="recipe_print_")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(html_)
        import pathlib
        webbrowser.open(pathlib.Path(path).resolve().as_uri())

    def meals_n(self):
        try:
            return max(1, int(float(self.meals.get())))
        except (ValueError, AttributeError, tk.TclError):
            return 1

    def record_history(self):
        h, p = self.hist, self.hist_pos
        cur = [list(r) for r in self.recipe]
        if p >= 0 and h[p]["recipe"] == cur and h[p].get("plan") == self.plan:
            return
        if not h and cur:                # start point: the empty recipe
            h.append({"recipe": [], "note": "", "applied": None,
                      "plan": None})
            p = 0
        del h[p + 1:]
        h.append({"recipe": cur, "note": self.recipe_note,
                  "applied": self.applied_recipe, "plan": self.plan})
        if len(h) > 50:
            del h[0]
        self.hist_pos = len(h) - 1

    def _restore(self, pos):
        snap = self.hist[pos]
        self.hist_pos = pos
        self.recipe = [list(r) for r in snap["recipe"]]
        self.plan = snap.get("plan")
        self.recipe_note = snap["note"]
        self.applied_recipe = snap["applied"]
        self.refresh_recipe()

    def undo(self):
        if isinstance(self.focus_get(), (tk.Entry, ttk.Entry, tk.Text)):
            return                  # let text fields keep their own undo
        if self.hist_pos > 0:
            self._restore(self.hist_pos - 1)

    def redo(self):
        if isinstance(self.focus_get(), (tk.Entry, ttk.Entry, tk.Text)):
            return
        if self.hist_pos < len(self.hist) - 1:
            self._restore(self.hist_pos + 1)

    def _update_undo_buttons(self):
        if hasattr(self, "undo_btn"):
            self.undo_btn.state(["!disabled"] if self.hist_pos > 0
                                else ["disabled"])
            self.redo_btn.state(["!disabled"]
                                if self.hist_pos < len(self.hist) - 1
                                else ["disabled"])

    def _sync_plan(self):
        """Keep an active meal plan in step with the day recipe: amounts
        changed elsewhere (e.g. scaling) rescale the meals; a different set
        of foods (load, clear, generated recipe…) ends the plan."""
        if not self.plan:
            return
        day = meal_plan_day(self.plan)
        cur = [(n, g) for n, g in self.recipe]
        if [(n, round(g, 1)) for n, g in day] == \
                [(n, round(g, 1)) for n, g in cur]:
            return
        if sorted(n for n, _ in day) == sorted(n for n, _ in cur):
            self.plan = plan_rescale(self.plan, day, cur)
        else:
            self.plan = None

    def _set_plan(self, plan):
        self.plan = plan
        self.recipe = [[n, g] for n, g in meal_plan_day(plan)] if plan \
            else self.recipe

    def end_plan(self):
        self.plan = None
        self.refresh_recipe()

    def refresh_recipe(self):
        self._sync_plan()
        self.record_history()
        self._update_undo_buttons()
        if hasattr(self, "end_plan_btn"):
            self.end_plan_btn.state(["!disabled"] if self.plan
                                    else ["disabled"])
        self.rec_tree.delete(*self.rec_tree.get_children())
        if self.plan:
            items = plan_items(self.plan)
            tags = plan_tags(self.plan)
            for t in tags:
                its = [(k, n, g) for k, (tt, n, g) in enumerate(items)
                       if tt == t]
                kc = sum(g * (self.db[n]["per100g"]["kcal"] or 0) / 100
                         for _, n, g in its)
                pp = sum(g * (self.db[n]["per100g"]["p"] or 0) / 100
                         for _, n, g in its)
                head = self.rec_tree.insert(
                    "", "end", iid=f"h:{t}", open=True,
                    text=f"{plan_tag_label(t)} – {pp:.0f} mg P",
                    values=(f"{sum(g for _, _, g in its):.0f}", "",
                            f"{kc:.0f}"))
                for k, n, g in its:
                    kc1 = self.db[n]["per100g"]["kcal"]
                    self.rec_tree.insert(head, "end", iid=f"p:{k}", text=n,
                                         values=(f"{g:g}{units_note(n, g)}", "",
                                                 "?" if kc1 is None else
                                                 f"{kc1 * g / 100:.0f}"))
        else:
            for i, (n, g) in enumerate(self.recipe):
                kc = self.db[n]["per100g"]["kcal"] if n in self.db else None
                gm = g / self.meals_n()
                self.rec_tree.insert("", "end", iid=str(i), text=n,
                                     values=(f"{g:g}{units_note(n, g)}",
                                             f"{gm:.1f}{units_note(n, gm)}",
                                             "?" if kc is None
                                             else f"{kc * g / 100:.0f}"))
        self.recalc()

    def _sel_recipe(self):
        sel = self.rec_tree.selection()
        if not sel or ":" in sel[0]:
            return None
        return int(sel[0])

    def _sel_plan_item(self):
        sel = self.rec_tree.selection()
        if self.plan and sel and sel[0].startswith("p:"):
            return int(sel[0][2:])
        return None

    def edit_amount(self):
        k = self._sel_plan_item()
        if k is not None:
            items = plan_items(self.plan)
            t, n, g0 = items[k]
            g = simpledialog.askfloat("Amount", f"Grams of {n} "
                                      f"({plan_tag_label(t)}):",
                                      initialvalue=round(g0, 1),
                                      minvalue=0, parent=self)
            if g is not None:
                items[k] = (t, n, g)
                self._set_plan(plan_from_items(items, self.plan["shares"]))
                self.refresh_recipe()
            return
        i = self._sel_recipe()
        if i is None:
            return
        g = simpledialog.askfloat("Amount", f"Grams of {self.recipe[i][0]}:",
                                  initialvalue=self.recipe[i][1],
                                  minvalue=0, parent=self)
        if g is not None:
            self.recipe[i][1] = g
            self.refresh_recipe()

    def remove_item(self):
        k = self._sel_plan_item()
        if k is not None:
            items = plan_items(self.plan)
            items.pop(k)
            self._set_plan(plan_from_items(items, self.plan["shares"]))
            self.refresh_recipe()
            return
        i = self._sel_recipe()
        if i is not None:
            self.recipe.pop(i)
            self.refresh_recipe()

    def clear(self):
        """Clear the recipe (and any meal plan); Undo restores it."""
        self.recipe = []
        self.plan = None
        self.recipe_note = ""
        self.applied_recipe = None
        self.refresh_recipe()

    def save_recipe(self):
        path = filedialog.asksaveasfilename(defaultextension=".json",
                                            initialfile="recipe.json")
        if path:
            d = {"items": self.recipe, "bw": self.bw.get(),
                 "age": self.age.get(), "activity": self.activity.get(),
                 "max_g": self.max_g.get(), "meals": self.meals_n(),
                 "factor": self.factor.get(), "stage": self.stage.get(),
                 "note": self.recipe_note}
            if self.score_ctx:
                d["optimiser"] = self.score_ctx
            if self.plan:
                d["plan"] = plan_to_json(self.plan)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(d, f, indent=1, ensure_ascii=False)
            if self.recipe == self.applied_recipe or not self.recipe_note:
                base = (self.recipe_note or "Recipe").split(" – saved as")[0]
                self.recipe_note = base + f" – saved as {os.path.basename(path)}"
                self.applied_recipe = [list(r) for r in self.recipe]
            self.recalc()

    def load_recipe(self):
        path = filedialog.askopenfilename(filetypes=[("JSON", "*.json")])
        if not path:
            return
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        items = [(current_name(n), g) for n, g in d.get("items", [])]
        missing = [n for n, _ in items if n not in self.db]
        self.recipe = [[n, float(g)] for n, g in items if n in self.db]
        self.plan = None
        pl = plan_from_json(d["plan"], self.db) if d.get("plan") else None
        if pl:
            self._set_plan(pl)
        self.bw.set(d.get("bw", self.bw.get()))
        self.age.set(str(d.get("age", self.age.get()) or ""))
        if d.get("activity") in ACTIVITY:
            self.activity.set(d["activity"])
        self.max_g.set(d.get("max_g", self.max_g.get()) or "")
        self.meals.set(str(d.get("meals", self.meals.get())))
        self.factor.set(d.get("factor", self.factor.get()))
        if d.get("stage") in STAGES:
            self.stage.set(d["stage"])
        self.score_ctx = d.get("optimiser")
        self.recipe_note = f"Loaded {os.path.basename(path)}" + (
            f" – {d['note']}" if d.get("note") else "")
        self.applied_recipe = [list(r) for r in self.recipe]
        self.refresh_recipe()
        if missing:
            messagebox.showwarning("Recipe", "Not in library (skipped):\n" +
                                   "\n".join(missing))

    @staticmethod
    def tree_lines(tree, cols, selected=False):
        rows = tree.selection() if selected else ()
        rows = rows or tree.get_children()
        lines = ["\t".join(t for _, t, _ in cols)]
        for iid in rows:
            lines.append("\t".join(str(v) for v in tree.item(iid, "values")))
        return lines

    def copy_tree(self, tree, cols, selected=True):
        to_clipboard(self, "\n".join(self.tree_lines(tree, cols, selected)))

    def copy_table(self, selected=True, notes=False):
        lines = [self.recipe_note] if self.recipe_note else []
        lines += ["Recipe (g/day)"] + [f"{n}\t{g:g}" for n, g in self.recipe]
        lines += [""] + self.tree_lines(self.res, self.RES_COLS, selected)
        lines += [""] + self.tree_lines(self.brk, self.brk_cols)
        if notes:
            lines += ["", self.notes.get("1.0", "end-1c")]
        to_clipboard(self, "\n".join(lines))

    def score_context(self):
        """Scoring settings: last optimiser run / blood adaptation if for the
        same stage, else defaults."""
        return build_score_context(self.score_ctx, self.stage.get(),
                                   self.current_mer(), self.current_bw(),
                                   self.ext.get(), self.current_max_g())

    def current_max_g(self):
        """Daily food limit in g, or None (blank / invalid = no limit)."""
        try:
            v = to_float(self.max_g.get())
        except ValueError:
            return None
        return v if v and v > 0 else None

    def dog_state(self):
        """My Dog as stored in renal_prefs.json (same shape as the web
        app's, so both apps share it)."""
        def num(v, lo=0.0):
            try:
                x = float(str(v).replace(",", "."))
                return x if x >= lo else None
            except ValueError:
                return None
        dog = {"bw": num(self.bw.get()), "age": num(self.age.get()) or 0.0,
               "activity": self.activity.get(),
               "factor": num(self.factor.get()),
               "max_g": num(self.max_g.get()) or 0.0,
               "meals": self.meals_n(), "stage": self.stage.get(),
               "ext": bool(self.ext.get())}
        bl = {"date": "", "weight_trend": "stable"}
        bl.update({k: None for k, *_ in BLOOD_FIELDS})
        bl.update(self.bloods or {})
        return {"dog": dog, "bloods": bl, "score_ctx": self.score_ctx}

    def remember_dog(self):
        """Save My Dog and the blood results shortly after a change."""
        if self._dog_job:
            try:
                self.after_cancel(self._dog_job)
            except tk.TclError:
                pass
        self._dog_job = self.after(800, self._save_dog)
        self.show_bloods()

    def _save_dog(self):
        self._dog_job = None
        try:
            cur = json.dumps(self.dog_state(), sort_keys=True,
                             ensure_ascii=False, default=list)
        except (TypeError, ValueError, tk.TclError):
            return
        if cur == self._dog_saved:
            return
        p = load_prefs()
        p[DOG_PREF] = json.loads(cur)
        if save_prefs(p) is not False:
            self._dog_saved = cur

    def _load_dog(self):
        """Restore My Dog, blood results and adapted targets from the last
        session (desktop or web app on this computer)."""
        d = load_prefs().get(DOG_PREF)
        if isinstance(d, dict):
            dog = d.get("dog") or {}

            def put(var, v, blank0=False):
                try:
                    x = float(v)
                except (TypeError, ValueError):
                    return
                if x > 0:
                    var.set(f"{x:g}")
                elif blank0 and x == 0:
                    var.set("")
            put(self.bw, dog.get("bw"))
            put(self.factor, dog.get("factor"))
            put(self.age, dog.get("age"), True)
            put(self.max_g, dog.get("max_g"), True)
            try:
                self.meals.set(str(max(1, min(6, int(dog["meals"])))))
            except (KeyError, TypeError, ValueError):
                pass
            if dog.get("activity") in ACTIVITY:
                self.activity.set(dog["activity"])
            if dog.get("stage") in STAGES:
                self.stage.set(dog["stage"])
            if "ext" in dog:
                self.ext.set(bool(dog["ext"]))
            bl = d.get("bloods") or {}
            if isinstance(bl, dict) and any(
                    isinstance(bl.get(k), (int, float))
                    for k, *_ in BLOOD_FIELDS):
                self.bloods = dict(bl)
            sc = d.get("score_ctx")
            self.score_ctx = sc if isinstance(sc, dict) else None
        self.bloods = current_bloods(self.bloods, load_blood_history())
        if self._dog_job:
            self.after_cancel(self._dog_job)
            self._dog_job = None
        self._dog_saved = json.dumps(self.dog_state(), sort_keys=True,
                                     ensure_ascii=False, default=list)
        self.show_bloods()

    def show_bloods(self):
        if hasattr(self, "blood_line"):
            self.blood_line.config(text=blood_summary(
                self.bloods, self.score_ctx) or "none entered")

    def _dog_changed(self):
        """Weight or MER factor changed: the energy target follows the new
        need (drop a target kept from an applied optimised recipe)."""
        sc = getattr(self, "score_ctx", None)
        if sc and "kcal_override" in sc:
            self.score_ctx = {k: v for k, v in sc.items()
                              if k != "kcal_override"}
        self.recalc()

    def suggest_factor(self):
        try:
            age = float(self.age.get().replace(",", "."))
        except ValueError:
            age = None
        sug = suggest_mer_factor(age, self.current_bw(), self.activity.get())
        if not sug:
            messagebox.showinfo("MER factor", "Enter the age in years (1 or "
                                "more) to get a suggestion.", parent=self)
            return
        f, txt = sug
        if messagebox.askyesno("MER factor", txt + f"\n\nCurrent factor: "
                               f"{self.factor.get()}. Use {f:g}?",
                               parent=self):
            self.factor.set(f"{f:g}")

    def current_bw(self):
        try:
            return float(self.bw.get().replace(",", "."))
        except ValueError:
            return None

    def current_mer(self):
        try:
            return mer(float(self.bw.get().replace(",", ".")),
                       float(self.factor.get().replace(",", ".")))
        except ValueError:
            return 0.0

    def apply_recipe(self, names, g, score, label, ctx, parent, plan=None):
        if plan is not None:
            self._set_plan(plan)
        else:
            self.plan = None
            self.recipe = [[n, float(a)] for n, a in zip(names, g)
                           if a >= 0.1]
        self.score_ctx = store_score_context(self.score_ctx, ctx,
                                             self.stage.get(),
                                             self.current_mer())
        self.recipe_note = (f"{label} – score {score:.3f} "
                            f"({ctx['kcal_target']:.0f} kcal/day, "
                            f"{self.stage.get()})")
        self.applied_recipe = [list(r) for r in self.recipe]
        self.refresh_recipe()
        self.lift()
        if messagebox.askyesno("Recipe applied", "The recipe is now on the "
                               "main screen (see 'Ingredient breakdown' for "
                               "each component).\n\nSave it now?",
                               parent=parent):
            self.save_recipe()

    def open_generator(self):
        if self.current_mer() <= 0:
            messagebox.showerror("Generate", "Enter body weight and MER "
                                 "factor first.")
            return
        GeneratorDialog(self)

    def open_scale(self):
        if not self.recipe:
            messagebox.showinfo("Scale", "Add ingredients to the recipe "
                                "first.")
            return
        if self.current_mer() <= 0:
            messagebox.showerror("Scale", "Enter body weight and MER factor.")
            return
        ScaleDialog(self)

    def open_optimiser(self):
        if not self.recipe:
            messagebox.showinfo("Optimise", "Add the ingredients you want "
                                "to use to the recipe first.")
            return
        OptimiseDialog(self)

    # ---------------- calculation & display
    def recalc(self):
        if not hasattr(self, "res"):
            return
        if self._dog_saved is not None:
            self.remember_dog()
        self.res.delete(*self.res.get_children())
        self.brk.delete(*self.brk.get_children())
        self.notes.delete("1.0", "end")
        note = self.recipe_note
        if note and self.recipe != self.applied_recipe:
            note += "   (edited since)"
        self.info_lbl.config(text=note)
        a = analyse_recipe(self.recipe, self.db, self.current_mer(),
                           self.stage.get(), self.score_context(),
                           self.meals_n())
        for name, unit, val, status in a["summary"]:
            self.res.insert("", "end", values=(name, unit, val, "", "", "",
                                               "", "", "", "", status),
                            tags=("head",))
        for values, tag in a["rows"]:
            self.res.insert("", "end", tags=(tag,) if tag else (),
                            values=values)
        if tk_brk_cols(a["breakdown_cols"]) != self.brk_cols:
            self.brk_cols[:] = tk_brk_cols(a["breakdown_cols"])  # same list
            self._set_brk_cols(self.brk_cols)
        if a["mass"] > 0:
            lights = a.get("breakdown_lights") or []
            for i, row in enumerate(a["breakdown"]):
                last = i == len(a["breakdown"]) - 1
                worst, txt = (light_summary(lights[i], a["breakdown_cols"])
                              if i < len(lights) else (None, ""))
                tags = (("head",) if last else ()) + \
                    ((f"light_{worst}",) if worst else ())
                self.brk.insert("", "end", values=(row[0], txt) +
                                tuple(row[1:]), tags=tags)
        head = assessment_head(a)
        self.notes.insert("end", ("\n".join(head) + "\n\n" if head
                                  else "") + a["notes"])

    def assess(self, t, miss, mass, kcal, need, capr, acid, k1000,
               renal_mode, stage_note, fat_frac):
        return assess_recipe(self.stage.get(), self.recipe, self.db, t, miss,
                             mass, kcal, need, capr, acid, k1000, renal_mode,
                             stage_note, fat_frac)

    def export_results(self):
        path = filedialog.asksaveasfilename(defaultextension=".csv",
                                            initialfile="diet_results.csv")
        if not path:
            return
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if self.recipe_note:
                w.writerow([self.recipe_note])
            w.writerow(["Recipe", "g/day"])
            for n, g in self.recipe:
                w.writerow([n, g])
            w.writerow([])
            w.writerow([t for _, t, _ in self.brk_cols])
            for iid in self.brk.get_children():
                w.writerow(self.brk.item(iid, "values"))
            w.writerow([])
            w.writerow([t.replace("\n", " ") for _, t, _ in self.RES_COLS])
            for iid in self.res.get_children():
                w.writerow(self.res.item(iid, "values"))
            w.writerow([])
            for line in self.notes.get("1.0", "end").splitlines():
                w.writerow([line])


if __name__ == "__main__":
    App().mainloop()
