package com.bridgeforge.probe;

import com.fs.starfarer.api.Global;
import com.fs.starfarer.api.combat.ShipAPI;
import com.fs.starfarer.api.loading.HullModSpecAPI;

/**
 * Asks every hull mod of the mods under test for its description parameters at each hull size, the code a refit tooltip runs
 * (RogueSynth's tooltip threw NoSuchMethodError only when shown). A full tooltip needs the UI.
 *
 * RC8-110: the game calls getDescriptionParam(int, HullSize, ShipAPI) with no ship, for the indexes 0 to 9. Until 0.3.20 the probe
 * called the two-argument form for 0 to 3, so a hull mod that has only the other was never run, and in a group run it compared
 * the source mod with the group's name, so it asked nothing at all (388 of 391 logged runs say checked=0, 2026-12-29).
 */
final class HullModDescriptionProbe {

    static final String STAGE = "hullmods";
    private static final int PARAMS = 10;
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
