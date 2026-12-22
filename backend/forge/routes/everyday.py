"""Everyday objects (forge/everyday.py): setting one of a made part's own sizes from the Sizes panel, and telling the box that
asks for a machine that what was typed is one part FORGE's own rules make at once."""
from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field, StrictFloat

from .. import ai, everyday
from .common import _validate_spec

router = APIRouter()


class ResizeRequest(BaseModel):
    spec: dict[str, Any]
    sizes: dict[str, StrictFloat] = Field(min_length=1, max_length=16)


GROUPS = (
    ("Desk and phone", "phone_stand headphone_stand desk_hook pen_holder cable_holder bookend bookmark card_holder tool_stand battery_holder ruler"),
    ("Home", "wall_hook adhesive_hook key_rack knob drawer_handle door_stop furniture_foot leg_cap hose_adapter photo_frame wall_shelf storage_bin tray cord_winder roll_holder remote_holder comb button bridge"),
    ("Kitchen and table", "mug cup bowl coaster cup_holder dinner_plate table_fork spoon measuring_scoop cookie_cutter funnel napkin_holder soap_dish tea_light_holder egg_cup goblet chopstick toothpick_holder jar_lid cake_topper rolling_pin drinking_straw"),
    ("More for home and desk", "paperweight fridge_magnet book_stand watch_stand money_clip belt_buckle hole_plug open_bin candlestick birdhouse glasses_frame paper_towel_holder lampshade jewelry_box curtain_hook"),
    ("Useful around the house", "controller_stand chopstick_rest spoon_rest cable_clip curtain_ring napkin_ring ice_cube_tray shower_caddy egg_tray dice_tray brush_rest page_holder clock_face"),
    ("More useful things", "glasses_holder console_stand earbud_holder flashlight_holder coin_holder sd_card_holder ramp_wedge star_stencil plant_stand soap_mold ice_scraper shoe_horn back_scratcher bubble_wand sand_mold bottle_cap paper_clip luggage_tag"),
    ("Clips, mounts and accessories", "chip_clip tube_squeezer guitar_hanger hat_stand router_mount carabiner_clip bottle_opener cat_toy"),
    ("Plants", "plant_pot saucer flower_vase garden_marker"),
    ("Simple shapes", "crescent_moon crescent_moon_charm lightning_bolt lightning_bolt_charm arrow arrow_charm cross cross_charm flower flower_charm fish fish_charm cat_face cat_face_charm dog_bone dog_bone_charm peace_symbol peace_symbol_charm puzzle_piece puzzle_piece_charm butterfly butterfly_charm bow_tie bow_tie_charm ankh ankh_charm cloud cloud_charm sun sun_charm smiley smiley_charm rainbow rainbow_charm paw_print paw_print_charm clover clover_charm anchor anchor_charm music_note music_note_charm pumpkin pumpkin_charm gingerbread_man gingerbread_man_charm candy_cane candy_cane_charm tooth tooth_charm mustache mustache_charm guitar guitar_charm mask mask_charm"),
    ("Toys and models", "maze helicopter skateboard church taco cheese_wedge spider crab octopus snail t_rex sushi ufo saturn ladybug teapot candle cupcake cake duck bunny bear dog pig owl penguin turtle elephant giraffe donut apple ice_cream burger cactus tree toy_car truck boat train_engine plane tower sports_ball puck dumbbell dinosaur robot_figure toy_table toy_chair shield top_hat belt_ball domino tower_block frog horse unicorn lion monkey chicken whale shark snake bee school_bus gift_box bell witch_hat pizza_slice hot_dog banana flag skull"),
    ("Words on a part", "sign name_tag key_tag"),
    ("Gifts and ornaments", "heart heart_charm star star_charm snowflake snowflake_charm bauble christmas_tree snowman egg ghost ring pendant bracelet ring_holder trophy medal coin"),
    ("Games and models", "die dreidel fidget_spinner spinning_top guitar_pick chess_pawn chess_rook chess_bishop chess_queen chess_king checker game_board yoyo flying_disc golf_tee toy_bat wand rocket house castle crown mushroom"),
    ("Flat outlines", "leaf leaf_charm gem gem_charm kite kite_charm boomerang boomerang_charm hand hand_charm eye eye_charm mountain mountain_charm wave wave_charm palm_tree palm_tree_charm motorcycle motorcycle_charm"),
    ("Figures and little models", "dragon bird monster person knight ninja reindeer santa garden_gnome pirate_ship submarine planet chair table bed couch piano drum trumpet hat shoe toilet volcano lighthouse treasure_chest pineapple avocado atom dna_helix poop_swirl"),
    ("Outlines, signs and more useful things", "bike foot foot_charm thumbs_up thumbs_up_charm hammer hammer_charm question_mark exclamation_mark earring menorah trivet spatula bird_feeder"),
    ("Asked for by name", "rose ornament pencil watering_can lamp_shade clock mirror_frame wallet"),
    ("Plain shapes", "cube ball cone pyramid hexagon"),
)


