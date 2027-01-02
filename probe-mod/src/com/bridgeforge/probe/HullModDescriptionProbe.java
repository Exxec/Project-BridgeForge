package com.bridgeforge.probe;

import com.fs.starfarer.api.Global;
import com.fs.starfarer.api.combat.HullModEffect;
import com.fs.starfarer.api.combat.ShipAPI;
import com.fs.starfarer.api.loading.HullModSpecAPI;
import com.fs.starfarer.api.ui.TooltipMakerAPI;

/**
 * Asks every hull mod of the mods under test for its description parameters at each hull size, the code a refit tooltip runs
 * (RogueSynth's tooltip threw NoSuchMethodError only when shown).
 * Since 0.3.21 it also fills the hull mod's Codex page, which the game does without a ship (RC8-110): on 2027-01-02 the page of more than 80 hull
 * mods in 25 archived mods was an error line, because their own sections used the ship unchecked.
 *
 * RC8-110: the game calls getDescriptionParam(int, HullSize, ShipAPI) with no ship, for the indexes 0 to 9. Until 0.3.20 the probe
 * called the two-argument form for 0 to 3, so a hull mod that has only the other was never run, and in a group run it compared
 * the source mod with the group's name, so it asked nothing at all (388 of 391 logged runs say checked=0, 2026-12-29).
 */
final class HullModDescriptionProbe {

    static final String STAGE = "hullmods";
    private static final int PARAMS = 10;
    private static final float PAGE_WIDTH = 600f;
    private static final float PAGE_HEIGHT = 800f;
    private static final ShipAPI.HullSize[] SIZES = {ShipAPI.HullSize.FRIGATE, ShipAPI.HullSize.DESTROYER, ShipAPI.HullSize.CRUISER,
            ShipAPI.HullSize.CAPITAL_SHIP};

    private HullModDescriptionProbe() {
    }

    static void run() {
        // Hull mods of a `probe-group` run were never asked before 0.3.20. With several mods a new fault is a warning until a live run
        // has shown that the check itself is right for them; alone in the run, a mod's own is a failure.
        String bad = ProbeExercised.isGroup() ? ProbeLog.STATUS_WARN : ProbeLog.STATUS_FAIL;
        int checked = 0;
        int failed = 0;
        for (HullModSpecAPI spec : Global.getSettings().getAllHullModSpecs()) {
            if (spec.getSourceMod() == null || !ProbeExercised.isProbed(spec.getSourceMod().getId())) {
                continue;
            }
            checked++;
            ProbeExercised.asked(STAGE, spec.getId());
            try {
                if (spec.getEffect() != null) {
                    for (ShipAPI.HullSize size : SIZES) {
                        for (int i = 0; i < PARAMS; i++) {
                            spec.getEffect().getDescriptionParam(i, size, null);
                        }
                    }
                    String fault = codexPage(spec);
                    if (fault != null) {
                        failed++;
                        ProbeLog.emit("hullmod-descriptions", bad, spec.getId(), "mod=" + spec.getSourceMod().getId() + " its Codex page is an error line: " + fault);
                        continue;
                    }
                    ProbeExercised.answered(STAGE, spec.getId());
                    checkText(spec);
                }
            } catch (Throwable t) {
                failed++;
                ProbeLog.emit("hullmod-descriptions", bad, spec.getId(), "mod=" + spec.getSourceMod().getId() + " "
                        + t.getClass().getName() + ": " + t.getMessage());
            }
        }
        ProbeLog.emit("hullmod-descriptions", failed == 0 ? ProbeLog.STATUS_OK : bad, "all-hullmods",
                "checked=" + checked + " failed=" + failed);
    }

    /** The calls of CodexDetailPanel (RC10) for one hull mod, in its order, on a panel nobody sees; null when none throws. */
    private static String codexPage(HullModSpecAPI spec) {
        if (spec.isHiddenEverywhere() || spec.hasTag("hide_in_codex")) {
            return null;
        }
        HullModEffect effect = spec.getEffect();
        ShipAPI.HullSize size = ShipAPI.HullSize.CAPITAL_SHIP;
        TooltipMakerAPI text = Global.getSettings().createCustom(PAGE_WIDTH, PAGE_HEIGHT, null).createUIElement(PAGE_WIDTH, PAGE_HEIGHT, false);
        String step = "shouldAddDescriptionToTooltip";
        try {
            effect.shouldAddDescriptionToTooltip(size, null, false);
            step = "addPostDescriptionSection";
            effect.addPostDescriptionSection(text, size, null, PAGE_WIDTH, false);
            step = "hasSModEffectSection";
            if (effect.hasSModEffectSection(size, null, false)) {
                step = "addSModSection";
                effect.addSModSection(text, size, null, PAGE_WIDTH, false, false);
            }
            step = "addRequiredItemSection";
            effect.addRequiredItemSection(text, null, null, null, PAGE_WIDTH, false);
            return null;
        } catch (Throwable t) {
            return step + " without a ship threw " + t.getClass().getName() + ": " + t.getMessage();
        }
    }

    /**
     * HullModSpecAPI.getDescription also puts the parameters into the text with String.format, which refuses a stray '%'. Always a
     * warning: a hull mod that draws its own tooltip may never show that text.
     */
    private static void checkText(HullModSpecAPI spec) {
        for (ShipAPI.HullSize size : SIZES) {
            try {
                spec.getDescription(size);
            } catch (Throwable t) {
                ProbeLog.emit("hullmod-descriptions", ProbeLog.STATUS_WARN, spec.getId(), "mod=" + spec.getSourceMod().getId()
                        + " its description cannot be formatted (" + t.getClass().getName() + ": " + t.getMessage() + ")");
                return;
            }
        }
    }
}
