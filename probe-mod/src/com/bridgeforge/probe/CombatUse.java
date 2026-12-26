package com.bridgeforge.probe;

import com.fs.starfarer.api.combat.CombatEngineAPI;
import com.fs.starfarer.api.combat.ShipAPI;
import com.fs.starfarer.api.combat.ShipSystemAPI;
import com.fs.starfarer.api.combat.WeaponAPI;

import java.util.HashMap;
import java.util.Map;
import java.util.TreeMap;
import java.util.TreeSet;

/**
 * Probe 0.3.14 (ROADMAP-3 93.10): which ship systems were switched on in the battle and which weapons fired. FSF ExtendPack's retest
 * passed and was read as proof of its crash fix; its ships had fought, and nothing in the log said whether the fixed system had run. The
 * crash came as the system ended, so a use that ran to its end is counted apart from one that was only started.
 *
 * A system's first start and first end are logged at once: a crash in the middle of the battle then still shows which had run. Totals follow
 * when the battle ends, with a closing {@code combat-use} line, so "not used" can be told from "this probe did not look".
 *
 * An instant system (a flare launcher: no charge up, active or down time) goes through all of that inside one frame, so it is known by its
 * cooldown starting, or by its ammunition falling, without it ever being seen on (review of 0.3.14: RC10USE-20261225-G8 logged the weapon
 * flarelauncher1 fired and no flarelauncher system). One with neither, a drone launcher, is still missed: fix-coverage says so.
 *
 * Fighters count too. ShipAPI.getSystem(), getPhaseCloak() and getAllWeapons(), ShipSystemAPI.getState() and WeaponAPI.isFiring() checked with
 * javap on 0.98.5a-RC10's starfarer.api.jar, 2026-12-25.
 */
final class CombatUse {

    private static final int WEAPONS_PER_LINE = 30;

    /** What one system id did over the battle. */
    private static final class Uses {
        int started = 0;
        int ended = 0;
        final TreeSet<String> hulls = new TreeSet<String>();
    }

    private final Map<ShipSystemAPI, ShipSystemAPI.SystemState> last = new HashMap<ShipSystemAPI, ShipSystemAPI.SystemState>();
    private final Map<ShipSystemAPI, Integer> ammo = new HashMap<ShipSystemAPI, Integer>();
    private final TreeMap<String, Uses> systems = new TreeMap<String, Uses>();
    private final TreeSet<String> fired = new TreeSet<String>();
    private int problems = 0;
    private String firstProblem = "";

    /** Each unpaused frame, and once more when the battle ends. */
    void watch(CombatEngineAPI engine) {
        for (ShipAPI ship : engine.getShips()) {
            if (ship == null || ship.isHulk() || ship.isPiece()) {
                continue;
            }
            try {
                system(ship, ship.getSystem());
                system(ship, ship.getPhaseCloak());
                for (WeaponAPI weapon : ship.getAllWeapons()) {
                    if (weapon != null && weapon.isFiring() && weapon.getId() != null) {
                        fired.add(weapon.getId());
                    }
                }
            } catch (Throwable t) {
                // one ship's fault does not hide the others, and never stops the battle; the closing line counts it
                if (problems++ == 0) {
                    firstProblem = " first=" + t.getClass().getName() + ": " + t.getMessage();
                }
            }
        }
    }

    private void system(ShipAPI ship, ShipSystemAPI system) {
        if (system == null || system.getId() == null || system.getState() == null) {
            return;
        }
        ShipSystemAPI.SystemState state = system.getState();
        ShipSystemAPI.SystemState before = last.put(system, state);
        Integer ammoBefore = ammo.put(system, system.getAmmo());
        boolean on = isOn(state);
        boolean was = isOn(before);
        boolean cooled = before != null && state == ShipSystemAPI.SystemState.COOLDOWN && before != state;
        boolean spent = ammoBefore != null && system.getAmmo() < ammoBefore;
        if (on != was) {
            count(ship, system, on);
        } else if (!on && (cooled || spent)) {  // the whole use fell between two frames
            count(ship, system, true);
            count(ship, system, false);
        }
    }

    private static boolean isOn(ShipSystemAPI.SystemState state) {
        return state == ShipSystemAPI.SystemState.IN || state == ShipSystemAPI.SystemState.ACTIVE || state == ShipSystemAPI.SystemState.OUT;
    }

    private void count(ShipAPI ship, ShipSystemAPI system, boolean on) {
        String hull = ship.getHullSpec() == null ? "?" : ship.getHullSpec().getHullId();
        Uses uses = systems.get(system.getId());
        if (uses == null) {
            uses = new Uses();
            systems.put(system.getId(), uses);
        }
        uses.hulls.add(hull);
        int count = on ? ++uses.started : ++uses.ended;
        if (count == 1) {
            ProbeLog.emit("combat-system-first", ProbeLog.STATUS_INFO, system.getId(), (on ? "started" : "ended") + " on hull=" + hull);
        }
    }

    void report() {
        for (Map.Entry<String, Uses> entry : systems.entrySet()) {
            Uses uses = entry.getValue();
            ProbeLog.emit("combat-system", ProbeLog.STATUS_INFO, entry.getKey(),
                    "started=" + uses.started + " ended=" + uses.ended + " hulls=" + join(uses.hulls));
        }
        TreeSet<String> line = new TreeSet<String>();
        for (String id : fired) {
            line.add(id);
            if (line.size() == WEAPONS_PER_LINE) {
                ProbeLog.emit("combat-weapons", ProbeLog.STATUS_INFO, "fired", join(line));
                line.clear();
            }
        }
        if (!line.isEmpty()) {
            ProbeLog.emit("combat-weapons", ProbeLog.STATUS_INFO, "fired", join(line));
        }
        ProbeLog.emit("combat-use", problems == 0 ? ProbeLog.STATUS_INFO : ProbeLog.STATUS_WARN, "combat",
                "systems=" + systems.size() + " weapons=" + fired.size() + " problems=" + problems + firstProblem);
    }

    private static String join(Iterable<String> ids) {
        StringBuilder text = new StringBuilder();
        for (String id : ids) {
            text.append(text.length() == 0 ? "" : ",").append(id);
        }
        return text.toString();
    }
}
