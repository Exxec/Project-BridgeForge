package com.bridgeforge.probe;

import com.fs.starfarer.api.combat.CombatEngineAPI;
import com.fs.starfarer.api.combat.ShipAPI;
import com.fs.starfarer.api.combat.WeaponAPI;
import org.json.JSONObject;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;

/**
 * Probe 0.3.9 (94.G7), check {@code hull:<id>} with {@code weapons}: a ship of that hull is alive in the battle, and which of the
 * named weapons it was seen firing. It only watches; the mission fields the mod's hulls anyway. OK needs the ship and, when weapons
 * are named, at least one of them firing on it. A d-modded copy or a skin of the hull counts as the hull.
 */
final class GeneHullCheck {

    private final JSONObject check;
    private final String hull;
    private final List<String> weapons;
    private final Set<String> carried = new TreeSet<String>();
    private final Set<String> fired = new TreeSet<String>();
    private int seen = 0;
    private boolean reported = false;

    private GeneHullCheck(JSONObject check) {
        this.check = check;
        this.hull = GeneChecks.id(check);
        this.weapons = GeneChecks.strings(check, "weapons");
    }

    static List<GeneHullCheck> all() {
        List<GeneHullCheck> found = new ArrayList<GeneHullCheck>();
        try {
            for (JSONObject check : GeneChecks.ofKind("hull")) {
                found.add(new GeneHullCheck(check));
            }
        } catch (Throwable t) {
            ProbeLog.emit(GeneChecks.CHECK, ProbeLog.STATUS_INFO, "combat", "could not read gene_checks: " + t);
        }
        return found;
    }

    void watch(CombatEngineAPI engine) {
        if (reported) {
            return;
        }
        try {
            int now = 0;
            for (ShipAPI ship : engine.getShips()) {
                if (ship == null || ship.isHulk() || ship.isPiece() || ship.getHullSpec() == null
                        || !hull.equals(ship.getHullSpec().getBaseHullId()) && !hull.equals(ship.getHullSpec().getHullId())) {
                    continue;
                }
                now++;
                for (WeaponAPI weapon : ship.getAllWeapons()) {
                    if (weapons.contains(weapon.getId())) {
                        carried.add(weapon.getId());
                        if (weapon.isFiring()) {
                            fired.add(weapon.getId());
                        }
                    }
                }
            }
            seen = Math.max(seen, now);
        } catch (Throwable t) {
            reported = true;
            GeneChecks.problem(check, "in combat", t);
        }
    }

    void finish() {
        if (reported) {
            return;
        }
        reported = true;
        boolean ok = seen > 0 && (weapons.isEmpty() || !fired.isEmpty());
        GeneChecks.emit(ok ? ProbeLog.STATUS_OK : ProbeLog.STATUS_INFO, check,
                "in the battle at once=" + seen + "; of its own weapons it carried " + carried + " and fired " + fired);
    }
}