@router.get("/api/everyday")
def listed():
    """Every everyday object FORGE makes from its own rules, by group, each with a request that builds it at its usual sizes."""
    def row(i: str) -> dict:
        r = everyday.RECIPES[i]
        return {"id": i, "label": r.name, "prompt": r.example}
    return {"count": len(everyday.RECIPES), "groups": [{"label": g, "items": [row(i) for i in ids.split()]} for g, ids in GROUPS]}


@router.post("/api/everyday/resize")
def resize(req: ResizeRequest):
    """The spec with those sizes set, rebuilt by the part's recipe, and what followed the change. 422 with the reasons
    when a value is out of range or the recipe refuses it. Nothing is saved: the page commits the spec as any edit."""
    spec, notes = everyday.resize(_validate_spec(req.spec), req.sizes)
    return {"spec": _validate_spec(spec), "notes": notes, "recipe": everyday.panel(spec)}


class OfferRequest(BaseModel):
    text: str = Field(max_length=600)


# Words of a machine of several parts. With one of them in a request it is the model's to design, whatever else it names.
MACHINE = re.compile(r"\b(?:nema|motors?|motori[sz]ed|steppers?|servos?|gear(?:ed|box|boxes|s| train| pair| reduction)|reduction|pinions?|axles?|shafts?|bearings?|wheels|wheeled|"
                     r"gripp?ers?|claws?|conveyors?|robot (?:base|arm|car)|robots? (?:that|which|with)|decks?|plates|shelves|levels?|tiers?|storeys?|stor(?:y|ies)|standoffs?|spacers?|posts?|"
                     r"drives?|driven|turns?|turning|spins?|spinning|rotat\w+|moves?|moving|lifts?|lifting|winch\w*|powered|electric|automatic|machines?|mechanisms?|assembl\w+)\b", re.I)


# The rules' size reader looks at all of the text again for every number, in the API's own process. 600 characters of fractions took
# it a second (2026-12-20), and one part never has this many sizes.
MOST_NUMBERS = 40


def offer(text: str) -> dict | None:
    """The one part a request names, when FORGE's own rules make it from these words as they are; None for everything else."""
    if MACHINE.search(text) or sum(1 for _ in re.finditer(r"\d+|[\u00bc-\u00be\u2150-\u215f]", text)) > MOST_NUMBERS:
        return None
    got = ai.RuleInterpreter().interpret(text, None)
    if got.action.action != "create" or got.errors or not got.spec:
        return None
    named = everyday.find(text.lower())
    if named:
        return {"label": named[0].name}
    # a block or a plate "with a cover" or "on four legs" is two things: the part alone would leave one out unsaid
    if got.spec["template"] == "custom" or re.search(r"\b(?:legs?|feet|cover|on top|below|above|under)\b", text, re.I):
        return None
    return {"label": re.sub(r"\s*\(.*\)$", "", got.action.name)}


@router.post("/api/everyday/offer")
def offered(req: OfferRequest):
    """Whether one part, made at once without any model, is what was asked for."""
    return {"part": offer(req.text.strip()) if req.text.strip() else None}
